"""What a picture's credit says on screen: every word of it, and the site Zing knows it came from."""
from __future__ import annotations

import json
import time

import pytest
from PIL import Image

from myzing.factory import pick, render, upscale
from myzing.factory.visuals import WEB_CAPTURES, credit_line, host_of, rights_for
from test_factory_caption_text import FACE, clip as look_clip
from test_factory_looks import scene
from test_factory_render_polish import clip  # noqa: F401

PHOTO = "“Rainwater” by A. Person, CC BY-SA 4.0, via Example Archive"
AS_WRITTEN = [
    PHOTO, "A. Person / Example Archive", "A.Person/Agency", "a.person", "example.org", "example.org/a", "", "upscaled",
    "rain.jpg", "rain.heif", "rain.jpg/Smith", "rain.jpg/CC0", "rain.jpg by J.R. Smith, U.S. Navy, St. Louis, CC BY 4.0",
    "https://example.org/a", "https://example.org/a · upscaled by Jane", "https://example.org/a,CC BY 4.0", "https://example.org/a©Smith",
    "https://example.org/a|CC0", "www.example.org/a·CC0", "https://example.org/a,www.other.net/b", "Photo (https://example.org/a), CC BY 4.0",
    "Rain by A. Person, via example.org", "José 李 · upscaled", "Screenshot: example.org"]


@pytest.mark.parametrize("credit", AS_WRITTEN)
def test_a_credit_is_printed_as_written(tmp_path, credit):
    assert credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": credit}) == ("", credit)


def test_no_mark_next_to_an_address_costs_a_name(tmp_path):
    for mark in filter(str.isprintable, map(chr, range(32, 0x2100))):
        credit = f"https://example.org/a{mark}Smith"
        assert credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": credit}) == ("", credit), mark


@pytest.mark.parametrize("credit", [None, ""])
def test_a_picture_without_a_credit(tmp_path, credit):
    assert credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": credit}) == ("", "")
    assert credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": credit, "source_url": "https://example.com/a"}) == ("example.com",) * 2


@pytest.mark.parametrize("address,site", [
    ("https://www.example.com/a", "example.com"), ("//example.com/a", "example.com"), ("example.com/a", "example.com"),
    ("https://user@www.example.com:8443/a", "example.com"), ("https://EXAMPLE.com.", "example.com"), ("https://münchen.de/bild", "münchen.de"),
    ("https://例子.中国/照片", "例子.中国"), ("https://example.xn--p1ai/a", "example.xn--p1ai"),
    ("https://हिन्दी.भारत/a", "हिन्दी.भारत"), ("https://my_site.example.org", "my_site.example.org"),
    ("https://bad host.org/p", ""), ("https://bad\u00a0host.org/p", ""), ("https://example.org:bogus/path", ""), ("https://example.org:99999", ""),
    ("https://exa%20mple.org", ""), ("https://example..org", ""), ("https://<b>.org", ""), (["https://example.org"], ""),
    ("photo 12", ""), ("https://[broken", ""), ("https://", ""), (12, ""), (None, "")])
@pytest.mark.parametrize("key", ["source_url", "url"])
def test_the_pictures_own_address_names_its_site(tmp_path, address, site, key):
    got = credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": PHOTO, key: address})
    assert got == (site, f"{site} · {PHOTO}" if site else PHOTO)


@pytest.mark.parametrize("credit,named", [
    ("Jane via https://www.example.com/a", True), ("By Ada, Example.com.", True), ("example.com", True), ("By Ada, www.example.com", True),
    ("By Ada, notexample.com", False), ("By Ada, example.com.au", False), ("By Ada, my-example.com", False), ("By Ada, shop.example.com", False)])
def test_a_site_the_credit_names_is_not_repeated(tmp_path, credit, named):
    got = credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": credit, "source_url": "https://example.com/a"})
    assert got == ("example.com", credit if named else f"example.com · {credit}")


def test_a_huge_credit_is_quick(tmp_path):
    for part in (")", "a.", "-", "/a", "example.com", "www."):
        started = time.perf_counter()
        credit_line(tmp_path, "v1", {"path": "a.jpg", "credit": part * 50_000, "source_url": "https://example.com/" + part * 50_000})
        assert time.perf_counter() - started < 2, part


def captured(d, kind, address):
    """A picture as the search stores it, picked into the plan the way a run does."""
    folder = d / "visuals"
    (folder / "v1").mkdir(parents=True, exist_ok=True)
    path = f"v1/{host_of(address)[:20]}-{kind}.jpg"
    Image.new("RGB", (1200, 1600), "gray").save(folder / path)
    found = {"source": kind, "path": path, "source_url": address, "title": "A page", "license": "", "media_type": "image"}
    found["rights"], found["credit_text"] = rights_for(found)
    manifest = {"v1": [found]}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    file = d / "plan.json"
    plan = json.loads(file.read_text(encoding="utf-8"))
    plan["shots"][0] |= {"layout": "split", "visual": "v1"}
    plan["visuals"] = pick.chosen(folder, [{"id": "v1", "kind": "screenshot"}], manifest, {})
    file.write_text(json.dumps(plan), encoding="utf-8")


def drawn(d, *, card, sharpen=False):
    value = render.scene_data(d, "9x16", "desk", parallax=False, front=False, sharpen=sharpen)["visuals"]["v1"] | {"card": card}
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    return scene(look_clip("desk", "9x16", [{"from": 0, "to": 8, **FACE}], shots, visuals={"v1": value}),
                 "await window.seek(4); console.log(JSON.stringify($('credit').textContent));")


@pytest.mark.parametrize("kind", WEB_CAPTURES)
def test_a_captured_page_shows_its_site_and_a_swap_shows_the_new_one(clip, kind):  # noqa: F811
    for address, site in (("https://www.example.org/a", "example.org"), ("https://user@www.other.org:8443/b", "other.org"),
                          (f"https://{'long-name-' * 6}x.{'part.' * 4}example.org/c", f"{'long-name-' * 6}x.{'part.' * 4}example.org")):
        captured(clip, kind, address)
        assert (drawn(clip, card=True), drawn(clip, card=False)) == (f"Source: {site}", site)


def test_a_photo_shows_its_whole_credit(clip, monkeypatch):  # noqa: F811
    captured(clip, "commons", "https://commons.example.org/a")
    file = clip / "plan.json"
    plan = json.loads(file.read_text(encoding="utf-8"))
    for credit, address, line in ((PHOTO, None, PHOTO), (f"{PHOTO} · upscaled by Jane", None, f"{PHOTO} · upscaled by Jane"),
                                  ("Rain by A. Person, example.com, CC BY 4.0", "https://example.com/a", "Rain by A. Person, example.com, CC BY 4.0"), (None, None, "")):
        plan["visuals"]["v1"] = {"path": plan["visuals"]["v1"]["path"], "credit": credit, "source_url": address}
        file.write_text(json.dumps(plan), encoding="utf-8")
        assert drawn(clip, card=False) == line and drawn(clip, card=True) == ("Source: " if address else "") + line
        with monkeypatch.context() as m:
            m.setattr(upscale, "upscale", lambda photo, out: photo)
            assert drawn(clip, card=False, sharpen=True) == (f"{line} · upscaled" if line else "upscaled")


def test_a_capture_whose_search_record_is_gone_keeps_its_credit(clip):  # noqa: F811
    captured(clip, "screenshot", "https://www.example.org/a")
    (clip / "visuals" / "manifest.json").unlink()
    assert drawn(clip, card=True) == "Screenshot: example.org"


def test_only_the_label_zing_wrote_for_a_page_is_replaced_by_its_site(clip):  # noqa: F811
    captured(clip, "commons", "https://commons.example.org/a")
    file = clip / "plan.json"
    written = json.loads(file.read_text(encoding="utf-8"))["visuals"]["v1"]["credit"]
    assert written and drawn(clip, card=False) == written                 # an archive photo: its author, not the archive's site

    captured(clip, "screenshot", "https://www.example.org/a")
    plan = json.loads(file.read_text(encoding="utf-8"))
    plan["visuals"]["v1"]["credit"] = "Chart by A. Person"                # the owner rewrote it
    file.write_text(json.dumps(plan), encoding="utf-8")
    assert drawn(clip, card=True) == "Chart by A. Person"


@pytest.mark.parametrize("damage", [
    {"source": []}, {"source": None}, {"source": "newsreel"}, {"source_url": 123}, {"source_url": ["https://www.example.org"]},
    {"source_url": "https://bad host.org"}, {"source_url": "https://wrong.org/a"}, {"source_url": "https://wrong.org/a", "credit_text": "Screenshot: wrong.org"},
    {"source": "ogimage"}, {"path": 5}])
def test_a_search_record_that_does_not_fit_the_credit_changes_nothing(clip, damage):  # noqa: F811
    captured(clip, "screenshot", "https://www.example.org/a")
    file = clip / "visuals" / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    manifest["v1"][0] |= damage
    file.write_text(json.dumps(manifest), encoding="utf-8")
    assert drawn(clip, card=True) == "Screenshot: example.org"


@pytest.mark.parametrize("text", ["", "[]", "5", '{"v1": 5}', '{"v1": [5, null, {}]}', '{"v1": {"path": "a"}}'])
def test_a_damaged_search_record_never_stops_a_render(clip, text):  # noqa: F811
    captured(clip, "screenshot", "https://www.example.org/a")
    (clip / "visuals" / "manifest.json").write_text(text, encoding="utf-8")
    assert drawn(clip, card=True) == "Screenshot: example.org"


def test_the_label_an_earlier_version_wrote_in_capitals_is_known(tmp_path):
    (tmp_path / "visuals").mkdir()
    (tmp_path / "visuals" / "manifest.json").write_text(json.dumps(
        {"v1": [{"path": "a.jpg", "source": "screenshot", "source_url": "https://Example.org/a"}]}), encoding="utf-8")
    assert credit_line(tmp_path, "v1", {"path": tmp_path / "visuals" / "a.jpg", "credit": "Screenshot: Example.org"}) == ("example.org",) * 2
