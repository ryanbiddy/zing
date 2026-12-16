"""Revisit a saved moment after the peer, media tools or director notes have changed."""
import hashlib
from pathlib import Path

import pytest

from myzing import handoff as entry, mcp_server as mcp
from myzing.creative import director, evidence, focus, handoff, library, live, plan, storyboard, taste
from test_creative import _answer, _json, indexed  # noqa: F401
from test_creative_focus import CUES, DETAILS, REF, choices, peer, spec  # noqa: F401


def test_trailing_caption_past_rounded_duration_does_not_strand_an_earlier_pin(peer, monkeypatch):
    data = dict(DETAILS, transcript=[*CUES, dict(start=44, end=46.5, text="Last line.")])
    monkeypatch.setattr(handoff, "_details", lambda _: data)
    card, _ = handoff.selected(REF, 9)
    assert card["start"] == 9 and card["quote"] == ""
    assert library.load(card["film"])["speech"][-1]["end"] == 45


def test_selected_trailing_line_is_verified_before_clamping_to_saved_duration(peer, monkeypatch):
    row = dict(start=44, end=46.5, text="Last line.")
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, transcript=[*CUES, row]))
    digest = hashlib.sha256(row["text"].encode()).hexdigest()
    with pytest.raises(entry.HandoffError) as exc:
        handoff.selected(REF, 44, 45, digest)
    assert exc.value.code == "stale_moment"
    with pytest.raises(entry.HandoffError) as exc:
        handoff.selected(REF, 44, 46.5)
    assert exc.value.code == "invalid_moment"
    card, _ = handoff.selected(REF, 44, 46.5, digest)
    assert (card["start"], card["end"], card["quote"]) == (44, 45, "Last line.")
    assert focus.describe(library.load(card["film"]), card["selection"]) == card


def test_selected_speaker_survives_simultaneous_dialogue_to_the_saved_shoot(peer, monkeypatch, tmp_path, capsys):
    lines = [dict(start=7, end=8, text="Other speaker."),
             dict(start=7.2, end=8.5, text="Same clock, different line."), *CUES]
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, transcript=lines))
    digest = hashlib.sha256(CUES[1]["text"].encode()).hexdigest()
    card, _ = handoff.selected(REF, 7.2, 8.5, digest)
    assert card["quote"] == CUES[1]["text"] and "question" in card["title"]
    assert "Other speaker" in handoff.selected(REF, 7.2, 8.5)[0]["quote"]
    session = live.Session(selection=card)
    assert digest in session.landing() and "bell" not in session.landing()
    packet = session.post("/api/brief", spec(card))
    assert packet["focus"] == card
    exported = tmp_path / "zing-brainstorm.json"
    evidence.save(exported, spec(card))
    rendered = _json(capsys, "brainstorm", "--brief", exported, "--packet-only", "--out", tmp_path / "cli")
    assert evidence.read(Path(rendered["file"]))["focus"] == card
    host = mcp.h_creative_brainstorm(brief=str(exported))
    assert host["ok"] and host["focus"] == card
    assert "Other speaker" not in host["instructions"] and "Same clock" not in host["instructions"]
    result = mcp.h_creative_brainstorm(brief=str(exported), answer=choices(), revision=host["revision"],
                                      out=str(tmp_path / "host"))
    assert result["ok"] and all(evidence.read(Path(f))["focus"] == card for f in result["boards"])
    boards = session.post("/api/answer", {"packet": packet, "answer": choices()})["boards"]
    assert len(boards) == 3
    for board in boards:
        data = storyboard.make_plan(board)
        plan.check_plan(data)
        assert data["focus"] == card
    with pytest.raises(ValueError):
        focus.describe(library.load(card["film"]), dict(card["selection"], cue="f" * 64))
    for bad in ({"start": 7.2, "cue": digest}, {"moment": "0"*12, "cue": digest},
                {"start": 7.2, "end": 8.5, "cue": "raw words"}):
        with pytest.raises(ValueError):
            focus.request(bad)


@pytest.mark.parametrize("problem", [OSError("unreadable"), ValueError("duration"), RuntimeError("codec")])
def test_unusable_movie_keeps_timed_text_but_never_invents_a_movie(peer, monkeypatch, problem):
    def unavailable(*a, **kw):
        raise problem
    monkeypatch.setattr(handoff, "_kept_media", lambda _: (Path("save.mp4"), {"media":{"sha256":"a"*64}}))
    monkeypatch.setattr(evidence, "measure", unavailable)
    card, _ = handoff.selected(REF, 7.2, 8.5)
    assert card["mode"] == "transcript" and card["quote"] == CUES[1]["text"] and card["frame"] is None
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, transcript=[]))
    with pytest.raises(entry.HandoffError) as exc:
        handoff.selected(REF, 9)
    assert exc.value.code == "moment_unavailable"


def test_transcript_correction_keeps_its_picture_evidence_and_review(indexed, monkeypatch):
    # Simulate an existing film with a peer-supplied transcript and a checked note.
    path = library.film_dir(indexed["id"]) / "film.json"
    raw = evidence.read(path)
    raw.update(ref=REF, speech_source="uoink", speech=[dict(start=3, end=4, text="Old words")])
    evidence.save(path, raw)
    director.review(indexed["id"], _answer(indexed))
    data = dict(DETAILS, duration_seconds=8, transcript=[dict(start=3, end=4, text="Correct words")])
    monkeypatch.setattr(handoff, "_details", lambda _: data)
    monkeypatch.setattr(handoff, "_kept_media", lambda _: (path.with_name("media.mp4"), {"media":{"sha256":raw["sha256"]}}))
    selected, created = handoff.selected(REF, 3, 4)
    assert not created and selected["quote"] == "Correct words" and selected["mode"] == "video"
    assert selected["film"] == indexed["id"] and selected["frame_time"] == 3
    current = library.load(indexed["id"])
    assert current["director"]["moments"] and current["frames"] == indexed["frames"]
    assert len(library.films()) == 1
    assert handoff.selected(REF, 3, 4)[0] == selected


@pytest.mark.parametrize("reported", [8.03, 7.8])
def test_last_line_keeps_the_review_and_uses_measured_video_clock(indexed, monkeypatch, reported):
    folder = library.film_dir(indexed["id"])
    raw = evidence.read(folder / "film.json")
    raw.update(ref=REF, speech_source="uoink", speech=[dict(start=7.9, end=8, text="Old")])
    evidence.save(folder / "film.json", raw)
    director.review(indexed["id"], _answer(indexed, dict(start=7.5, at=7.9, end=8)))
    last = dict(start=7.9, end=8.03, text="The last line.")
    digest = hashlib.sha256(last["text"].encode()).hexdigest()
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, duration_seconds=reported, transcript=[last]))
    monkeypatch.setattr(handoff, "_kept_media", lambda _: (folder / "media.mp4", {"media":{"sha256":raw["sha256"]}}))
    with pytest.raises(entry.HandoffError) as error:
        handoff.selected(REF, 7.9, 8, digest)
    assert error.value.code == "stale_moment"
    card, created = handoff.selected(REF, 7.9, 8.03, digest)
    assert not created and card["mode"] == "video" and card["film"] == indexed["id"]
    assert card["quote"] == last["text"] and card["end"] == 8
    assert card["checked"] and card["frame_time"] == 7.9
    assert focus.describe(library.load(card["film"]), card["selection"]) == card
    assert handoff.selected(REF, 7.9)[0]["quote"] == last["text"]
    assert len(library.films()) == 1


def test_resume_uses_the_saved_shoot_even_when_the_director_changes_a_tag(indexed):
    director.review(indexed["id"], _answer(indexed))
    card = focus.describe(library.load(indexed["id"]), {"start":3.75})
    session = live.Session(selection=card)
    packet = session.post("/api/brief", spec(card))
    board = session.post("/api/answer", {"packet":packet, "answer":choices()})["boards"][1]
    saved = session.post("/api/shoot", board)
    director.review(indexed["id"], _answer(indexed, dict(tags=["tweet-screenshot", "match-cut"])), replace=True)
    request = {"film":card["film"], "focus":card["selection"]}
    result = live.Session().post("/api/focus", request)
    assert result["focus"] == card and result["saved"] == board
    # Technical playback can resume without letting new tags claim an earlier result.
    with pytest.raises(ValueError, match="selected note changed"):
        taste.record(evidence.read(Path(saved["folder"]) / "plan.json"), "hold-3s", 36, 20)


def test_new_review_neither_breaks_nor_credits_shoot_made_before_it(indexed):
    card = focus.describe(indexed, {"start":3.75})
    session = live.Session(selection=card)
    packet = session.post("/api/brief", spec(card))
    board = session.post("/api/answer", {"packet": packet, "answer": choices()})["boards"][0]
    data = storyboard.make_plan(board)
    assert not data["focus"]["checked"]
    director.review(indexed["id"], _answer(indexed))
    plan.check_plan(data)
    assert taste.record(data, "hold-3s", 36, 20)["tags"] == []
    with pytest.raises(ValueError, match="changed"):
        storyboard.make_plan(board)
    for path in ("/api/brief", "/api/brainstorm"):
        with pytest.raises(ValueError, match="selection changed"):
            session.post(path, spec(card))
    assert not session.model.locked()
    with pytest.raises(ValueError, match="references changed"):
        session.post("/api/answer", {"packet": packet, "answer": choices()})
