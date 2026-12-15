"""Agent workflows from local, attributed evidence to an original edit."""

from datetime import date, timedelta
from pathlib import Path
import threading
import time

import pytest

from myzing import mcp_server as m, storage
from myzing.creative import catalog, evidence, feeds, jobs, library, live, sound, vision
from test_creative import _answer, _json, indexed  # noqa: F401
from test_creative_directing import answers
from test_creative_live import save


def finish(start, state="done"):
    assert start["ok"] and start["state"] == "started", start
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = m.h_creative_status(start["job"])
        if status.get("state") != "running":
            assert status["state"] == state, status
            assert status["ok"] == (state in ("open", "done"))
            return status.get("result", status)
        time.sleep(.01)
    pytest.fail(f"worker never finished {start}")


def test_agent_reference_to_receipt(indexed, tmp_path):
    film = indexed["id"]
    assert m.h_creative_library()["films"][0]["id"] == film
    packet = m.h_creative_packet(film)
    assert packet["counts"]["frames"] > 1 and packet["first_sheets"]
    assert packet["answer"]["sha256"] == indexed["sha256"]
    assert not m.h_creative_packet(film, "unknown")["ok"]
    assert not m.h_creative_library(limit=51)["ok"]
    assert not m.h_creative_find(kind="unlisted")["ok"]
    frames = m.h_creative_packet(film, "frames", limit=2)
    assert frames["items"] == indexed["frames"][:2] and frames["next_offset"] == 2
    more = m.h_creative_packet(film, "frames", offset=frames["next_offset"])
    assert more["items"] == indexed["frames"][2:] and more["next_offset"] is None
    screen = m.h_creative_packet(film, "screen")
    assert "@founder" in screen["items"][0]["text"]
    checked = dict(packet["answer"], **_answer(indexed))
    result = m.h_creative_review(film, checked)
    assert result["ok"] and result["director_notes"] == 1
    assert not m.h_creative_review(film, checked, mode="append")["ok"]  # stale base
    moment = m.h_creative_find("X posts", status="director")["moments"][0]
    assert moment["film"] == film and moment["start"] == 3.1 and moment["choice"] is None
    assert m.h_creative_rate(moment["id"], "keep")["ok"]
    assert m.h_creative_find(kept=True)["total"] == 1
    assert m.h_creative_learn({"version": 1, "kind": "zing-creative-choices",
                               "changes": [{"id": moment["id"], "old": "keep", "choice": "clear"}]})["updated"] == 1
    assert m.h_creative_find(kept=True)["total"] == 0
    inputs = dict(films=[film], topic="A screen share", resources="Desk and camera")
    request = m.h_creative_brainstorm(**inputs)
    assert request["ok"] and request["schema"] and request["anchors"] == [moment["id"]]
    dest = str(tmp_path / "ideas")
    assert not m.h_creative_brainstorm(**inputs, out=dest, revision="old", answer=answers())["ok"]
    assert not Path(dest).exists()
    pitches = m.h_creative_brainstorm(**inputs, out=dest, revision=request["revision"], answer=answers())
    assert len(pitches["boards"]) == 3 and Path(pitches["ideas"]).is_file()
    assert "zing-board-export.json" in pitches["next"]
    ready = m.h_creative_plan("The call", str(tmp_path / "my-plan"), board=pitches["boards"][0])
    assert ready["ok"] and ready["takes"] == 1 and ready["shots"] == 4
    assert Path(ready["rehearsal"]).is_file() and Path(ready["shot_list"]).is_file()
    assert Path(ready["takes_folder"]).is_dir()
    takes = tmp_path / "takes"
    takes.mkdir()
    preview = m.h_creative_prepare(ready["plan"], takes=str(takes), out=str(tmp_path / "today.html"))
    assert preview["pickups"] == [1] and Path(preview["report"]).is_file()
    (takes / "01.mov").write_bytes(b"a new performance")
    assert m.h_creative_prepare(ready["plan"], takes=str(takes))["ready_to_assemble"]
    edit = m.h_creative_assemble(ready["plan"], str(tmp_path / "edit.json"), takes=str(takes))
    assert edit["ok"] and "01.mov" in Path(edit["file"]).read_text("utf-8")
    assert not m.h_creative_assemble(ready["plan"], str(tmp_path / "bad.json"),
                                     clips=[str(library.film_dir(film) / "media.mp4")])["ok"]
    assert not m.h_creative_outcome(ready["plan"], 104, 40)["ok"]
    for actual in (71, 74):
        assert m.h_creative_outcome(ready["plan"], actual, 70)["ok"]
    report = m.h_creative_patterns()
    note = next(row for row in report["techniques"] if row["tag"] == "tweet-screenshot")
    assert note["edits"] == 1 and note["mean_delta"] == 4 and note["above"] == 1
    assert not m.h_creative_patterns("conversion")["techniques"][0]["edits"]
    alt = m.h_creative_plan("A reply", str(tmp_path / "alt"), picks=[moment["id"]], seconds=4,
                            directions=["Point at the time on the reply."])
    assert alt["duration"] == 4 and alt["shots"] == 1


def test_oversized_cue_preserves_pagination(tmp_path, zing_workspace):
    source = save(tmp_path / "selected", transcript=[
        dict(start=0, end=5, text="x" * 180_000), dict(start=5, end=6, text="Last line")])
    record, _ = library.capture(str(source.parent))
    page = m.h_creative_packet(record["id"], section="speech")
    assert page["items"][0]["omitted"] and len(str(page)) < 1000
    assert page["next_offset"] == 1 and "creative packet" in page["full_packet"]
    rest = m.h_creative_packet(record["id"], section="speech", offset=page["next_offset"])
    assert rest["items"][0]["text"] == "Last line" and rest["next_offset"] is None


def test_agent_sound_credits_and_local_drafts(indexed, monkeypatch, tmp_path, capsys):
    film = indexed["id"]
    link = "https://www.instagram.com/reels/audio/123456/"
    assert not m.h_creative_sound(film, title="Unverified", url="https://unrelated.test/")["ok"]
    result = m.h_creative_sound(film, title="Glass", artist="Studio", url=link)
    assert result["credit"]["source"] == "checked"
    assert m.h_creative_sounds("glass")["sounds"][0]["use"] is None
    assert _json(capsys, "sounds", "Glass") == m.h_creative_sounds("glass")["sounds"]
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    last = (date.today() - timedelta(days=8)).isoformat()
    def row(i, author, day):
        return dict(id=i, author=author, credit=dict(url=link, published=day))
    usage = sound.recent([row(1, "One", yesterday), row(2, "@one", yesterday), row(3, "Two", last)])
    assert usage[1]["week"] == usage[1]["previous"] == 1
    monkeypatch.setenv("ZING_CREATIVE_YAMNET", str(tmp_path / "model"))
    monkeypatch.setattr(sound, "detect", lambda *a: [])
    assert finish(m.h_creative_sound(film))["credit"]["title"] == "Glass"
    monkeypatch.setattr(vision, "suggest", lambda *a, **kw: (_answer(indexed), []))
    draft = finish(m.h_creative_suggest(film))
    assert draft["suggestions"] == 1
    assert m.h_creative_packet(film, "draft")["total"] == 1
    assert "already" in finish(m.h_creative_suggest(film), "failed")["error"]
    monkeypatch.setattr(library, "rescan", lambda fid: library.load(fid))
    assert finish(m.h_creative_rescan(film))["screen_samples"] == 1


def test_agent_one_shot_sync_and_player(zing_workspace, monkeypatch, tmp_path):
    shelf = tmp_path / "chosen"
    save(shelf)
    assert finish(m.h_creative_sync([str(shelf)]))["baseline"] == 1
    save(shelf, "B")
    assert len(finish(m.h_creative_sync([str(shelf)]))["imported"]) == 1
    assert finish(m.h_creative_sync([str(shelf)]))["imported"] == []
    imported = finish(m.h_creative_study(str(shelf / "B")))
    assert imported["created"] is False
    assert m.h_creative_library()["total"] == 1
    assert not m.h_creative_player(shelves=[str(shelf)])["ok"]
    assert not m.h_creative_player(live=True)["ok"]
    assert Path(m.h_creative_player()["library"]).is_file()
    def fake_run(session, port, on_ready, stop):
        assert port == 8787 and session.new_only and session.shelves == [shelf.resolve()]
        on_ready()
        assert stop.wait(5)
    monkeypatch.setattr(live, "run", fake_run)
    started = m.h_creative_player(live=True, shelves=[str(shelf)], confirmed=True)
    assert finish(started, "open")["job"] == started["job"]
    assert not m.h_creative_player(live=True, confirmed=True)["ok"]
    assert m.h_creative_player(stop_job=started["job"])["state"] == "closing"
    for _ in range(100):
        if m.h_creative_status(started["job"])["state"] == "done":
            break
        time.sleep(.01)
    assert m.h_creative_status(started["job"])["result"] == {"closed": True}
    assert not m.h_creative_player(stop_job=started["job"])["ok"]


def test_agent_selected_public_sources(zing_workspace, monkeypatch, capsys):
    assert not m.h_creative_study("lowkey:brand/demo")["ok"]
    assert not m.h_creative_study("https://video.example/movie.mp4")["ok"]
    assert not m.h_creative_study("https://video.example/movie.mp4", allow_download="false")["ok"]
    assert not m.h_creative_catalog()["ok"]
    assert not m.h_creative_sources("follow", "lowkey")["ok"]
    assert not m.h_creative_sources("follow", "lowkey", confirmed=1)["ok"]
    assert not m.h_creative_status("../status")["ok"]
    monkeypatch.delenv("UOINK_TOKEN", raising=False)
    row = dict(ref="lowkey:desk/one", company="Desk", title="Timer", url="https://example.test")
    monkeypatch.setattr(catalog, "gallery", lambda: [row])
    assert m.h_creative_catalog("Timer", allow_network=True)["films"] == [row]
    result = finish(m.h_creative_sources("follow", "lowkey", confirmed=True))
    assert result["report"]["baseline"] == 1 and not result["report"]["imported"]
    assert _json(capsys, "sources")["following"] == {"lowkey": False}
    assert finish(m.h_creative_sources("check", "lowkey", confirmed=True))["report"]["imported"] == []
    assert m.h_creative_sources("stop", "lowkey", confirmed=True)["following"] == {}
    assert m.h_creative_sources()["following"] == {}
    assert not m.h_creative_sources("check", "lowkey")["ok"]
    assert not feeds.selected()
    refused = finish(m.h_creative_sources("follow", "https://www.tiktok.com/@example",
                                          confirmed=True, mirror=True), "failed")
    assert "UOINK_TOKEN" in refused["error"] and not feeds.selected()


def test_job_ownership_clean_failure_and_workspace(zing_workspace, monkeypatch, tmp_path):
    root = tmp_path / "separate"
    done = threading.Event()
    def work():
        assert done.wait(5)
        assert storage.workspace_root() == root.resolve()
        raise ValueError("failed https://host.test/video?token=private-credential")
    with storage.use_workspace(root):
        running = m.h_creative_status("a"*16)
        assert not running["ok"] and not root.exists()
        start = jobs.start("test", work)
        assert jobs.status(start["job"])["state"] == "running"
        with pytest.raises(ValueError, match="already running"):
            jobs.start("another", work)
    try:
        assert not m.h_creative_status(start["job"])["ok"]
    finally:
        done.set()
    with storage.use_workspace(root):
        failed = finish(dict(start, ok=True), "failed")
        assert "private-credential" not in str(failed)
        data = root / "creative" / ".jobs" / start["job"] / "status.json"
        assert "private-credential" not in data.read_text("utf-8")
        evidence.save(data, dict(state="running", job=start["job"]))
        assert m.h_creative_status(start["job"])["state"] == "interrupted"
        with monkeypatch.context() as patch:
            patch.setattr(threading.Thread, "start", lambda _: (_ for _ in ()).throw(RuntimeError("cannot start")))
            assert not m.h_creative_sync([str(tmp_path)])["ok"]
        assert finish(dict(jobs.start("retry", lambda: {"value": 1}), ok=True))["value"] == 1
