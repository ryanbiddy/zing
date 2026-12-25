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


def test_mcp_takes_the_second_repeated_line_directly_and_recovers_the_desktop_edit(peer, monkeypatch, tmp_path):
    lines = [dict(start=38.4, end=40, text="Wrong speaker."), *CUES]
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, transcript=lines))
    digest = hashlib.sha256(CUES[3]["text"].encode()).hexdigest()
    card, _ = handoff.selected(REF, 38.4, 40, digest)
    args = dict(uoink="uoink:studio00001", at=38.4, until=40, topic="A coffee break",
                resources="One person with a cup and a phone", voice="Too polite to interrupt")
    span = mcp.h_creative_brainstorm(**args)
    assert [r["text"] for r in span["matching_lines"]] == ["Wrong speaker.", CUES[3]["text"]]
    chosen = span["matching_lines"][1]
    assert chosen["cue_hash"] == digest
    host = mcp.h_creative_brainstorm(**(args | {k:chosen[k] for k in ("at", "until", "cue_hash")}))
    assert host["revision"] == mcp.h_creative_brainstorm(**args, line=" Who  ordered that bell? ")["revision"]
    assert not host["matching_lines"]
    assert host["ok"] and host["focus"] == card and host["saved_shoots"] == []
    assert host["revision"] == mcp.h_creative_brainstorm(**args, cue_hash=digest)["revision"]
    assert "Wrong speaker" not in host["instructions"]
    assert not mcp.h_creative_brainstorm(**args, line="Changed words.")["ok"]
    assert not mcp.h_creative_brainstorm(**args, line="Wrong speaker.", revision=host["revision"],
                                         answer=choices(), out=str(tmp_path / "wrong"))["ok"]
    assert not (tmp_path / "wrong").exists()
    ideas = mcp.h_creative_brainstorm(**args, cue_hash=digest, revision=host["revision"],
                                     answer=choices(), out=str(tmp_path / "ideas"))
    assert ideas["ok"] and len(ideas["boards"]) == 3
    board = evidence.read(Path(ideas["boards"][1]))
    board["shots"][0]["line"] = "There goes my coffee."
    saved = mcp.h_creative_plan(board=board)
    assert saved["ok"] and saved["next_action"] == "record_or_repair" and saved["outstanding"] == ["01.mp4"]
    assert "There goes my coffee." in Path(saved["rehearsal"]).read_text("utf-8")
    assert live.Session().post("/api/focus", dict(film=card["film"], focus=card["selection"]))["saved"] == board
    assert mcp.h_creative_brainstorm(**args, cue_hash=digest)["saved_shoots"][0]["id"] == saved["id"]
    assert mcp.h_creative_plan(resume=saved["id"]) == saved
    assert not mcp.h_creative_plan(resume=saved["id"], board=board)["ok"]


@pytest.fixture
def no_browser(monkeypatch):
    def opened(*a, **kw):
        pytest.fail("An agent's look at a moment must not start a server or a browser")
    monkeypatch.setattr(live, "opened", opened)
    monkeypatch.setattr(live, "run", opened)
    monkeypatch.setattr("webbrowser.open", opened)


def test_agent_opens_a_uoink_moment_without_a_topic_or_browser(peer, no_browser, monkeypatch, tmp_path):
    lines = [dict(start=38.4, end=40, text="Wrong speaker."), *CUES]
    monkeypatch.setattr(handoff, "_details", lambda _: dict(DETAILS, transcript=lines))
    both = mcp.h_creative_open_moment(uoink="uoink:studio00001", at=38.4, until=40)
    assert both["ok"] and both["created"] and both["title"] == "Two calls" and both["duration"] == 45
    assert "Wrong speaker." in both["focus"]["quote"] and CUES[3]["text"] in both["focus"]["quote"]
    chosen = both["matching_lines"][1]
    pin = {k: chosen[k] for k in ("at", "until", "cue_hash")}
    one = mcp.h_creative_open_moment(uoink=REF, **pin)
    assert one["ok"] and not one["created"] and one["focus"]["film"] == both["focus"]["film"]
    assert one["focus"]["quote"] == CUES[3]["text"] and not one["matching_lines"]
    assert one == mcp.h_creative_open_moment(uoink=REF, at=38.4, until=40, line=CUES[3]["text"])
    # Timed text alone never claims a picture, a video or an edit track.
    assert one["picture"] is one["video"] is one["edit_track"] is None and one["saved_shoots"] == []
    args = dict(uoink=REF, topic="A coffee break", resources="One person with a cup and a phone", **pin)
    host = mcp.h_creative_brainstorm(**args)
    assert host["focus"] == one["focus"]
    ideas = mcp.h_creative_brainstorm(**args, revision=host["revision"], answer=choices(), out=str(tmp_path / "ideas"))
    saved = mcp.h_creative_plan(board=evidence.read(Path(ideas["boards"][0])))
    assert [s["id"] for s in mcp.h_creative_open_moment(uoink=REF, **pin)["saved_shoots"]] == [saved["id"]]


def test_agent_opens_a_library_moment_with_its_picture(indexed, no_browser):
    director.review(indexed["id"], _answer(indexed))
    note = mcp.h_creative_find("X posts", status="director")["moments"][0]
    opened = mcp.h_creative_open_moment(film=indexed["id"], moment=note["id"])
    assert opened["ok"] and opened["focus"]["pick"] == note["id"] and opened["focus"]["checked"]
    assert opened["focus"] == focus.describe(library.load(indexed["id"]), {"moment": note["id"]})
    # The fixture has no saved stills. A missing file is reported as absent, never as a path.
    assert opened["picture"] is None
    root = library.film_dir(indexed["id"])
    still = root / "frames" / f"{opened['focus']['frame']}.jpg"
    still.parent.mkdir(exist_ok=True)
    still.write_bytes(b"still")
    opened = mcp.h_creative_open_moment(film=indexed["id"], moment=note["id"])
    assert Path(opened["picture"]) == still and Path(opened["video"]) == root / "media.mp4"
    start, stop = opened["edit_track"]["window"]
    assert start <= note["start"] < stop
    # A plain time in the same film works without a note.
    pin = mcp.h_creative_open_moment(film=indexed["id"], at=5)
    assert pin["focus"]["quote"] == "hello" and not pin["focus"]["checked"]


def test_agent_open_refuses_ambiguous_or_stale_selections(peer, no_browser):
    ref = dict(uoink=REF, at=7.2, until=8.5)
    for bad in ({}, dict(uoink=REF), dict(film="a"*16), dict(ref, film="a"*16), dict(ref, moment="b"*12),
                dict(film="a"*16, at=7.2, until=8.5, line="words"), dict(film="a"*16, moment="b"*12),
                dict(ref, cue_hash="bad"), dict(ref, cue_hash="0"*64), dict(ref, line="Changed words."),
                dict(ref, line=CUES[1]["text"], cue_hash="0"*64), dict(uoink=REF, at=45),
                dict(uoink="https://example.com", at=7.2)):
        reply = mcp.h_creative_open_moment(**bad)
        assert not reply["ok"] and reply["error"], bad
    assert not library.films()


@pytest.mark.parametrize("timeout", [None, 10])
def test_model_and_media_child_do_not_inherit_helper_token(monkeypatch, timeout):
    import os
    import sys
    from myzing.study import proc
    monkeypatch.setenv("UOINK_TOKEN", "fake-credential")
    code = "import os; print('UOINK_TOKEN' in os.environ)"
    result = proc.run([sys.executable, "-I", "-c", code], timeout=timeout)
    assert result.returncode == 0 and result.stdout.strip() == "False"
    assert os.environ["UOINK_TOKEN"] == "fake-credential"


def test_mcp_pin_and_invalid_selectors(peer):
    args = dict(uoink=REF, topic="A coffee break", at=9)
    host = mcp.h_creative_brainstorm(**args)
    assert host["ok"] and host["focus"] == handoff.selected(REF, 9)[0]
    assert not host["focus"]["quote"] and not host["focus"]["checked"]
    for bad in (dict(line="words"), dict(cue_hash="bad"), dict(films=["a"*16]),
                dict(brief="wrong"), dict(moment="b"*12), dict(uoink="https://example.com")):
        assert not mcp.h_creative_brainstorm(**(args | bad))["ok"]
    assert not mcp.h_creative_brainstorm(line="words", at=9, until=10)["ok"]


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
