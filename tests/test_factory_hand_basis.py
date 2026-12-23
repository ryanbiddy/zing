"""Hand picks timed against a supplied transcript move with it when the sync check shifts it."""
from __future__ import annotations

import pytest

from myzing.factory import pipeline, scout, transcript_sync
from myzing.factory.tools import FactoryError


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "p"
    pipeline._write(root / "transcript.json", [{"s": float(i), "e": i + 1.0, "text": f"w{i}"} for i in range(0, 4000, 2)])
    pipeline._write(root / "factory.json", {"transcript_sync": {"status": "pending"}, "transcript_offset": 0.0})
    pipeline._write(root / "source.json", {"media": str(tmp_path / "ep.mp4")})
    return root


def test_transcript_basis_waits_for_the_sync_offset_and_moves_once(project, monkeypatch):
    pipeline.add_clip(project, 1373.36, 1452.96, basis="transcript")
    pipeline.add_clip(project, 100, 140)                       # a video-time pick never moves
    moments = pipeline.load_moments(project)["moments"]
    assert moments[0]["basis"] == "transcript" and "basis" not in moments[1]
    monkeypatch.setattr(transcript_sync, "check", lambda *a, **k: {"status": "matched", "method": "probes", "probes": [{}, {}], "offset": 322.917})
    monkeypatch.setattr(pipeline, "_shift_transcript", lambda project, media, offset: pipeline._read(project / "transcript.json"))
    cfg = pipeline._read(project / "factory.json")
    pipeline._sync_transcript(project, project / "ep.mp4", cfg, pipeline._read(project / "transcript.json"), lambda m: None)
    moments = pipeline.load_moments(project)["moments"]
    assert (moments[0]["start"], moments[0]["end"]) == (1696.277, 1775.877) and "basis" not in moments[0]
    assert (moments[1]["start"], moments[1]["end"]) == (100, 140)
    pipeline._rebase_moments(project, 322.917)                 # a second pass finds nothing left to move
    assert pipeline.load_moments(project)["moments"][0]["start"] == 1696.277


def test_transcript_basis_after_the_check_uses_the_saved_offset(project):
    cfg = pipeline._read(project / "factory.json")
    pipeline._write(project / "factory.json", {**cfg, "transcript_sync": {"status": "matched"}, "transcript_offset": 30.0})
    pipeline.add_clip(project, 100, 140, basis="transcript")
    m = pipeline.load_moments(project)["moments"][0]
    assert (m["start"], m["end"]) == (130, 170) and "basis" not in m


def test_skipped_check_keeps_transcript_times(project, monkeypatch):
    pipeline.add_clip(project, 100, 140, basis="transcript")
    monkeypatch.setattr(transcript_sync, "check", lambda *a, **k: {"status": "skipped", "method": "no_cached_model"})
    cfg = pipeline._read(project / "factory.json")
    pipeline._sync_transcript(project, project / "ep.mp4", cfg, [], lambda m: None)
    m = pipeline.load_moments(project)["moments"][0]
    assert (m["start"], m["end"]) == (100, 140) and "basis" not in m


def test_unknown_basis_is_refused(project):
    with pytest.raises(FactoryError):
        pipeline.add_clip(project, 100, 140, basis="audio")


def test_failed_check_keeps_transcript_picks_for_manual_offset(project, monkeypatch):
    pipeline.add_clip(project, 100, 140, basis="transcript")
    monkeypatch.setattr(transcript_sync, "check", lambda *a, **k: {"status": "failed", "method": "probes"})
    cfg = pipeline._read(project / "factory.json")
    with pytest.raises(FactoryError, match="does not match"):
        pipeline._sync_transcript(project, project / "ep.mp4", cfg, [], lambda m: None)
    pipeline.add_clip(project, 200, 240, basis="transcript")
    pipeline.add_clip(project, 300, 340)
    monkeypatch.setattr(pipeline, "_shift_transcript", lambda *args: None)
    pipeline.configure_sync(project, offset=30.0)
    moments = pipeline.load_moments(project)["moments"]
    assert [(m["start"], m["end"]) for m in moments] == [(130, 170), (230, 270), (300, 340)]


def test_a_full_run_keeps_the_moved_pick(project, monkeypatch):
    """_moments loads moments.json before the sync check; it must not write the old times back."""
    pipeline.add_clip(project, 1373.36, 1452.96, basis="transcript")
    monkeypatch.setattr(transcript_sync, "check", lambda *a, **k: {"status": "matched", "method": "probes", "probes": [{}, {}], "offset": 322.917})
    monkeypatch.setattr(pipeline, "_shift_transcript", lambda project, media, offset: pipeline._read(project / "transcript.json"))
    monkeypatch.setattr(pipeline, "_transcript", lambda project, media, say, vocab=None: pipeline._read(project / "transcript.json"))
    words = [{"w": f"w{i}", "s": float(i), "e": i + .5} for i in range(1600, 1900)]
    pipeline._write(project / "words.json", words)
    cfg = {**pipeline._read(project / "factory.json"), "moments": 0}
    moments = pipeline._moments(project, None, project / "ep.mp4", cfg, lambda m: None)
    assert 1690 <= moments[0]["start"] <= 1700 and moments[0]["end"] > 1770
    assert pipeline.load_moments(project)["moments"][0]["start"] == moments[0]["start"]


def test_a_later_manual_offset_moves_the_pick_and_rebuilds_its_clip(project, monkeypatch):
    """Without a speech model the check is skipped; the person sees the wrong words and gives the offset."""
    pipeline.add_clip(project, 100, 140, basis="transcript")
    pipeline.add_clip(project, 300, 340)
    monkeypatch.setattr(transcript_sync, "check", lambda *a, **k: {"status": "skipped", "method": "no_cached_model"})
    monkeypatch.setattr(pipeline, "_shift_transcript", lambda *args: None)
    cfg = pipeline._read(project / "factory.json")
    pipeline._sync_transcript(project, project / "ep.mp4", cfg, [], lambda m: None)
    data = pipeline.load_moments(project)
    data["moments"] = [{**m, "snapped": True, "start": m["start"] + 2} for m in data["moments"]]     # a finished run snapped both
    pipeline._write(project / "moments.json", data)
    for clip in ("clip01", "clip02"):
        pipeline._write(project / clip / "plan.json", {})
        pipeline._write(project / "answers" / f"{clip}-plan.json", {})
    for offset in (300.0, 300.0, 322.5):                       # repeating an offset changes nothing; a new one replaces it
        pipeline.configure_sync(project, offset=offset)
        first, second = pipeline.load_moments(project)["moments"]
        assert (first["start"], first["end"]) == (100 + offset, 140 + offset) and "snapped" not in first
        assert (second["start"], second["end"], second["snapped"]) == (302, 340, True)
    assert not (project / "clip01").exists() and not (project / "answers" / "clip01-plan.json").exists()
    assert (project / "clip02" / "plan.json").is_file() and (project / "answers" / "clip02-plan.json").is_file()
    pipeline.trim(project, "clip01", 500, 540)                 # moved by hand on the video, so it stops following
    pipeline.configure_sync(project, offset=10.0)
    assert pipeline.load_moments(project)["moments"][0]["start"] == 500


def test_turning_the_check_off_keeps_an_offset_already_applied(project):
    cfg = pipeline._read(project / "factory.json")
    pipeline._write(project / "factory.json", {**cfg, "transcript_sync": {"status": "matched"}, "transcript_offset": 30.0})
    pipeline.add_clip(project, 100, 140, basis="transcript")
    pipeline.configure_sync(project, no_sync_check=True)
    m = pipeline.load_moments(project)["moments"][0]
    assert (m["start"], m["end"]) == (130, 170)


def test_an_offset_before_the_video_starts_is_clamped_or_refused(project, monkeypatch):
    monkeypatch.setattr(pipeline, "_shift_transcript", lambda *args: None)
    pipeline.add_clip(project, 0, 60, basis="transcript")
    pipeline.add_clip(project, 10, 50, basis="transcript")
    pipeline.configure_sync(project, offset=-50.0)
    first, second = pipeline.load_moments(project)["moments"]
    assert (first["start"], first["end"]) == (0, 10) and "timing_error" not in first
    assert "before the start" in second["timing_error"]
    pipeline.configure_sync(project, offset=-5.0)
    first, second = pipeline.load_moments(project)["moments"]
    assert (first["start"], first["end"], second["start"], second["end"]) == (0, 55, 5, 45) and "timing_error" not in second


def test_an_offset_leaves_words_heard_from_the_video_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(transcript_sync, "duration", lambda media: 1000.0)
    media, captions = tmp_path / "ep.mp4", tmp_path / "ep.json"
    media.write_bytes(b"x")
    pipeline._write(captions, [{"s": 0.0, "e": 60.0, "text": "One long cue."}])
    root = tmp_path / "captions only"
    pipeline.init(root, media, transcript=captions)
    heard = [{"w": "One", "s": 300.0, "e": 301.0}]
    pipeline._write(root / "words.json", heard)                  # what a run transcribes for its picks
    pipeline.configure_sync(root, offset=300.0)
    assert pipeline._read(root / "transcript.json")[0]["s"] == 300 and pipeline._read(root / "words.json") == heard
    pipeline._write(captions, [{"w": "One", "s": 0.0, "e": 1.0}])
    root = tmp_path / "word transcript"
    pipeline.init(root, media, transcript=captions)
    pipeline.configure_sync(root, offset=300.0)
    assert pipeline._read(root / "words.json") == heard          # supplied words follow the supplied transcript


def test_snapping_never_drops_the_end_of_a_reviewed_quote():
    words = [{"w": "done." if i == 45 else f"w{i}", "s": float(i), "e": i + .9} for i in range(100)]
    pick = {"start": 0.0, "end": 60.0}
    assert scout.snap(pick, words)["end"] == 45.95                       # a hand pick on the video backs up to a sentence
    kept = scout.snap({**pick, "transcript": {"start": 0.0, "end": 60.0, "offset": 0.0}}, words)
    assert kept["end"] == 59.95
