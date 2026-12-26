import hashlib
import json
import subprocess
import sys

import pytest
from PIL import Image

from myzing.factory import command, pipeline, plan, postcopy, receipt, render, scenes
from myzing.factory.judge import Judge
from test_factory_reenact_plan import answer, beat, speech


@pytest.fixture
def clip(tmp_path):
    d = tmp_path / "clip01"
    pipeline._write(tmp_path / "factory.json", {"pack": "reenact", "scene_tag": False})
    pipeline._write(d / "words.json", {"words": speech(), "duration": 20})
    pipeline._write(d / "cams.json", {"cams": [], "frames": 600, "size": [1280, 720]})
    plan.finalize(d, answer(beat(), beat("home", 25, 30)), {})
    return d


@pytest.fixture
def still(tmp_path):
    file = tmp_path / "picture.png"
    Image.new("RGB", (720, 1280), "#864511").save(file)
    return file


@pytest.mark.parametrize("fields", [
    {"made_with": " "}, {"kind": "video"}, {"kind": "photo", "license": "CC BY"},
    {"kind": "photo", "source": "local.jpg", "license": "CC BY"},
    {"kind": "photo", "source": "https://example.org/image"},
])
def test_attach_requires_provenance(clip, still, fields):
    with pytest.raises(ValueError):
        scenes.attach(clip, "station", still, **{"made_with": "test camera", "kind": "own", **fields})
    assert not (clip / "scenes/manifest.json").exists()


@pytest.mark.parametrize("bad", ["bytes", "small", "animated", "truncated"])
def test_bad_replacement_preserves_the_verified_attachment(clip, still, bad):
    entry = scenes.attach(clip, "station", still, kind="own", made_with="fixture")
    if bad == "bytes":
        still.write_bytes(b"not an image")
    elif bad == "small":
        Image.new("RGB", (1920, 719)).save(still)
    elif bad == "animated":
        Image.new("RGB", (720, 720)).save(still, save_all=True, append_images=[Image.new("RGB", (720, 720), "red")])
    else:
        still.write_bytes(still.read_bytes()[:200])
    with pytest.raises(ValueError):
        scenes.attach(clip, "station", still, kind="generated", made_with="fixture")
    assert scenes.inventory(clip, scenes.planned(clip))[0]["attachment"] == entry


def test_attach_works_after_an_earlier_attach_was_killed(clip, still):
    """A killed attach leaves files behind, but the system drops its lock."""
    script = """
import os, sys
from pathlib import Path
from myzing.factory import pipeline, scenes
pipeline._write = lambda *args: os._exit(9)
scenes.attach(Path(sys.argv[1]), "station", Path(sys.argv[2]), kind="own", made_with="fixture")
"""
    assert subprocess.run([sys.executable, "-c", script, str(clip), str(still)], timeout=60).returncode == 9
    scenes.attach(clip, "station", still, kind="own", made_with="fixture")
    assert scenes.inventory(clip, scenes.planned(clip))[0]["status"] == "attached"


@pytest.mark.parametrize("fmt,extension", [("PNG", ".png"), ("JPEG", ".jpg"), ("WEBP", ".webp")])
def test_cli_attach_and_inspect_identifies_image_by_content(clip, still, capsys, fmt, extension):
    Image.new("RGB", (720, 900)).save(still, format=fmt)
    assert command.run(["scenes", "attach", str(clip), "station", str(still), "--made-with", "fixture",
                        "--kind", "photo", "--source", "https://example.org/station", "--license", "CC BY"]) == 0
    entry = json.loads(capsys.readouterr().out)
    assert entry["file"] == "station" + extension
    assert (entry["width"], entry["height"], entry["bytes"], entry["sha256"]) == (
        720, 900, still.stat().st_size, hashlib.sha256(still.read_bytes()).hexdigest())
    assert (clip / "scenes" / entry["file"]).read_bytes() == still.read_bytes()
    assert command.run(["scenes", "list", str(clip), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["status"] for r in rows] == ["attached", "missing"]
    assert rows[0]["attachment"] == entry


@pytest.mark.parametrize("shape", ["9x16", "16x9", "1x1"])
def test_timeline_falls_back_to_speaker_and_keeps_audio(clip, still, shape):
    def data(pack):
        return render.scene_data(clip, shape, pack, parallax=False, front=False, sharpen=False)

    assert [s["layout"] for s in data("reenact")["shots"]] == ["solo"]
    scenes.attach(clip, "station", still, kind="own", made_with="fixture")
    rendered = data("reenact")
    assert [(s["layout"], s["from"], s["to"]) for s in rendered["shots"]] == [
        ("solo", 0, 2.5), ("scene", 2.5, 5), ("solo", 5, 20.45)]
    assert "atrim" not in render.audio_filter(rendered)
    assert "scenes" not in data("desk")
    (clip / "scenes/station.png").write_bytes(b"changed")
    assert [s["layout"] for s in data("reenact")["shots"]] == ["solo"]
    assert data("reenact")["scenes"][0]["status"] == "changed"


def test_disclosure_matches_renderable_stills_and_survives_tag_opt_out(clip, still):
    scenes.attach(clip, "station", still, kind="generated", made_with="fixture model", license="test terms")
    result = receipt.added(clip)
    item, = result["items"]
    assert (item["kind"], item["what"], item["source"], item["license"]) == (
        "scene", beat()["prompt"], "generated image, supplied by the user (fixture model)", "test terms")
    assert result["skipped_scenes"] == [{"id": "home", "reason": "missing"}] and result["scene_tag"] == "off"
    original = {k: "Train" for k in postcopy.FIELDS}
    post = postcopy.disclose_scenes(original, result)
    assert post["youtube_title"] == "Train"
    for key in ("x", "instagram", "tiktok", "first_comment"):
        assert post[key].splitlines() == ["Train", postcopy.SCENE_DISCLOSURE]
    assert postcopy.disclose_scenes(post, result) == post
    scenes.attach(clip, "station", still, kind="photo", made_with="fixture",
                  source="https://example.org/train", license="CC BY")
    photo = receipt.added(clip)
    assert photo["items"][0]["source"] == "https://example.org/train"
    assert postcopy.disclose_scenes(post, photo) == original
    plan.finalize(clip, answer({**beat(), "prompt": "A different station."}), {})
    assert receipt.added(clip)["items"] == []


def test_resume_tracks_attachment_replacement_and_records_each_shape(clip, still, monkeypatch):
    cfg = {**pipeline.SETTINGS, "pack": "reenact", "shapes": ["9x16", "16x9"]}
    pipeline._write(clip.parent / "factory.json", cfg)
    pipeline._write(clip / "post.json", {k: "Home" for k in postcopy.FIELDS})
    judge = Judge(clip.parent)
    judge.save("clip01-plan", answer(beat(), beat("home", 25, 30)))
    monkeypatch.setattr(pipeline, "_context", lambda *args: None)
    calls = []

    def encode(d, shape, pack):
        data = render.scene_data(d, shape, pack, parallax=False, front=False, sharpen=False)
        tag = render.suffix(shape, pack)
        pipeline._write(d / f"data{tag}.json", data)
        out = d / f"clip{tag}.mp4"
        out.write_bytes(b"test encoder")
        receipt.record_render(d, out, pack, data)
        calls.append(shape)

    monkeypatch.setattr(render, "render", encode)

    def advance():
        calls.clear()
        assert pipeline._clip(clip.parent, 1, {"hook": "Home"}, judge, clip / "cut.mp4", cfg, [], lambda m: None) == []
        return calls.copy()

    assert advance() == cfg["shapes"]
    assert advance() == []
    scenes.attach(clip, "station", still, kind="generated", made_with="fixture model")
    assert advance() == cfg["shapes"]
    assert advance() == []
    wide = clip / "clip-16x9-reenact"
    assert pipeline._read(wide.with_suffix(".receipt.json"))["items"][0]["provenance"] == "generated"
    assert postcopy.SCENE_DISCLOSURE in pipeline._read(wide.with_suffix(".post.json"))["instagram"]
    cfg["scene_tag"] = False
    pipeline._write(clip.parent / "factory.json", cfg)
    assert advance() == cfg["shapes"]
    assert pipeline._read(clip / "receipt.json")["scene_tag"] == "off"
    scenes.attach(clip, "station", still, kind="own", made_with="fixture")
    assert advance() == cfg["shapes"]
    assert pipeline._read(clip / "post.json")["instagram"] == "Home"


@pytest.mark.usefixtures("sound_left_as_is")
def test_tag_is_on_by_default_and_a_real_render_writes_the_receipt(clip, still, monkeypatch):
    pipeline._write(clip.parent / "factory.json", {"pack": "reenact"})
    pipeline._write(clip / "post.json", {k: "Home" for k in postcopy.FIELDS})
    scenes.attach(clip, "station", still, kind="generated", made_with="test model")
    data = render.scene_data(clip, "9x16", "reenact", parallax=False, front=False, sharpen=False)
    assert data["sceneTag"] is True
    monkeypatch.setattr(render, "ffmpeg", lambda: "ffmpeg")       # no encoder runs here
    monkeypatch.setattr(render, "capture", lambda *a, **k: None)
    monkeypatch.setattr(render, "run", lambda *a, **k: a[-1].write_bytes(b"encoded"))
    monkeypatch.setattr(render.tools, "run", lambda *a, **k: None)
    out = render.render(clip, "9x16", "reenact", parallax=False, front=False, sharpen=False)
    record = pipeline._read(out.with_suffix(".receipt.json"))
    assert record["scene_tag"] == "on" and [i["provenance"] for i in record["items"]] == ["generated"]
    assert postcopy.SCENE_DISCLOSURE in pipeline._read(out.with_suffix(".post.json"))["x"]


def test_custom_pack_keeps_its_look_until_a_still_is_attached():
    pack = {"scenes": True, "look": "desk"}
    assert not render.story_cut(pack, [{"id": "a", "status": "missing"}])
    assert render.story_cut(pack, [{"id": "a", "status": "attached"}])
    assert render.story_cut({"scenes": True, "cap_glow": True}, [])
    assert not render.story_cut({"cap_glow": True}, [{"id": "a", "status": "attached"}])


def test_custom_pack_receipt_reports_missing_stills_and_keeps_the_desk_timeline(clip, still):
    pack = {**render.theme("desk"), "scenes": True}
    words = pipeline._read(clip / "words.json")
    planned = pipeline._read(clip / "plan.json")
    rows = scenes.inventory(clip, planned["scenes"])
    assert render.clip_timeline(planned, words, pack, rows) == render.timeline(planned, words, pack.get("look"), None)
    waiting = receipt.added(clip, pack=pack)
    assert [r["id"] for r in waiting["skipped_scenes"]] == ["station", "home"] and waiting["by_kind"]["scene"] == 0
    scenes.attach(clip, "station", still, kind="own", made_with="test camera")
    rows = scenes.inventory(clip, planned["scenes"])
    assert [s.get("layout") for s in render.clip_timeline(planned, words, pack, rows)[1]].count("scene") == 1
    assert receipt.added(clip, pack=pack)["by_kind"]["scene"] > 0
