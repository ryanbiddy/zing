"""A creator's choice must survive the trip from a timed reference to their own shoot."""
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import handoff as entry, mcp_server as mcp, uoink_bridge
from myzing.creative import brainstorm, director, evidence, focus, handoff, library, live, plan, prepare, storyboard
from test_creative import _answer, _json, _save, indexed  # noqa: F401
from test_creative_directing import answers

REF = "uoink://item/studio00001"
CUES = [
    dict(start=0, end=1, text="Start the clock."),
    dict(start=7.2, end=8.5, text="Who ordered that bell?"),
    dict(start=10, end=11.5, text="Carry on."),
    dict(start=38.4, end=40, text="Who ordered that bell?"),
    dict(start=41, end=43, text="A different surprise."),
]
DETAILS = dict(video_id="studio00001", title="Two calls", channel="Studio", duration_seconds=45,
               url="https://www.youtube.com/watch?v=studio00001&sig=private", transcript=CUES)


@pytest.fixture
def peer(zing_workspace, monkeypatch):
    monkeypatch.setattr(handoff, "_details", lambda ref: DETAILS)
    monkeypatch.setattr(handoff, "_kept_media", lambda ref: (None, {}))
    monkeypatch.setattr(evidence, "measure", lambda *a, **k: pytest.fail("No media acquisition for timed text"))


def choices():
    body = answers()
    for i, (key, pitch) in enumerate(body.items(), 1):
        pitch.update(treatment=f"Let one tap interrupt attempt {i}, then hold the mug still through the pause.",
                     turn=3)
        for beat in pitch["beats"]:
            beat["action"] = beat["action"].replace("the laptop", "the cup")
        pitch["beats"][2].update(action=f"Tap number {i} interrupts the actor. Hold the mug still through the pause.")
    return body


def spec(card):
    return dict(kind="zing-brainstorm", version=1, format="sketch", topic="A coffee break",
                voice="Too polite to interrupt", resources="One person with a cup and a phone",
                films=[card["film"]], focus=card["selection"])


def test_auth_read_uses_the_local_helper_and_rejects_a_different_item(monkeypatch):
    monkeypatch.setenv("UOINK_TOKEN", "test-local-secret")
    monkeypatch.setattr(uoink_bridge, "helper_url", lambda: "http://127.0.0.1:50123")
    raw = dict(ok=True, video_id="studio00001", details=DETAILS)

    def open_local(req, *, timeout):
        assert req.full_url == "http://127.0.0.1:50123/yoinks/studio00001/details"
        assert req.unredirected_hdrs == {"X-uoink-token": "test-local-secret"}
        assert timeout == 15
        return io.BytesIO(json.dumps(raw).encode())

    monkeypatch.setattr(handoff.urls, "open_no_redirect", open_local)
    assert handoff._details(REF) == DETAILS
    raw["video_id"] = "wrong-id"
    with pytest.raises(entry.HandoffError) as exc:
        handoff._details(REF)
    assert exc.value.code == "moment_unavailable"
    monkeypatch.delenv("UOINK_TOKEN")
    with pytest.raises(entry.HandoffError) as exc:
        handoff._details(REF)
    assert exc.value.code == "uoink_unavailable"


def test_timed_save_joins_same_folder_and_keeps_exact_pin_in_gap(peer, tmp_path):
    line = hashlib.sha256(CUES[1]["text"].encode()).hexdigest()
    card, created = handoff.selected(REF, 7.2, 8.5, line)
    assert created and card["quote"] == CUES[1]["text"] and not card["checked"]
    assert card["ref"] == REF and card["mode"] == "transcript" and card["frame"] is None
    assert card["start"] == 7.2 and card["end"] == 8.5 and "question" in card["title"]
    assert "private" not in json.dumps(library.load(card["film"]))
    pin, created = handoff.selected(REF, 9)
    assert not created and pin["film"] == card["film"]
    assert pin["quote"] == "" and pin["start"] == 9 and pin["end"] is None
    assert "1.50s" in pin["why"] and pin["before"] == CUES[1]["text"] and pin["after"] == "Carry on."
    assert handoff.selected(REF, 8.5)[0]["quote"] == ""
    assert handoff.selected(REF, 10)[0]["quote"] == "Carry on."
    saved, created = library.capture(str(_save(tmp_path, **DETAILS)))
    assert not created and saved["id"] == card["film"]


@pytest.mark.parametrize("at,until,code", [(None, 10, "invalid_moment"), (-1, None, "invalid_moment"),
                                          (45, None, "invalid_moment"), (0, 46, "invalid_moment"),
                                          (7.2, 8.5, "stale_moment")])
def test_bad_or_changed_selection_never_writes(peer, at, until, code):
    with pytest.raises(entry.HandoffError) as exc:
        handoff.selected(REF, at, until, "0" * 64 if code == "stale_moment" else None)
    assert exc.value.code == code and not library.films()


@pytest.mark.parametrize("bad", [{}, {"end": 2}, {"start": 1, "end": 1}, {"start": 0, "end": 121},
                                {"moment": "0"*12, "start": 5}, {"start": True}, {"start": float("nan")},
                                {"start": 0, "quote": "spoof"}, {"start": 0, "end": None}])
def test_invalid_focus_cannot_be_silently_ignored(bad):
    with pytest.raises(ValueError):
        focus.request(bad)


def test_library_card_credits_only_checked_notes_and_never_rewinds_a_pin(indexed):
    fid = indexed["id"]
    director.review(fid, _answer(indexed))
    film = library.load(fid)
    note = film["director"]["moments"][0]
    checked = focus.describe(film, {"moment": note["id"]})
    assert checked["checked"] and checked["observation"] == note["what"] and checked["why"] == note["why"]
    assert checked["frame_time"] == 4
    pin = focus.describe(film, {"start": 3.75})
    assert pin["pick"] == note["id"] and pin["start"] == 3.75 and pin["frame"] is None
    assert not focus.describe(film, {"start": 4.9})["checked"]
    assert not focus.describe(film, {"start": 4, "end": 5})["checked"]
    with pytest.raises(ValueError, match="isn't in"):
        focus.describe(film, {"moment": "0"*12})
    page = live.viewer.build()
    assert "Plan my version" in page.read_text("utf-8")
    assert note["id"] in page.with_name("storyboard.html").read_text("utf-8")


def test_same_bell_different_times_cli_mcp_host_and_local(peer, monkeypatch, tmp_path, capsys):
    first, _ = handoff.selected(REF, 7.2, 10)
    second, _ = handoff.selected(REF, 38.4, 40)
    req = spec(first)
    args = {k: req[k] for k in ("films", "topic", "voice", "resources", "format")}
    api = mcp.h_creative_brainstorm(**args, at=7.2, until=10)
    other = mcp.h_creative_brainstorm(**args, at=38.4, until=40)
    assert api["ok"] and api["focus"] == first and api["revision"] != other["revision"]
    assert first["quote"] == second["quote"] and other["focus"] == second
    assert "different surprise" not in api["instructions"] and "38.4" not in api["instructions"]
    assert "Too polite" in api["instructions"] and "cup" in api["instructions"] and "checked\":false" in api["instructions"]
    assert not mcp.h_creative_brainstorm(**args, until=10)["ok"]
    stale = mcp.h_creative_brainstorm(**args, at=7.2, until=10, answer=choices(),
                                     revision=other["revision"], out=str(tmp_path / "stale"))
    assert not stale["ok"] and not (tmp_path / "stale").exists()
    created = mcp.h_creative_brainstorm(**args, at=7.2, until=10, answer=choices(), revision=api["revision"],
                                       out=str(tmp_path / "host"))
    assert created["ok"] and len(created["boards"]) == 3
    host = [evidence.read(Path(p)) for p in created["boards"]]
    packet = _json(capsys, "brainstorm", first["film"], "--topic", req["topic"], "--at", 7.2,
                   "--until", 10, "--voice", req["voice"], "--resources", req["resources"], "--packet-only",
                   "--out", tmp_path / "cli")
    assert evidence.read(Path(packet["file"]))["instructions"] == api["instructions"]
    model = tmp_path / "stub.gguf"
    model.write_bytes(b"local")
    monkeypatch.setattr(brainstorm.shutil, "which", lambda _: "llama-completion")
    queue = iter(choices().values())

    def run(command, **kw):
        text = Path(command[command.index("-f")+1]).read_text("utf-8")
        assert "7.2" in text and "38.4" not in text and "Too polite" in text and "--offline" in command
        return SimpleNamespace(returncode=0, stdout=json.dumps(next(queue)))

    monkeypatch.setattr(brainstorm.proc, "run", run)
    assert brainstorm.generate(req, model=model) == host
    assert len({b["shots"][0]["camera"] for b in host}) == 3
    for board in host:
        assert board["focus"] == first and "Turn" in board["shots"][2]["title"]
        assert "pause" in board["shots"][2]["action"]
        board["shots"][0]["line"] = "My own opening."
        data = storyboard.make_plan(board)
        assert data["focus"] == first and data["shots"][2]["reference"]["start"] == 7.2
        assert data["shots"][2]["reference"]["end"] == 10 and data["shots"][2]["tags"] == []
        file = plan.write(data, tmp_path / data["id"])
        text = file.with_name("shot-list.md").read_text("utf-8")
        assert "My own opening." in text and "7.200" in text and "10.000" in text and "Possible reading" in text
        assert "My own opening." in file.with_name("rehearse.html").read_text("utf-8")
        assert prepare.inspect(data, file.parent / "Takes")["pickups"] == [1]
        board["focus"]["checked"] = True
        with pytest.raises(ValueError, match="moment changed"):
            storyboard.make_plan(board)


def test_live_reader_keeps_pin_first_and_does_not_scan_feeds(peer, monkeypatch):
    card, _ = handoff.selected(REF, 9)
    session = live.Session(selection=card)
    assert session.landing() == "/storyboard.html#pitch=" + card["film"] + "&start=9.0"
    monkeypatch.setattr(live.feeds, "selected", lambda: pytest.fail("no subscriptions in a handoff"))
    assert not session.post("/api/sync", {})["followed"]
    assert session.post("/api/focus", {"film":card["film"],"focus":card["selection"]})["focus"] == card
    packet = session.post("/api/brief", spec(card))
    body = {"packet":packet,"answer":choices()}
    boards = session.post("/api/answer", body)["boards"]
    assert len(boards) == 3 and all(b["focus"] == card for b in boards)
    assert storyboard.make_plan(boards[0])["shots"][0]["reference"]["end"] == 9
    packet["focus"]["start"] = 0
    with pytest.raises(ValueError, match="original"):
        session.post("/api/answer", body)


def test_rejects_other_film_at_turn_and_repeated_ending(peer, indexed):
    card, _ = handoff.selected(REF, 9)
    request = spec(card)
    request["films"].append(indexed["id"])
    session = live.Session()
    packet = session.post("/api/brief", request)
    assert packet["anchors"] == [card["film"], indexed["id"]]
    body = choices()
    failed = deepcopy(body)
    failed["reversal"]["beats"][2]["source"] = 2
    with pytest.raises(ValueError, match="source 1"):
        session.post("/api/answer", {"packet":packet,"answer":failed})
    body["wildcard"]["final_picture"] = body["observation"]["final_picture"]
    with pytest.raises(ValueError, match="final image"):
        session.post("/api/answer", {"packet":packet,"answer":body})
