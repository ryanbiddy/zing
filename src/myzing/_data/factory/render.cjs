const { chromium } = require(require.resolve("playwright-core", { paths: [process.cwd(), __dirname] }));
const fs = require("fs"), path = require("path"), url = require("url");
(async () => {
  const [scene, dataPath, outdir] = process.argv.slice(2);
  const DATA = JSON.parse(fs.readFileSync(dataPath, "utf8"));
  // Freeze the verified pixels for this render. An editor can attach a replacement during capture.
  for (const row of DATA.scenes || []) {
    if (row.status !== "attached") continue;
    const entry = row.attachment, ext = path.extname(entry.file);
    const mime = {".png":"image/png", ".jpg":"image/jpeg", ".webp":"image/webp"}[ext];
    if (!mime || !/^[a-z0-9][a-z0-9_-]{0,59}$/.test(row.id) || entry.file !== row.id + ext)
      throw new Error("Invalid scene filename");
    const bytes = fs.readFileSync(path.join(url.fileURLToPath(DATA.scenesDir), entry.file));
    if (require("node:crypto").createHash("sha256").update(bytes).digest("hex") !== entry.sha256)
      throw new Error(`Scene ${row.id} changed before capture. Run the render again.`);
    entry.src = `data:${mime};base64,${bytes.toString("base64")}`;
  }
  fs.mkdirSync(outdir, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.ZING_BROWSER_PATH,
    args: ["--allow-file-access-from-files"] });
  try {
    const page = await browser.newPage({ viewport: { width: DATA.W || 1080, height: DATA.H || 1920 },
      deviceScaleFactor: DATA.scale || 1, offline: true, serviceWorkers: "block" });
    await page.route(/^https?:\/\//, route => route.abort());  // scene assets are local
    let error;
    page.on("pageerror", e => { error = e; });
    await page.addInitScript(d => { window.DATA = d; }, DATA);
    await page.goto(url.pathToFileURL(path.resolve(scene)).href);
    await page.evaluate(async () => {
      const fonts = window.DATA.fonts || [], faces = window.packFonts || [];
      for (let i = 0; i < fonts.length; i++) {
        const f = fonts[i];
        try { await faces[i].load(); }
        catch { throw new Error(`font ${f.family} from ${f.file} did not load`); }
      }
      for (const w of [600, 800, 900]) await document.fonts.load(`${w} 40px Inter`);
      await document.fonts.ready;
      const ctx = document.createElement('canvas').getContext('2d');
      const width = (f, family) => { ctx.font = `${f.style} ${f.weight} 40px ${family}`; return ctx.measureText('Hamburgefonstiv 0123').width; };
      for (let i = 0; i < fonts.length; i++) {      // fonts.check() is true when no face matches, so measure instead
        const f = fonts[i];
        if (faces[i].status !== 'loaded' || ['monospace', 'serif'].some(b => width(f, `${JSON.stringify(f.family)}, ${b}`) === width(f, b)))
          throw new Error(`font ${f.family} from ${f.file} did not load`);
      }
      if (window.DATA.logo) {
        const logo = document.getElementById('logo');
        try { await logo.decode(); } catch {}
        if (!logo || !logo.naturalWidth) throw new Error(`logo ${window.DATA.logo.file} did not load`);
      }
    });
    if (error) throw error;
    if (DATA.captureFrames) fs.writeFileSync(path.join(outdir, "captions.json"), JSON.stringify(await page.evaluate(() => window.captionCues())));
    const n = Math.round(DATA.duration * DATA.fps), t0 = Date.now();
    const png = DATA.overlay || DATA.speakerLayer || DATA.captureFrames;
    for (const i of DATA.captureFrames || Array.from({ length: n }, (_, i) => i)) {
      await page.evaluate(t => window.seek(t), i / DATA.fps);
      if (error) throw error;
      const name = String(i + 1).padStart(5, "0");
      await page.screenshot({ path: path.join(outdir, name + (png ? ".png" : ".jpg")),
        ...(png ? { type: "png", omitBackground: true } : { type: "jpeg", quality: 93 }) });
      if (DATA.overlay && ((DATA.theme || {}).grain || await page.evaluate(() => window.exportFront))) {
        const front = await page.evaluate(() => window.exportFront);
        for (const layer of ["normal", "speaker", ...(front ? ["matte"] : [])]) {
          const dir = path.join(outdir, layer); fs.mkdirSync(dir, { recursive: true });
          await page.evaluate(l => window.exportLayer(l), layer === "normal" ? "" : layer);
          await page.screenshot({ path: path.join(dir, name + ".png"), type: "png", omitBackground: true });
        }
        await page.evaluate(() => window.exportLayer("overlay"));
      }
    }
    console.log("frames", DATA.captureFrames ? DATA.captureFrames.length : n, ((Date.now() - t0) / 1000).toFixed(0) + "s");
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
