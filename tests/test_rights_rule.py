"""One rights rule in every path that edits footage, pictures or music."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("PIL", reason="factory extra not installed")
from PIL import Image

from myzing import mcp_server, rights
from myzing.channels import registry
from myzing.cover.contract import inspect
from myzing.factory import batch, command, edit, pick, pipeline, receipt, scenes, visuals
from myzing.factory.tools import FactoryError
from myzing.lesson import LessonError
from myzing.lesson import render as lesson
from myzing.story import StoryError, contract, heads

NCND = "CC BY-NC-ND 4.0"
GRANT = "Jane Doe, email, 2026-12-01"
REFUSED = "NC, ND and unknown licenses are refused"


@pytest.mark.parametrize("text", [
    NCND, "CC BY-NC 4.0", "CC BY-ND 4.0", "CC-BY-NC-SA", "cc_by_nc_nd", "by-nc-nd", "Attribution-NonCommercial",
    "Attribution No Derivatives", "NoDerivs", "Non commercial use only", "No commercial use", "not for commercial use",
    "https://creativecommons.org/licenses/by-nc-nd/4.0/"])
def test_restricted_licenses(text):
    assert rights.restricted(text)


@pytest.mark.parametrize("text", ["", None, "CC BY 4.0", "CC BY-SA 4.0", "CC0", "Public domain", "Licensed for commercial use",
                                  "Granted by Andrew Hand, 2nd unit", "own"])
def test_licenses_the_rule_leaves_alone(text):
    assert not rights.restricted(text)


def test_settle_needs_a_claim_and_keeps_it():
    assert rights.settle("CC BY 4.0", named="attribution") == "attribution"
    assert rights.settle(NCND, permission=GRANT) == "permission"
    assert rights.settle(NCND, rights="own") == "own"
    assert rights.settle("Press kit", rights="unknown") == "unknown"
    for bad in ({}, {"rights": "unknown"}, {"rights": "licensed"}, {"rights": "permission"}, {"permission": "  "}):
        with pytest.raises(ValueError, match="does not let you edit"):
            rights.settle(NCND, **bad)
    for bad in ({}, {"permission": GRANT, "rights": "unknown"}, {"rights": "cleared"}, {"permission": "x" * 301}):
        with pytest.raises(ValueError):
            rights.settle("Press kit", **bad)


# --- the source footage -------------------------------------------------------------------------------------------
@pytest.fixture
def media(tmp_path):
    file = tmp_path / "talk.mp4"
    file.write_bytes(b"local episode")
    return file


def config(root):
    return json.loads((root / "factory.json").read_text(encoding="utf-8"))


def test_new_refuses_a_restricted_source_without_permission(tmp_path, media, capsys):
    root = tmp_path / "p"
    new = ["new", str(root), "--media", str(media), "--license", NCND]
    for claim in ("unknown", "licensed", "permission"):
        assert command.run([*new, "--rights", claim]) == 2
        assert REFUSED in capsys.readouterr().err and not root.exists()
    assert command.run([*new, "--permission", GRANT]) == 0
    assert {k: config(root)[k] for k in ("rights", "license", "permission")} == {
        "rights": "permission", "license": NCND, "permission": GRANT}


def test_new_asks_who_holds_the_rights(tmp_path, media, capsys):
    root = tmp_path / "p"
    assert command.run(["new", str(root), "--media", str(media)]) == 2
    assert "own, licensed, permission or unknown" in capsys.readouterr().err and not root.exists()
    assert command.run(["batch", str(tmp_path), "--out", str(tmp_path / "out")]) == 2
    assert "own, licensed, permission or unknown" in capsys.readouterr().err and not (tmp_path / "out").exists()
    assert command.run(["new", str(root), "--media", str(media), "--rights", "unknown"]) == 0
    assert config(root)["rights"] == "unknown"


def test_mcp_new_follows_the_same_rule(tmp_path, media):
    root = str(tmp_path / "p")
    assert "own, licensed, permission or unknown" in mcp_server.h_factory_new(root, str(media))["error"]
    assert REFUSED in mcp_server.h_factory_new(root, str(media), rights="unknown", license=NCND)["error"]
    assert not (tmp_path / "p").exists()
    result = mcp_server.h_factory_new(root, str(media), license=NCND, permission=GRANT)
    assert result["ok"] and result["rights"] == "permission"


def test_batch_reads_the_license_beside_the_video(tmp_path, media):
    media.with_suffix(".info.json").write_text(json.dumps({"title": "Talk", "license": "by-nc-nd"}), encoding="utf-8")
    settings = batch._settings(media, {"rights": "licensed"})
    with pytest.raises(FactoryError, match=REFUSED):
        pipeline.init(tmp_path / "p", media, **settings)
    pipeline.init(tmp_path / "p", media, **batch._settings(media, {"rights": "own"}))
    assert config(tmp_path / "p")["license"] == "by-nc-nd"


def test_a_channel_grant_cannot_be_a_restricted_license(monkeypatch):
    def src(status, grant):
        return {"id": "club", "kind": "podcast", "name": "Club", "url": "", "rights": {"status": status, "grant": grant}}
    assert registry.effective_rights(src("licensed", NCND)) == "unknown"
    assert registry.effective_rights(src("licensed", "CC BY 4.0")) == "licensed"
    assert registry.effective_rights(src("permission", f"{GRANT}, for the {NCND} episodes")) == "permission"
    channel = {"name": "Stories", "network": {}, "factory": {}, "sources": [src("licensed", NCND)]}
    monkeypatch.setattr(registry, "load", lambda slug: channel)
    settings = registry.project_settings("stories", "club")
    assert settings["rights"] == "unknown" and settings["license"] == NCND      # so a new project is refused
    channel["sources"] = [src("permission", GRANT)]
    settings = registry.project_settings("stories", "club")
    assert settings["rights"] == "permission" and settings["permission"] == GRANT


# --- pictures in a clip -------------------------------------------------------------------------------------------
@pytest.fixture
def clip(tmp_path):
    d = tmp_path / "p" / "clip01"
    words = [{"w": f"word{i}", "os": i * .5, "oe": i * .5 + .4} for i in range(24)]
    prompt = "A woman waits at a station."
    pipeline._write(d.parent / "factory.json", {"pack": "reenact", "rights": "unknown"})
    pipeline._write(d / "words.json", {"words": words, "duration": 12.})
    pipeline._write(d / "plan.json", {"hook": "Wait", "shots": [], "characters": {}, "scenes": [
        {"id": "station", "first_word": 6, "last_word": 11, "from": 3., "to": 5.9, "prompt": prompt}]})
    return d


@pytest.fixture
def still(tmp_path):
    file = tmp_path / "picture.png"
    Image.new("RGB", (720, 1280), "#864511").save(file)
    return file


def attach(clip, still, **values):
    return scenes.attach(clip, "station", still, **{
        "kind": "photo", "made_with": "camera", "source": "https://example.org/photo", **values})


def test_attach_refuses_nc_nd_unless_permission_is_recorded(clip, still):
    for kind in ("photo", "generated"):
        with pytest.raises(ValueError, match=REFUSED):
            attach(clip, still, kind=kind, license=NCND)
    with pytest.raises(ValueError, match=REFUSED):
        attach(clip, still, license=NCND, rights="unknown")
    assert not (clip / "scenes" / "manifest.json").exists()
    entry = attach(clip, still, license=NCND, permission=GRANT)
    assert (entry["rights"], entry["permission"], entry["license"]) == ("permission", GRANT, NCND)
    row, = receipt.added(clip)["items"]
    assert (row["rights"], row["permission"], row["license"]) == ("permission", GRANT, NCND)


def test_attach_uses_unknown_only_when_it_is_said(clip, still):
    with pytest.raises(ValueError, match="--rights"):
        attach(clip, still, license="unknown")
    assert attach(clip, still, license="unknown", rights="unknown")["rights"] == "unknown"
    result = receipt.added(clip)
    assert result["items"][0]["rights"] == "unknown" and result["rights"] == "unknown"


@pytest.mark.parametrize("values, label", [
    ({"license": "CC BY 4.0"}, "attribution"), ({"license": "CC0"}, "cleared"),
    ({"kind": "own"}, "own"), ({"kind": "generated"}, "generated"), ({"kind": "generated", "license": "tool terms"}, "generated")])
def test_attach_labels_what_it_can_name(clip, still, values, label):
    assert attach(clip, still, **values)["rights"] == label
    assert receipt.added(clip)["items"][0]["rights"] == label


def test_attach_command_takes_rights_and_permission(clip, still, capsys):
    args = ["scenes", "attach", str(clip), "station", str(still), "--made-with", "camera", "--kind", "photo",
            "--source", "https://example.org/photo", "--license", NCND]
    assert command.run(args) == 2 and REFUSED in capsys.readouterr().err
    assert command.run([*args, "--permission", GRANT]) == 0
    assert json.loads(capsys.readouterr().out)["permission"] == GRANT


def test_a_still_attached_before_the_rule_stops_rendering_or_is_marked(clip, still):
    attach(clip, still, license="CC BY 4.0")
    path = clip / "scenes" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["station"]["rights"]
    for license, status, label in ((NCND, "NC or ND license without recorded permission", None),
                                   ("Press kit", "attached", "unknown"), ("CC BY 4.0", "attached", "attribution")):
        manifest["station"]["license"] = license
        pipeline._write(path, manifest)
        row, = scenes.inventory(clip, scenes.planned(clip))
        assert row["status"] == status and row.get("attachment", {}).get("rights") == label
    manifest["station"]["license"] = NCND
    pipeline._write(path, manifest)
    result = receipt.added(clip)
    assert not result["items"] and result["skipped_scenes"][0]["id"] == "station"


def test_search_and_picks_never_use_a_restricted_picture(tmp_path):
    q = visuals.Query({"query": "moon"}, "photo", "context")
    log = {"rejected": []}
    cands = [visuals.cand("commons", "image", title="Moonrise", license=NCND, base=1.0),
             visuals.cand("commons", "image", title="Moon", license="CC BY 4.0", base=1.0)]
    assert [c["title"] for c in visuals.rank(cands, q, log)] == ["Moon"]
    assert log["rejected"] == [{"title": "Moonrise", "source": "commons", "why": "NC or ND license"}]
    # A manifest saved by an older search can still hold one.
    row = {"path": "v1/a.jpg", "title": "Moonrise", "source": "commons", "license": NCND, "rights": "unknown"}
    for picks in ({}, {"v1": {"pick": 0}}):
        assert pick.chosen(tmp_path, [{"id": "v1"}], {"v1": [row]}, picks) == {}


def test_choosing_a_restricted_picture_by_hand_says_why(clip):
    pipeline._write(clip / "plan-raw.json", {"visual_requests": [{"id": "v1"}]})
    pipeline._write(clip / "visuals" / "manifest.json", {"v1": [{"path": "v1/a.jpg", "license": NCND}]})
    with pytest.raises(FactoryError, match="NC or ND license"):
        edit.visual(clip.parent, "clip01", "v1", 0)
    assert not (clip / "visuals" / "picks.json").exists()


# --- covers -------------------------------------------------------------------------------------------------------
def cover(tmp_path, **source):
    Image.new("RGB", (1280, 720)).save(tmp_path / "frame.png")
    return inspect({"version": 1, "frame": {"src": "frame.png", "w": 1280, "h": 720, "face": {"cx": .5, "cy": .4, "fh": .3}},
                    "source": {"name": "City Desk", "url": "https://example.org/talk", **source},
                    "plate": {"top": "Two ships", "bottom": "One harbor"}}, tmp_path)


def test_cover_refuses_a_restricted_frame_without_permission(tmp_path):
    made, report = cover(tmp_path, rights=NCND)
    assert made is None and [p["path"] for p in report["problems"]] == ["source.rights"]
    assert report["checks"]["source_rights"] == "failed"
    made, report = cover(tmp_path, rights=NCND, permission=GRANT)
    assert made.to_dict()["source"]["permission"] == GRANT and report["valid"]
    assert cover(tmp_path, rights=f"own footage, published as {NCND}")[1]["valid"]
    assert not cover(tmp_path, rights=NCND, permission="  ")[1]["valid"]


def test_cover_marks_unknown_rights_and_refuses_a_shrug(tmp_path):
    made, report = cover(tmp_path, rights="unknown")
    assert made and "source.rights" in [w["path"] for w in report["warnings"]]
    for text in ("n/a", "TBD", "?", "none", "-"):
        assert not cover(tmp_path, rights=text)[1]["valid"], text
    assert "source.rights" not in [w["path"] for w in cover(tmp_path, rights="public-domain")[1]["warnings"]]


# --- stories and lessons ------------------------------------------------------------------------------------------
def picture(**values):
    return {"path": "drawing.png", "credit": "Jane Doe", "license": NCND, "source_url": "https://example.org/drawing", **values}


def test_story_pictures_take_recorded_permission_and_a_stated_unknown():
    assert any(REFUSED in e for e in heads.photo_errors(picture()))
    assert any(REFUSED in e for e in heads.photo_errors(picture(rights="unknown")))
    assert any(REFUSED in e for e in heads.photo_errors(picture(license="unknown")))
    assert heads.photo_errors(picture(permission=GRANT)) == []
    assert heads.photo_rights(picture(permission=GRANT)) == "permission"
    assert heads.photo_errors(picture(license="unknown", rights="unknown")) == []
    assert heads.photo_rights(picture(license="unknown", rights="unknown")) == "unknown"
    with pytest.raises(StoryError):
        heads.photo_rights(picture(rights=["own"]))


@pytest.mark.parametrize("place", ["photos", "images", "music"])
def test_story_contract_accepts_the_two_statements_everywhere(place):
    story = {"photos": lambda p: {"cast": {"ada": {"name": "Ada", "photos": [p]}}},
             "images": lambda p: {"images": {"drawing": p}}, "music": lambda p: {"music": p}}[place]

    def problems(**values):
        return [e for e in contract.check(story(picture(**values))) if e.startswith(("cast", "images", "music"))]
    assert any(REFUSED in e for e in problems())
    assert problems(permission=GRANT) == []
    assert problems(license="unknown", rights="unknown") == []


def test_lesson_music_follows_the_rule(tmp_path, monkeypatch):
    track = tmp_path / "track.mp3"
    track.write_bytes(b"audio")
    tags = {}
    monkeypatch.setattr(lesson, "ffprobe", lambda: "ffprobe")
    monkeypatch.setattr(lesson, "run", lambda *a, **k: SimpleNamespace(stdout=json.dumps({"format": {"tags": tags}})))
    assert lesson._music_record(track, None)["rights"] == "unknown"
    assert lesson._music_record(track, "Calm, Jane Doe, CC BY 4.0")["rights"] == "attribution"
    for credit in (f"Calm, Jane Doe, {NCND}", None):
        if credit is None:
            tags["LICENSE"] = NCND
        with pytest.raises(LessonError, match=REFUSED):
            lesson._music_record(track, credit)
    record = lesson._music_record(track, None, GRANT)
    assert record["rights"] == "permission" and record["permission"] == GRANT
