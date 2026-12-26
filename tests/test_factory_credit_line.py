"""A picture's credit is drawn exactly as the plan has it: whole, in every pack, inside the frame."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest
from PIL import Image

from myzing.factory import pick, render, review, tools, upscale
from myzing.factory.visuals import rights_for
from test_factory_brand_kit import browser_tools  # noqa: F401
from test_factory_caption_text import FACE, clip as look_clip
from test_factory_looks import scene
from test_factory_render_polish import clip  # noqa: F401
from test_factory_review_fixes import prepared, project  # noqa: F401

LOOKS = ["desk", "story", "editorial", "newsroom"]
PHOTO = "“Rainwater” by A. Person, CC BY-SA 4.0, via Example Archive"
AS_WRITTEN = [
    PHOTO, "A. Person / Example Archive", "A.Person/Agency", "a.person", "example.org", "example.org/a", "upscaled",
    "rain.jpg", "rain.heif", "rain.jpg/Smith", "rain.jpg by J.R. Smith, U.S. Navy, St. Louis, CC BY 4.0",
    "https://example.org/a", "https://example.org/a · upscaled by Jane", "https://example.org/a,CC BY 4.0", "https://example.org/a©Smith",
    "www.example.org/a·CC0", "https://example.org/a,www.other.net/b", "Photo (https://example.org/a), CC BY 4.0",
    "Rain by A. Person, via example.org", "José 李 · upscaled", "Screenshot: example.org", "SCREENSHOT: example.org", "<b>A. Person</b>"]
CAPTURES = {"screenshot": "Screenshot", "scroll": "Screen recording", "ogimage": "Image", "ogvideo": "Video", "exa": "Image"}
LONG = f"{'n' * 60}.{'n' * 14}.pages.example.org"       # 93 characters, with nowhere to break a line


def value(credit, look="desk", card=True):
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    visual = {"src": "a.jpg", "w": 1200, "h": 1600, "credit": credit, "card": card}
    return look_clip(look, "9x16", [{"from": 0, "to": 8, **FACE}], shots, visuals={"v1": visual})


def lines(credits, look="desk", card=True):
    return scene(value("", look, card), """
      const drawn = [];
      for (const credit of CREDITS) { D.visuals.v1.credit = credit; await window.seek(4); drawn.push($('credit').textContent); }
      console.log(JSON.stringify(drawn));
    """.replace("CREDITS", json.dumps(credits)))


@pytest.mark.parametrize("card", [True, False])
@pytest.mark.parametrize("look", LOOKS)
def test_every_look_draws_the_credit_as_written(look, card):
    marks = [f"https://example.org/a{mark}Smith" for mark in filter(str.isprintable, map(chr, range(32, 0x2100)))]
    credits = [*AS_WRITTEN, *marks, "x. " * 30_000]
    assert lines([*credits, "", None], look, card) == [*credits, "", ""]


def picked(d, found, source="screenshot"):
    """The search's find ``found``, picked into the plan the way a run does."""
    folder = d / "visuals"
    (folder / "v1").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1200, 1600), "gray").save(folder / "v1" / "a.jpg")
    found = {"source": source, "path": "v1/a.jpg", "title": "A page", "license": "", "media_type": "image", **found}
    found["rights"], found["credit_text"] = rights_for(found)
    manifest = {"v1": [found]}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return credited(d, pick.chosen(folder, [{"id": "v1", "kind": "screenshot"}], manifest, {})["v1"])


def credited(d, visual):
    file = d / "plan.json"
    plan = json.loads(file.read_text(encoding="utf-8"))
    plan["shots"][0] |= {"layout": "split", "visual": "v1"}
    plan["visuals"] = {"v1": visual}
    file.write_text(json.dumps(plan), encoding="utf-8")
    return visual


def drawn(d, look="desk", sharpen=False):
    visual = render.scene_data(d, "9x16", look, parallax=False, front=False, sharpen=sharpen)["visuals"]["v1"]
    return scene(value("", look) | {"visuals": {"v1": visual}},
                 "await window.seek(4); console.log(JSON.stringify($('credit').textContent));")


@pytest.mark.parametrize("source", CAPTURES)
def test_a_captured_page_shows_its_whole_site_and_a_swap_shows_the_new_one(clip, source):  # noqa: F811
    for address, site in (("https://www.example.org/a", "example.org"), ("https://other.org/b", "other.org"), (f"https://{LONG}/c", LONG)):
        picked(clip, {"source_url": address}, source)
        assert drawn(clip) == f"{CAPTURES[source]}: {site}"


@pytest.mark.parametrize("source,cut", [*((name, False) for name in CAPTURES), ("nasa", True), ("pexels", True), (None, True)])
def test_only_a_captured_page_keeps_a_credit_over_80_characters(tmp_path, source, cut):
    found = {"source": source, "path": "a.jpg", "rights": "editorial", "credit_text": "n" * 100}
    credit = pick.chosen(tmp_path, [{"id": "v1"}], {"v1": [found]}, {})["v1"]["credit"]
    assert credit == "n" * (80 if cut else 100)


@pytest.mark.parametrize("credit", [PHOTO, "Rain by Jane · upscaled by Jane", f"Screenshot: {LONG}"[:80], "", None])
def test_the_plans_credit_reaches_the_picture_whatever_the_search_record_says(clip, credit):  # noqa: F811
    visual = picked(clip, {"source_url": "https://www.example.org/a"})
    credited(clip, visual | {"credit": credit})
    for record in ("{", "[]", '{"v1": [5]}', "[" * 5000, None):
        file = clip / "visuals" / "manifest.json"
        file.write_text(record, encoding="utf-8") if record else file.unlink()
        assert drawn(clip) == (credit or "")


@pytest.mark.parametrize("credit", [PHOTO, "Rain by Jane · upscaled by Jane", "", None])
def test_a_sharpened_picture_says_so_after_its_credit(clip, monkeypatch, credit):  # noqa: F811
    visual = picked(clip, {"source_url": "https://www.example.org/a"})
    credited(clip, {"path": visual["path"], "credit": credit})
    monkeypatch.setattr(upscale, "upscale", lambda photo, out: photo)
    assert drawn(clip, sharpen=True) == (f"{credit} · upscaled" if credit else "upscaled")


@pytest.mark.parametrize("shape,width", [("9x16", 1080), ("16x9", 1920)])
def test_a_long_credit_fits_the_frame_in_packs_without_a_look(shape, width):
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    data = look_clip("zing", shape, [{"from": 0, "to": 8, **FACE}], shots,
                     visuals={"v1": {"src": "a.jpg", "w": 1200, "h": 1600, "credit": ""}})
    got = scene(data, """
      const sizes = [];
      for (const credit of CREDITS) { D.visuals.v1.credit = credit; measured.clear(); await window.seek(4);
        const style = $('credit').style, y = plainCreditTop(captionState(4).G), kept = inTheWay(4, D.shots[0], captionState(4).G).rest.find(b => b[1] < y && b[3] > y+32);
        sizes.push([$('credit').textContent, style.whiteSpace, parseFloat(style.fontSize), SW-kept[0]]); }
      console.log(JSON.stringify(sizes));
    """.replace("CREDITS", json.dumps([PHOTO, "Screenshot: " + "n" * 250])))
    assert got[0][:3] == [PHOTO, "nowrap", 18]
    text, wrap, size, _ = got[1]
    assert text == "Screenshot: " + "n" * 250 and wrap == "nowrap"
    assert len(text) * size * .5 + 24 <= width - 36 + .01         # the stand-in canvas makes every letter half its size wide
    for text, _, size, kept in got:                               # captions and titles are kept off the line as it is drawn
        assert abs(kept - (18 + 24 + 12 + len(text) * size * .5)) < .01


def test_a_long_site_wraps_on_the_review_page(project, browser_tools, tmp_path):  # noqa: F811
    d = prepared(project)
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    plan["visuals"] = {"v1": {"path": "a.jpg", "credit": f"Screenshot: {LONG}", "rights": "editorial"}}
    (d / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (d / "brief_check.json").write_text("{\"flags\": [], \"errors\": [\"x\"]}", encoding="utf-8")   # a clip without a video is listed for this
    page = review.build(project)
    assert f"Visuals: Screenshot: {LONG}" in page.read_text(encoding="utf-8")
    script = tmp_path / "wide.cjs"
    script.write_text("""
      const {chromium} = require(process.argv[2]);
      (async () => { const b = await chromium.launch({executablePath: process.argv[3]});
        const p = await b.newPage({viewport: {width: 390, height: 800}}); await p.goto(process.argv[4]);
        console.log(await p.evaluate(() => document.documentElement.scrollWidth)); await b.close(); })();
    """, encoding="utf-8")
    done = subprocess.run([shutil.which("node"), str(script), str(tools.sidecar_directory() / "node_modules/playwright-core"),
                           str(tools.browser()), page.as_uri()], capture_output=True, text=True, env=os.environ, check=True)
    assert int(done.stdout) <= 390
