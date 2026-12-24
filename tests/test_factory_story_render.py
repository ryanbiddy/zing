"""Story scene data, timing and receipts, without browsers, models or FFmpeg."""
from __future__ import annotations

import copy
import json

import pytest
from PIL import Image

from myzing.factory import pick, pipeline, plan as planner, receipt, render, visuals
from myzing.factory.render import picture_face


@pytest.fixture(autouse=True)
def offline(monkeypatch, zing_workspace):
    def refuse(*args, **kwargs):
        pytest.fail("story unit tests must not start an external process or model")
    monkeypatch.setattr(render, "run", refuse)
    monkeypatch.setattr(render.depth, "parallax", refuse)
    monkeypatch.setattr(render.upscale, "upscale", refuse)
    monkeypatch.setattr(render.cutout, "mattes", refuse)
    monkeypatch.setattr(render, "picture_face", lambda path: [.55, .1, .2, .3])


@pytest.fixture
def clip(tmp_path):
    d = tmp_path / "project" / "clip01"
    pipeline._write(d.parent / "factory.json", {"pack": "story"})
    pipeline._write(d / "words.json", {"duration": 18, "words": [
        {"w": "Hook.", "os": 0, "oe": 4.4},
        {"w": "Example", "os": 6, "oe": 6.3},
        {"w": "raised", "os": 6.3, "oe": 6.6},
        {"w": "2", "os": 6.6, "oe": 6.9},
        {"w": "million.", "os": 7, "oe": 7.5},
        {"w": "End.", "os": 17, "oe": 18},
    ]})
    pipeline._write(d / "cams.json", {"size": [1920, 1080], "frames": 540, "cams": [
        {"from": 0, "to": 18, "mode": "wide", "faces": 0}]})
    requests = [{"id": "person", "kind": "photo", "entity": "Example speaker"},
                {"id": "company", "kind": "logo", "entity": "Example company"}]
    selected, manifest = {}, {}
    for rid, color in (("person", (60, 80, 120)), ("company", (230, 230, 230))):
        path = d / "visuals" / f"{rid}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (400, 300), color).save(path)
        selected[rid] = {"path": str(path), "rights": "attribution", "credit": "Test author / CC BY 4.0"}
        manifest[rid] = [{"path": path.name, "title": rid, "source": "commons", "license": "CC BY 4.0",
                          "creator": "Test author", "source_url": f"https://example.org/{rid}"}]
    pipeline._write(d / "visuals" / "requests.json", requests)
    pipeline._write(d / "visuals" / "manifest.json", manifest)
    pipeline._write(d / "plan.json", {"hook": "Example raised 2 million", "hook_until": 3, "shots": [
        {"from": 0, "layout": "solo"},
        {"from": 6, "layout": "graphic", "graphic": {"kind": "story", "claim": "Example raised 2 million",
            "facts": [{"text": "Example raised 2 million", "at": 6.6}], "photo": "person", "logo": "company"}},
        {"from": 14, "layout": "solo"}], "visuals": selected})
    return d


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def scene(clip, shape="9x16", pack="story"):
    return render.scene_data(clip, shape, pack, parallax=False, front=False, sharpen=False)


def cards(data):
    return [s for s in data["shots"] if (s.get("graphic") or {}).get("kind") == "story"]


@pytest.mark.parametrize("layout,graphic", [("solo", {"kind": "story", "photo": "person"}),
                                           ("split", "story"), ("graphic", ["story"])])
@pytest.mark.parametrize("pack", ["story", "zing"])
def test_invalid_graphics_are_ignored_downstream(clip, layout, graphic, pack, monkeypatch):
    raw, words = read(clip / "plan.json"), read(clip / "words.json")
    raw["shots"][1].update(layout=layout, graphic=graphic)
    if layout == "split":
        raw["shots"][1]["visual"] = "person"
    pipeline._write(clip / "plan.json", raw)
    monkeypatch.setattr(visuals, "story_asset", lambda *args: pytest.fail("processed an invalid story"))
    look = render.theme(pack).get("look")
    for shots in (render.timeline(raw, words, look)[1], scene(clip, pack=pack)["shots"],
                  planner.finalize(clip, raw, raw["visuals"])["shots"]):
        shot = next(s for s in reversed(shots) if s["from"] <= 6)
        assert shot["layout"] == ("solo" if layout == "graphic" else layout)
        assert "graphic" not in shot


def test_shot_at_counts_only_story_graphics(clip):
    from test_factory_looks import scene as run_scene

    data = scene(clip)
    assert run_scene(data, """
      const card = D.shots.find(s => s.graphic?.kind === 'story');
      D.shots = [{...card, layout:'solo', from:0, to:2}, {...card, layout:'split', from:2, to:6}, card];
      console.log(JSON.stringify([shotAt(3).layout, shotAt(7).layout]));
    """) == ["split", "graphic"]


@pytest.mark.parametrize("pack,hook,until,boundary", [
    ("story", "Hook", 3, 5.0), ("zing", "Hook", 4.5, 4.5),
    ("zing", "Hook", None, 3.0), ("zing", "Hook", "missing", 3.0),
    ("zing", "", 9, 0), ("zing", "", None, 0),
])
def test_headline_boundary_from_check_through_scene(clip, pack, hook, until, boundary):
    from test_factory_looks import scene as run_scene

    theme = render.theme(pack)
    pipeline._write(clip.parent / "factory.json", {"pack": pack})
    words = read(clip / "words.json")
    words["words"][0]["oe"] = 5.0
    pipeline._write(clip / "words.json", words)
    raw = read(clip / "plan.json")
    raw.update(hook=hook, visual_requests=read(clip / "visuals" / "requests.json"))
    if until == "missing":
        del raw["hook_until"]
    else:
        raw["hook_until"] = until
    start = max(2, boundary)
    shot = raw["shots"][1]
    shot["from"] = start - .1
    shot["graphic"]["facts"][0]["at"] = start + .5
    with pytest.raises(ValueError, match="after the headline"):
        planner.check(copy.deepcopy(raw), 18, words=words["words"], theme=theme)
    early = planner.finalize(clip, raw, raw["visuals"])
    assert early["shots"][1]["layout"] == "solo"
    shot["from"] = start
    checked = planner.check(raw, 18, words=words["words"], theme=theme)
    final = planner.finalize(clip, checked, raw["visuals"])
    assert final["shots"][1]["graphic"]["facts"] == shot["graphic"]["facts"]
    _, shots, _ = render.timeline(final, words, theme.get("look"))
    assert [s["from"] for s in cards({"shots": shots})] == [start]
    data = scene(clip, pack=pack)
    assert data["headlineUntil"] == boundary
    assert run_scene(data, f"console.log(JSON.stringify(shotAt({start}).layout));") == "graphic"


def test_exif_orientation_matches_detector_and_story_dimensions(clip, monkeypatch):
    from myzing.layout import detector

    pytest.importorskip("numpy")  # The optional detector consumes a BGR array.
    path = clip / "visuals" / "person.jpg"
    img = Image.new("RGB", (80, 40), "blue")
    img.paste("red", (0, 0, 40, 40))
    exif = Image.Exif()
    exif[274] = 6
    img.save(path, exif=exif)
    raw = read(clip / "plan.json")
    raw["visuals"]["person"]["path"] = str(path)
    pipeline._write(clip / "plan.json", raw)
    manifest = read(clip / "visuals" / "manifest.json")
    manifest["person"][0]["path"] = path.name
    pipeline._write(clip / "visuals" / "manifest.json", manifest)

    frames = []
    monkeypatch.setattr(detector, "verified_model", lambda path: True)
    monkeypatch.setattr(detector.YuNetDetector, "__init__", lambda self, download: None)
    monkeypatch.setattr(detector.YuNetDetector, "detect", lambda self, frame: frames.append(frame) or [])
    monkeypatch.setattr(render, "picture_face", picture_face)
    asset = scene(clip)["visuals"]["person"]
    frame, = frames
    assert (asset["w"], asset["h"]) == (40, 80)
    assert frame.shape == (80, 40, 3)
    assert frame[10, 20, 2] > 240 and frame[70, 20, 0] > 240  # BGR, red above blue after clockwise rotation


@pytest.mark.parametrize("pack", ["story", "zing"])
def test_first_listed_story_keeps_its_accepted_start(clip, pack):
    theme = render.theme(pack)
    pipeline._write(clip.parent / "factory.json", {"pack": pack})
    raw, words = read(clip / "plan.json"), read(clip / "words.json")
    raw["shots"] = raw["shots"][1:]  # The plan omitted the opening speaker shot.
    raw["visual_requests"] = read(clip / "visuals" / "requests.json")
    checked = planner.check(raw, 18, words=words["words"], theme=theme)
    final = planner.finalize(clip, checked, raw["visuals"])
    _, shots, _ = render.timeline(final, words, theme.get("look"))
    card, = cards({"shots": shots})
    assert (shots[0]["layout"], shots[0]["from"], shots[0]["to"]) == ("solo", 0, 6)
    assert card["from"] == 6


def test_wide_wordmark_switches_to_pill_and_square_logo_switches_back(clip):
    from test_factory_looks import scene as run_scene

    data = scene(clip)
    classes = run_scene(data, """
      const toggles = [];
      $('storyBadge').classList.toggle = (name, on) => toggles.push([name,on]);
      for (const [w, h] of [[301,100], [200,100]]) {
        Object.assign(D.visuals.company,{w,h,src:'logo'+w});
        await drawStory(D.shots.find(s => s.graphic?.kind === 'story'),7);
      }
      console.log(JSON.stringify(toggles));
    """)
    assert classes == [["pill", True], ["pill", False]]


@pytest.mark.parametrize("shape,size", [("9x16", (1080, 1920)), ("16x9", (1920, 1080)), ("1x1", (1080, 1080))])
def test_scene_carries_story_assets_and_spoken_times(clip, shape, size):
    data = scene(clip, shape)
    card, = cards(data)
    assert (data["W"], data["H"], data["aspect"]) == (*size, shape)
    assert card["from"] == 6 and card["to"] == pytest.approx(9.3)
    assert card["graphic"]["facts"] == [{"text": "Example raised 2 million", "at": 6.6}]
    assert data["visuals"]["person"]["face"] == [.55, .1, .2, .3]
    assert data["visuals"]["person"]["src"].endswith("person.png")
    assert data["visuals"]["company"]["src"].endswith("company.png")
    assert "face" not in data["visuals"]["company"]
    assert data["audioUntil"] == 18
    assert data["theme"]["motion"] == "still"
    assert data["theme"]["cap_on"] == data["theme"]["cap_ink"] == "#FFFFFF"


@pytest.mark.parametrize("field,rid", [("photo", "person"), ("logo", "company")])
@pytest.mark.parametrize("failure", ["missing", "corrupt", "unknown", "restricted", "unsafe"])
def test_bad_asset_degrades_independently(clip, field, rid, failure):
    plan = read(clip / "plan.json")
    path = clip / "visuals" / f"{rid}.png"
    manifest = read(clip / "visuals" / "manifest.json")
    if failure == "missing":
        path.unlink()
    elif failure == "corrupt":
        path.write_text("not an image", encoding="utf-8")
    elif failure == "unknown":
        manifest[rid][0]["license"] = "All rights reserved"
    elif failure == "restricted":
        manifest[rid][0]["license_url"] = "https://creativecommons.org/licenses/by-nd/4.0/"
        plan["visuals"][rid]["rights"] = "cleared"
    else:
        manifest[rid][0]["title"] = "Nude portrait"
    pipeline._write(clip / "plan.json", plan)
    pipeline._write(clip / "visuals" / "manifest.json", manifest)
    data = scene(clip)
    g = cards(data)[0]["graphic"]
    assert field not in g and rid not in data["visuals"]
    assert g["claim"] == "Example raised 2 million" and len(g["facts"]) == 1
    other = "photo" if field == "logo" else "logo"
    assert g[other] == ("person" if other == "photo" else "company")
    pictures = [i for i in receipt.added(clip)["items"] if i["kind"] == "picture"]
    assert len(pictures) == 1 and pictures[0]["source"] != f"https://example.org/{rid}"


def test_text_only_card_needs_no_asset_slots(clip):
    plan = read(clip / "plan.json")
    plan["visuals"] = {}
    pipeline._write(clip / "plan.json", plan)
    data = scene(clip)
    assert data["visuals"] == {}
    assert set(cards(data)[0]["graphic"]) == {"kind", "claim", "facts"}
    assert not [i for i in receipt.added(clip)["items"] if i["kind"] == "picture"]


def test_receipt_lists_both_sources_and_exact_licenses(clip):
    manifest = read(clip / "visuals" / "manifest.json")
    manifest["company"][0]["license"] = "Public domain"
    pipeline._write(clip / "visuals" / "manifest.json", manifest)
    items = receipt.added(clip)["items"]
    pictures = [i for i in items if i["kind"] == "picture"]
    assert {(p["source"], p["license"]) for p in pictures} == {
        ("https://example.org/person", "CC BY 4.0"), ("https://example.org/company", "Public domain")}
    assert {p["what"] for p in pictures} == {"Example speaker", "Example company"}
    facts = [i for i in items if i["kind"] == "story"]
    assert receipt.added(clip)["by_kind"]["story"] == pytest.approx(3.3)
    assert [(f["from"], f["to"]) for f in facts] == [(6, 9.3), (6.6, 9.3)]
    assert all(f["source"] == "said in the clip" for f in facts)


@pytest.mark.parametrize("look", [None, "story", "desk", "editorial", "newsroom"])
def test_story_holds_are_bounded_without_moving_fact_reveals(clip, look):
    plan, words = read(clip / "plan.json"), read(clip / "words.json")
    duration, shots, quotes = render.timeline(plan, words, look)
    card, = cards({"shots": shots})
    assert 3 <= card["to"] - card["from"] <= 6
    assert card["graphic"]["facts"][0]["at"] == 6.6
    assert card["to"] < 14
    assert not quotes


@pytest.mark.parametrize("start", [1, 2, 3, 4])
def test_story_cannot_cover_the_headline(clip, start):
    plan = read(clip / "plan.json")
    plan["shots"][1]["from"] = start
    plan["shots"][1]["graphic"]["facts"][0]["at"] = start + .5
    pipeline._write(clip / "plan.json", plan)
    assert not cards(scene(clip))


def test_hand_edited_story_count_is_bounded_and_short_slots_dropped(clip):
    plan, words = read(clip / "plan.json"), read(clip / "words.json")
    original = plan["shots"][1]
    plan["shots"] = [{"from": 0, "layout": "solo"}]
    for start in (6, 10, 14):
        shot = copy.deepcopy(original)
        shot["from"] = start
        shot["graphic"]["facts"][0]["at"] = start + .5
        plan["shots"].append(shot)
    assert len(cards({"shots": render.timeline(plan, words, "story")[1]})) == 2
    plan["shots"] = [{"from": 0, "layout": "solo"}, original, {"from": 8, "layout": "solo"}]
    assert not cards({"shots": render.timeline(plan, words, "story")[1]})


@pytest.mark.parametrize("keep_early", [True, False])
def test_late_fact_is_dropped_instead_of_cut_off(clip, keep_early):
    plan, words = read(clip / "plan.json"), read(clip / "words.json")
    graphic = plan["shots"][1]["graphic"]
    kept = graphic["facts"] if keep_early else []
    late = {"text": "Example raised", "at": 11.9}
    graphic["facts"] = [*kept, late]
    pipeline._write(clip / "plan.json", plan)
    for pack in ("story", "zing"):
        theme = render.theme(pack)
        card, = cards({"shots": render.timeline(plan, words, theme.get("look"))[1]})
        assert card["graphic"]["claim"] == graphic["claim"]
        assert card["graphic"]["facts"] == kept
        items = receipt.added(clip, pack=theme)["items"]
        assert [(i["from"], i["what"]) for i in items if i["kind"] == "story"] == [
            (6, graphic["claim"]), *((f["at"], f["text"]) for f in kept)]
    final = planner.finalize(clip, plan, plan["visuals"])
    assert any(late["text"] in warning and "11.9" in warning for warning in final["warnings"])
    for look in ("story", None):
        card, = cards({"shots": render.timeline(final, words, look)[1]})
        assert card["graphic"]["claim"] == graphic["claim"]
        assert card["graphic"]["facts"] == kept
        assert 9 <= card["to"] <= 12
    assert not any(item["what"] == late["text"] for item in receipt.added(clip)["items"])


def test_story_tokens_are_available_in_older_packs_without_changing_their_colors(clip):
    data = scene(clip, pack="zing")
    original = render.theme("zing")
    assert data["theme"]["accent"] == original["accent"]
    assert data["theme"]["story_claim_bg"] == render.theme("story")["story_claim_bg"]


@pytest.mark.parametrize("source", ["commons", "local"])
@pytest.mark.parametrize("license", ["CC BY-NC 4.0", "CC BY-ND 4.0", "CC BY-NC-SA 2.0", "CC BY-NC-ND 4.0"])
def test_story_rechecks_restricted_licenses(clip, license, source):
    value = read(clip / "plan.json")["visuals"]["person"]
    manifest = read(clip / "visuals" / "manifest.json")
    manifest["person"][0].update(license=license, rights="cleared", source=source)
    pipeline._write(clip / "visuals" / "manifest.json", manifest)
    assert visuals.story_asset(clip, "person", value) is False


@pytest.mark.parametrize("found, rights", [
    ({"source": "nasa", "license": visuals.NASA_LICENSE, "creator": "NASA/JSC",
      "desc": "Photo copyright Example Agency, used with permission."}, "unknown"),
    ({"source": "nasa", "license": visuals.NASA_LICENSE, "creator": "NASA/JSC", "desc": "A crew."}, "cleared"),
    ({"source": "loc", "license": "No known restrictions on publication.",
      "rights_advisory": "No known restrictions on publication."}, "cleared"),
    ({"source": "loc", "license": "see source page", "rights_advisory": ""}, "unknown"),
])
def test_story_uses_a_photo_only_when_its_search_cleared_it(clip, found, rights):
    """The manifest drops the description and advisory that decided the rights, so both must still hold."""
    folder = clip / "visuals" / "person"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (1600, 1000), "#446688").save(folder / "found.jpg")
    c = visuals.cand(media_type="image", title="Example speaker", path=folder / "found.jpg", width=1600, height=1000,
                     score=1, **found)
    c["rights"], c["credit_text"] = visuals.rights_for(c)
    assert c["rights"] == rights
    query = visuals.Query({"query": "Example speaker"}, "photo", "context")
    record, = visuals.finalize([c], query, folder, 1)
    pipeline._write(clip / "visuals" / "manifest.json", {"person": [record]})
    value = {"path": str(folder / "found.jpg"), "credit": record["credit_text"], "rights": record["rights"]}
    assert visuals.story_asset(clip, "person", value) is (rights == "cleared")


def test_selected_story_assets_survive_finalize_to_scene_and_receipt(clip):
    raw = read(clip / "plan.json")
    raw["visual_requests"] = read(clip / "visuals" / "requests.json")
    manifest = read(clip / "visuals" / "manifest.json")
    selected = pick.chosen(clip / "visuals", raw["visual_requests"], manifest, {})
    final = planner.finalize(clip, planner.check(raw, 18), selected)
    assert set(final["visuals"]) == {"person", "company"}
    assert not any("dropped story" in line for line in final["fact_check"])
    assert set(scene(clip)["visuals"]) == {"person", "company"}
    pictures = [i for i in read(clip / "receipt.json")["items"] if i["kind"] == "picture"]
    assert {i["source"] for i in pictures} == {"https://example.org/person", "https://example.org/company"}
