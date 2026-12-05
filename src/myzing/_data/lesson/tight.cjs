"use strict";
// Measure authored geometry, captions included, in actual screen pixels: at the end of each spoken line and
// once each of its operations has settled (before the next line starts, or before the end card after the last).
module.exports = async function tight(page, lesson, timings, outdir, sheet) {
  const ops = await page.evaluate(() => window.lessonOps);
  const spoken = [];
  lesson.beats.forEach((b, bi) => b.lines.forEach((line, li) => spoken.push({ b, bi, li, line, tm: timings.beats[bi].lines[li] })));
  // A change has resolved once the picture is at rest: wait out any operation starting or still moving then,
  // so a scene swap (one hides, the next fades in) is measured on the new scene, not the blank frame between.
  const rest = t => {
    for (let moved = true; moved;) {
      moved = false;
      for (const o of ops) if (o.at <= t + .005 && t < o.settled - .005) { t = o.settled; moved = true; }
    }
    return t;
  };
  const samples = [];
  spoken.forEach(({ b, bi, li, line, tm }, k) => {
    const term = (line.ops || []).some(o => o.do === "term");
    samples.push({ t: tm.end, what: `${b.id} line ${li + 1}${term ? " (term on screen)" : ""}`, end: true });
    const limit = k + 1 < spoken.length ? spoken[k + 1].tm.start - .01 : timings.outro_start + .1;
    (line.ops || []).forEach((op, oi) => {
      const o = ops.find(x => x.beat === bi && x.line === li && x.index === oi);
      if (o) samples.push({ t: Math.max(o.at, Math.min(rest(o.settled), limit)), what: `${b.id} line ${li + 1} after ${op.do}${op.el ? " " + op.el : ""}`, end: false });
    });
  });
  samples.sort((a, b) => a.t - b.t || b.end - a.end);
  const moments = [];
  for (const s of samples) {
    const near = moments.find(m => Math.abs(m.t - s.t) < .02);
    if (!near) moments.push(s); else if (s.end) Object.assign(near, s);
  }

  const measure = t => page.evaluate(t => {
    window.seek(t);
    const vis = el => { for (let e = el; e && e.id !== "stage"; e = e.parentElement) { if (e.style.display === "none") return 0; const o = e.getAttribute("opacity"); if (o !== null && +o < .5) return 0; } return 1; };
    const leaves = [];
    let order = 0;
    for (const rootId of ["world", "ui", "capband"]) for (const el of document.getElementById(rootId).querySelectorAll("text,rect,circle,path,polygon,line,ellipse,polyline")) {
      order++;
      if (!vis(el)) continue;
      if (el.dataset.shadow !== undefined) continue;
      if (el.getAttribute("fill") === "none" && !el.getAttribute("stroke")) continue;
      if (el.dataset.draw !== undefined && +el.getAttribute("stroke-dashoffset") > .9) continue;
      const b = el.getBoundingClientRect(); if (b.width < 1 && b.height < 1) continue;
      // a caption's outline stroke is drawn outside its letters
      const pad = rootId === "capband" ? (+el.getAttribute("stroke-width") || 0) / 2 : 0;
      const r = { left: b.left - pad, top: b.top - pad, width: b.width + 2 * pad, height: b.height + 2 * pad };
      let grp = el.parentElement; while (grp && (!grp.id || grp.id.endsWith("__fit"))) grp = grp.parentElement;
      const m = el.getScreenCTM();
      let tileBox = null;
      if (el.tagName === "text") { const sib = el.parentElement.querySelector(":scope > rect:not([data-shadow])"); if (sib) { const q = sib.getBoundingClientRect(); tileBox = [q.left, q.top, q.width, q.height]; } }
      leaves.push({ tag: el.tagName, id: el.id || (grp && grp.id) || "?", group: grp ? grp.id : "", ui: rootId === "ui", cap: rootId === "capband", order,
        x: r.left, y: r.top, w: r.width, h: r.height, txt: el.tagName === "text" ? el.textContent : "",
        fs: el.tagName === "text" ? parseFloat(getComputedStyle(el).fontSize) * Math.hypot(m.a, m.b) : 0, tileBox,
        filled: el.tagName !== "text" && !!el.getAttribute("fill") && el.getAttribute("fill") !== "none" });
    }
    return leaves;
  }, t);

  const ink = e => ({ ...e, y: e.y + e.h * .2, h: e.h * .6 });   // a text box is taller than its letters
  const hit = (a, b, pad = 0) => a.x < b.x + b.w - pad && b.x < a.x + a.w - pad && a.y < b.y + b.h - pad && b.y < a.y + a.h - pad;
  const STAGE = { x: 60, y: 310, w: 960, h: 1230 };
  const problems = [], boxes = [];
  for (const mo of moments) {
    const L = await measure(mo.t);
    const add = (rule, msg, measured, ...els) => {
      problems.push({moment: mo.what, time: mo.t, element: els.map(e => e.id || "stage").join(", ") || rule,
        rule, measured, message: msg});
      for (const e of els) boxes.push({t: mo.t, x:e.x, y:e.y, w:e.w, h:e.h});
    };
    const world = L.filter(e => !e.ui && !e.cap), texts = L.filter(e => e.tag === "text" && e.txt.trim());
    for (const e of L) {
      if (e.x < 43.5 || e.x + e.w > 1036.5 || e.y < 40 || e.y+e.h > 1876.5) add("edge", `${e.id} ${e.txt ? `"${e.txt}" ` : ""}is ${Math.round(Math.min(e.x, 1080 - e.x - e.w, e.y))} px from the edge`, Math.min(e.x,1080-e.x-e.w,e.y,1920-e.y-e.h), e);
    }
    for (const e of world) if (e.y + e.h > 1590 && e.y < 1750) add("captions", `${e.id} sits in the caption band`, {top:e.y,bottom:e.y+e.h}, e);
    for (const e of texts) {
      const min = e.ui && e.y < 310 ? 28 : 40;
      if (e.fs < min - .5) add("small", `"${e.txt}" is ${Math.round(e.fs)} px type (min ${min})`, e.fs, e);
      if (e.tileBox && e.group !== "wm") { const [x, , w] = e.tileBox; if (e.x < x + 12 || e.x + e.w > x + w - 12) add("spill", `"${e.txt}" overflows its tile by ${Math.round(Math.max(x + 12 - e.x, e.x + e.w - (x + w - 12)))} px`, Math.max(x+12-e.x,e.x+e.w-(x+w-12)), e); }
    }
    for (let i = 0; i < texts.length; i++) for (let j = i + 1; j < texts.length; j++)
      if (hit(ink(texts[i]), ink(texts[j]), 4)) add("clash", `"${texts[i].txt}" overlaps "${texts[j].txt}"`, {first:ink(texts[i]),second:ink(texts[j])}, texts[i], texts[j]);
    for (const tx0 of texts) for (const e of L) {
      const tx = ink(tx0);
      if (e.tag === "text" || !e.filled || e.order < tx.order || e.group === tx.group || e.id === tx.id) continue;
      const ox = Math.min(tx.x + tx.w, e.x + e.w) - Math.max(tx.x, e.x), oy = Math.min(tx.y + tx.h, e.y + e.h) - Math.max(tx.y, e.y);
      if (ox > 0 && oy > 0 && ox * oy > .2 * tx.w * tx.h) { add("clash", `"${tx.txt}" is covered by ${e.id}`, ox*oy/(tx.w*tx.h), tx, e); break; }
    }
    const solid = L.filter(e => e.filled && e.w > 20 && e.h > 20);
    for (let i = 0; i < solid.length; i++) for (let j = i + 1; j < solid.length; j++) {
      const a = solid[i], b = solid[j];
      if (a.group === b.group || a.ui !== b.ui || a.cap || b.cap) continue;
      if (a.group.startsWith(b.group + "_") || b.group.startsWith(a.group + "_")) continue;      // a part and its own sub-part
      const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      if (ox <= 0 || oy <= 0) continue;
      const share = ox * oy / Math.min(a.w * a.h, b.w * b.h);
      if (share > .15 && share < .9) add("overlap", `${a.id} and ${b.id} half-cover each other`, share, a, b);
    }
    if (L.some(e => e.ui && e.y > 320) && world.length) add("overlap", "a term is landing while the drawing is still at full strength", world.length, ...L.filter(e => e.ui && e.y > 320));
    if (!L.some(e => e.group === "topic" && e.tag === "text" && e.txt.trim())) add("topic", "the topic is not on screen", 0);
    const art = world.filter(e => !/^(lab|ver)\d/.test(e.group));
    if (art.length) {
      const x0 = Math.min(...art.map(e => e.x)), x1 = Math.max(...art.map(e => e.x + e.w)), y0 = Math.min(...art.map(e => e.y)), y1 = Math.max(...art.map(e => e.y + e.h));
      const u = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
      if (u.h < .55 * STAGE.h || u.w < .7 * STAGE.w) add("fill", `the drawing covers ${Math.round(u.w / STAGE.w * 100)}% of the stage width and ${Math.round(u.h / STAGE.h * 100)}% of its height`, {width:u.w/STAGE.w,height:u.h/STAGE.h}, u);
      const dy = (y0 + y1) / 2 - (STAGE.y + STAGE.h / 2), dx = (x0 + x1) / 2 - 540;
      if (Math.abs(dy) > 110 || Math.abs(dx) > 60) add("centre", `the drawing sits ${Math.round(Math.abs(dy))} px ${dy < 0 ? "high" : "low"} and ${Math.round(Math.abs(dx))} px ${dx < 0 ? "left" : "right"} of centre`, {dx,dy}, u);
    } else if (!L.some(e => e.ui && e.y > 320)) add("fill", "nothing is on screen", 0);
  }
  const scale = await page.evaluate(() => window.lessonScale);
  for (const [element, limit] of [["font-size", 5], ["stroke-width", 3]]) {
    const count = scale[element].length;
    if (count > limit) problems.push({moment:"whole lesson", element, rule:"scale",
      measured:count, message:`Use at most ${limit} distinct ${element} values`});
  }
  const effects = await page.evaluate(() => window.lessonEffects);
  if (sheet) {
    const thumbs = [];
    for (const mo of moments.filter(m => m.end || boxes.some(b => b.t === m.t))) {
      await page.evaluate(([t, boxes]) => {
        window.seek(t);
        document.querySelectorAll(".tightbox").forEach(e => e.remove());
        for (const b of boxes) {
          const el = document.createElement("div");
          el.className = "tightbox";
          el.style.cssText = `position:fixed;left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px;border:5px solid magenta;box-sizing:border-box`;
          document.body.appendChild(el);
        }
      }, [mo.t, boxes.filter(b => b.t === mo.t)]);
      thumbs.push({label:mo.what, jpg:(await page.screenshot({type:"jpeg",quality:82})).toString("base64")});
    }
    await page.goto("about:blank");
    await page.setViewportSize({width:1000,height:Math.ceil(thumbs.length/5)*385});
    await page.evaluate(async thumbs => {
      document.body.style.cssText = "margin:0;display:grid;grid-template-columns:repeat(5,200px);font:16px sans-serif";
      for (const t of thumbs) {
        const box = document.createElement("div"), img = new Image();
        img.width = 200; img.src = "data:image/jpeg;base64," + t.jpg;
        box.append(img, document.createTextNode(t.label));document.body.appendChild(box);
      }
      await Promise.all([...document.images].map(img => img.decode()));
    }, thumbs);
    await page.screenshot({path:require("path").join(outdir,"sheet.jpg"),type:"jpeg",quality:90});
  }
  return {moments:moments.length, problems, effects};
};
