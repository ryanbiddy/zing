"""Saving the current edit from the local player should be as safe as the CLI."""
from copy import deepcopy
from pathlib import Path

import pytest

from myzing import storage
from myzing.creative import evidence, handoff, live, shoot
from test_creative_focus import REF, choices, peer, spec  # noqa: F401


def draft():
    card, _ = handoff.selected(REF, 7.2, 10)
    session = live.Session(selection=card)
    packet = session.post("/api/brief", spec(card))
    board = session.post("/api/answer", {"packet": packet, "answer": choices()})["boards"][0]
    return session, board


def test_one_click_shoot_reopens_edits_in_another_session_and_leaves_takes_alone(peer):
    session, board = draft()
    session_two = live.Session()
    selected = dict(film=board["focus"]["film"], focus=board["focus"]["selection"])
    assert not session_two.post("/api/focus", selected)["saved"]
    board["shots"][1]["line"] = "Only five minutes."
    saved = session.post("/api/shoot", board)
    folder = Path(saved["folder"])
    assert folder == storage.workspace_root().resolve() / "shoots" / saved["id"]
    assert len(saved["takes"]) == 1 and saved["takes"][0]["state"] == "missing"
    assert not saved["ready"] and Path(saved["takes_folder"]) == folder / "Takes"
    for name in ("storyboard.html", "rehearse.html", "shot-list.md"):
        assert "Only five minutes." in (folder/name).read_text("utf8")
    assert session_two.post("/api/focus", selected)["saved"] == board
    assert not session_two.post("/api/focus", {**selected, "focus":{"start":38.4}})["saved"]
    assert session.post("/api/shoot", board) == saved
    clip = folder / "Takes" / "01.mp4"
    clip.write_bytes(b"mine")
    revision = deepcopy(board)
    revision["shots"][1]["line"] = "Only four minutes."
    revised = session.post("/api/shoot", revision)
    assert revised["id"] != saved["id"] and clip.read_bytes() == b"mine"
    assert not (Path(revised["takes_folder"]) / "01.mp4").exists()
    assert session_two.post("/api/focus", selected)["saved"] == revision
    assert evidence.read(folder/"plan.json")["shots"][1]["staging"]["line"] == "Only five minutes."
    earlier = session_two.post("/api/focus", selected)["earlier"]
    assert earlier == [{"board":board, "recordings":1, "id":saved["id"]}]
    assert not session_two.post("/api/focus", {**selected, "focus":{"start":38.4}})["earlier"]
    # Reopening/checking a cut again cannot duplicate it in the history.
    session.post("/api/shoot", revision)
    assert session_two.post("/api/focus", selected)["earlier"] == earlier
    session.post("/api/shoot", board)
    assert session_two.post("/api/focus", selected)["earlier"] == [
        {"board":revision, "recordings":0, "id":revised["id"]}]
    assert clip.read_bytes() == b"mine"


def test_agent_retry_and_resume_do_not_move_a_newer_desktop_edit(peer):
    session, board = draft()
    first = shoot.save(board, agent=True)
    revised = deepcopy(board)
    revised["shots"][1]["line"] = "New desktop edit."
    second = session.post("/api/shoot", revised)
    assert first["current"]
    assert shoot.save(board, agent=True) == shoot.status(first["id"]) == dict(first, current=False)
    assert shoot.status(second["id"])["current"]
    assert [x["id"] for x in shoot.recent(board["focus"])] == [second["id"], first["id"]]
    with pytest.raises(ValueError):
        shoot.status("../unsafe")
    evidence.save(Path(first["plan"]), evidence.read(Path(second["folder"]) / "plan.json"))
    with pytest.raises(ValueError):
        shoot.status(first["id"])


def test_browser_and_agent_whole_seconds_share_one_shoot_history(peer):
    session, board = draft()
    first = shoot.save(board, agent=True)
    posted = deepcopy(board)
    posted["focus"]["end"] = posted["focus"]["selection"]["end"] = 10
    assert session.post("/api/shoot", posted)["id"] == first["id"]
    posted["shots"][1]["line"] = "Revised on the desktop."
    revised = session.post("/api/shoot", posted)
    assert shoot.resume(board["focus"]) == posted
    assert shoot.status(revised["id"])["outstanding"] == ["01.mp4"]
    assert not shoot.status(first["id"])["current"]


def test_earlier_cuts_verify_card_and_plan_before_reopening(peer):
    session, board = draft()
    saved = session.post("/api/shoot", board)
    revised = deepcopy(board)
    revised["shots"][0]["line"] = "One minute."
    session.post("/api/shoot", revised)
    previous = Path(saved["folder"]) / "plan.json"
    data = evidence.read(previous)
    selection = dict(film=board["focus"]["film"], focus=board["focus"]["selection"])
    evidence.save(previous, {**data, "product":"Tampered"})
    assert not session.post("/api/focus", selection)["earlier"]
    evidence.save(previous, data)
    # An index copied from another cue cannot open a valid but unrelated plan.
    other = handoff.selected(REF, 38.4)[0]
    evidence.save(shoot._latest(other), evidence.read(shoot._latest(board["focus"])))
    assert not shoot.resume(other)
    assert not live.Session().post("/api/focus", {"film":other["film"], "focus":other["selection"]})["earlier"]
    assert session.post("/api/focus", selection)["earlier"][0]["board"] == board


def test_shoot_accepts_no_browser_destination_and_refuses_bad_evidence(peer, tmp_path):
    session, board = draft()
    board["focus"]["why"] = "Different claim."
    with pytest.raises(ValueError, match="changed"):
        shoot.save(board)
    with pytest.raises(ValueError, match="Select a moment"):
        session.post("/api/shoot", {"path":str(tmp_path / "outside")})
    assert not (tmp_path / "outside").exists()
    assert not (storage.workspace_root() / "shoots").exists()


@pytest.mark.parametrize("path", ["shoots", "shoots/selected"])
def test_refuses_redirected_directories(peer, tmp_path, path):
    _, board = draft()
    redirected = storage.workspace_root() / path
    redirected.parent.mkdir(parents=True, exist_ok=True)
    alternative = tmp_path / "untouched"
    alternative.mkdir()
    try:
        redirected.symlink_to(alternative, target_is_directory=True)
    except OSError:
        # Standard Windows accounts can create a directory junction without
        # developer mode. Its resolved parent must be refused just as a link is.
        try:
            from _winapi import CreateJunction
            CreateJunction(str(alternative), str(redirected))
        except (ImportError, OSError):
            pytest.skip("symlinks are unavailable on this system")
    with pytest.raises(ValueError, match="redirected"):
        shoot.save(board)
    assert not list(alternative.iterdir())
