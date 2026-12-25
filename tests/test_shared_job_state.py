"""Two Zing processes share status.json and engagement.json without losing
or overwriting each other's work."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import engagement, mcp_server, model_fetch, storage

SOURCE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def in_processes(script: str, *names: str) -> None:
    """Run ``script`` in one Python process per name, started together."""
    env = {**os.environ, "PYTHONPATH": str(Path(storage.__file__).parents[1])}
    running = [subprocess.Popen([sys.executable, "-c", script, name], env=env, stderr=subprocess.PIPE, text=True)
               for name in names]
    for process in running:
        _, err = process.communicate(timeout=120)
        assert process.returncode == 0, err


def wait_for(check, seconds=20.0):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def put(slug, **fields):
    return storage.change_status_at(storage.breakdown_dir(slug), lambda current: fields)


@pytest.fixture
def studies(monkeypatch, zing_workspace):
    """Studies that finish, one by one, when the test says so."""
    calls = []

    def study(source, progress=None):
        call = SimpleNamespace(progress=progress, finish=threading.Event(), error=None, thread=threading.current_thread())
        calls.append(call)
        call.finish.wait(20)
        raise RuntimeError("the old study's error")

    monkeypatch.setattr(mcp_server, "_study_api", lambda: SimpleNamespace(study=study))
    monkeypatch.setattr(mcp_server.shutil, "which", lambda name: name)
    yield calls
    for call in calls:
        call.finish.set()
        call.thread.join(10)


def test_processes_writing_one_status_keep_each_others_fields(zing_workspace):
    folder = storage.breakdown_dir("shared")
    in_processes(f"""
import sys
from pathlib import Path
from myzing import storage
for i in range(40):
    storage.write_status_at(Path({str(folder)!r}), **{{f"{{sys.argv[1]}}{{i}}": i}})
""", "a", "b", "c")
    status = storage.read_status_at(folder)
    assert {f"{name}{i}" for name in "abc" for i in range(40)} <= set(status)


def test_a_replaced_study_cannot_report_over_the_new_one(studies):
    slug = mcp_server.h_study_video(SOURCE)["slug"]
    wait_for(lambda: len(studies) == 1)
    # Another server gave up on it and started the study again.
    with mcp_server._JOBS_LOCK:
        mcp_server._JOBS.pop(slug)
    storage.write_status(slug, heartbeat_at="2020-01-01T00:00:00+00:00")
    assert mcp_server.h_study_video(SOURCE)["status"] == "started"
    wait_for(lambda: len(studies) == 2)
    current = storage.read_status(slug)

    if studies[0].progress:
        studies[0].progress("the old phase")
    studies[0].finish.set()
    studies[0].thread.join(10)
    assert storage.read_status(slug) == current
    assert mcp_server.h_get_breakdown(slug)["state"] == "running"


def test_a_study_running_in_another_server_is_not_started_twice(studies, monkeypatch):
    monkeypatch.setattr(mcp_server, "_pid_alive", lambda pid: True)
    slug = storage.slug_for(SOURCE)
    storage.write_status(slug, state="running", phase="shots", pid=os.getpid() + 1, heartbeat_at=mcp_server._now())
    before = storage.read_status(slug)
    answer = mcp_server.h_study_video(SOURCE)
    assert (answer["status"], answer["phase"]) == ("already_studying", "shots")
    assert storage.read_status(slug) == before and not studies


@pytest.mark.parametrize("news", [
    {"state": "running", "job_id": "b", "pid": 4242},
    {"heartbeat_at": "2030-01-01T00:00:00+00:00"},
    {"state": "done"},
], ids=["a new job", "a late heartbeat", "it finished"])
def test_a_job_judged_dead_is_judged_again_when_its_status_changed(zing_workspace, monkeypatch, news):
    put("v", state="running", job_id="a", pid=os.getpid() + 1, heartbeat_at="2020-01-01T00:00:00+00:00")

    def alive(pid):  # the news lands while we look at the process
        put("v", **news)
        return False

    monkeypatch.setattr(mcp_server, "_pid_alive", alive)
    answer = mcp_server._reconcile_running("v", storage.read_status("v"))
    assert answer == storage.read_status("v")
    assert answer["state"] == news.get("state", "running") and "error" not in answer


def test_a_new_job_seen_at_the_second_look_is_left_alone(zing_workspace):
    seen = {"state": "running", "job_id": "a", "pid": os.getpid()}
    put("v", state="running", job_id="b", pid=os.getpid())  # dispatched just now, here
    assert mcp_server._reconcile_running("v", seen)["state"] == "running"
    assert storage.read_status("v")["state"] == "running"


def test_a_replaced_render_or_match_cannot_report_over_the_new_one(zing_workspace, tmp_path, monkeypatch):
    from myzing.match import jobs
    from myzing.render import pipeline

    def replaced(folder):
        def work(*args, **kwargs):
            storage.start_status_at(folder, state="running", phase="the new job")
            raise RuntimeError("the old job's error")
        return work

    folder = storage.render_dir("r")
    job_id, _ = storage.start_status_at(folder, state="running")
    monkeypatch.setattr(pipeline, "render_edl", replaced(folder))
    mcp_server._run_render(SimpleNamespace(schema_version=1), tmp_path, tmp_path / "o.mp4", "r",
                           storage.workspace_root(), {}, job_id=job_id)
    assert storage.read_status_at(folder)["state"] == "running"

    folder = tmp_path / "match-job"
    job_id, _ = storage.start_status_at(folder, state="running")
    monkeypatch.setattr(jobs, "execute", replaced(folder))
    lease = SimpleNamespace(__exit__=lambda *a: None)
    mcp_server._run_match({}, tmp_path, storage.workspace_root(), threading.Event(), lease, job_id)
    assert storage.read_status_at(folder)["state"] == "running"


def test_clients_never_see_who_runs_a_job(zing_workspace, tmp_path):
    storage.start_status_at(storage.render_dir("r"), state="done", pid=1)
    storage.start_status_at(tmp_path / "match-job", state="done", pid=1)
    for answer in (mcp_server.h_get_render("r"), mcp_server.h_match_status(str(tmp_path))):
        assert answer["ok"] and not {"pid", "job_id"} & set(answer)


def test_a_status_that_cannot_be_written_for_a_moment_does_not_stop_the_study(studies, monkeypatch):
    monkeypatch.setattr(mcp_server, "HEARTBEAT_INTERVAL", 0.02)
    slug = mcp_server.h_study_video(SOURCE)["slug"]
    wait_for(lambda: len(studies) == 1)
    real, refused = storage.write_status_at, []

    def refuse(*args, **fields):
        refused.append(fields)
        raise storage.StudyBusy("held")

    monkeypatch.setattr(storage, "write_status_at", refuse)
    wait_for(lambda: len(refused) >= 2)
    monkeypatch.setattr(storage, "write_status_at", real)
    seen = storage.read_status(slug)["heartbeat_at"]
    wait_for(lambda: storage.read_status(slug)["heartbeat_at"] != seen)


def test_storage_without_file_locks_still_keeps_job_status_but_never_a_study(zing_workspace, monkeypatch):
    monkeypatch.setattr(model_fetch, "_try_lock", lambda stream: None)
    monkeypatch.setattr(storage, "LOCK_WAIT_S", 0.05)
    storage.write_status("v", state="running")
    assert storage.read_status("v")["state"] == "running"
    with pytest.raises(storage.StudyBusy), storage.record_lock("v"):
        pass


def test_a_damaged_status_is_replaced_but_an_unreadable_one_is_not(zing_workspace, monkeypatch):
    put("v", state="running", job_id="a")
    path = storage.breakdown_dir("v") / "status.json"
    monkeypatch.setattr(storage, "READ_WAIT_S", 0.0)
    real = Path.read_bytes

    def locked(self):
        if self == path:
            raise PermissionError("in use")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    with pytest.raises(PermissionError):
        storage.write_status("v", phase="shots")
    monkeypatch.setattr(Path, "read_bytes", real)
    assert storage.read_status("v")["job_id"] == "a"
    path.write_text("{", encoding="utf-8")
    storage.write_status("v", state="done")
    assert storage.read_status("v") == {"state": "done"}


# -- engagement.json ------------------------------------------------------------------

def test_processes_recording_events_keep_each_others(zing_workspace):
    in_processes("""
import sys, time
from myzing import engagement
def post(event):
    time.sleep(0.005)
    return {"submitted": 1, "accepted": 1, "duplicates": 0, "rejected": []}
engagement._post = post
for i in range(15):
    assert engagement.record_opened(f"uoink://item/{sys.argv[1]}{i}", "0" * 64)["state"] == "accepted"
""", "a", "b", "c")
    assert engagement.status() == {"pending": 0, "receipts": 45, "rejections": 0}


ACCEPTED = {"submitted": 1, "accepted": 1, "duplicates": 0, "rejected": []}
OFFLINE = engagement._DeliveryError("unavailable", "offline", retryable=True)


@pytest.mark.parametrize("answer", [ACCEPTED, OFFLINE], ids=["accepted", "offline"])
def test_an_event_recorded_while_waiting_for_uoink_is_kept(zing_workspace, monkeypatch, answer):
    def post(event):
        state = engagement._read_state()  # another process, meanwhile
        state["receipts"]["other"] = {"accepted": 1, "duplicates": 0, "recorded_at": "now"}
        engagement._write_state(state)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(engagement, "_post", post)
    receipt = engagement.record_opened("uoink://item/mine", "0" * 64)
    assert receipt["state"] == ("accepted" if answer is ACCEPTED else "spooled")
    state = engagement._read_state()
    assert "other" in state["receipts"]
    assert receipt["event_id"] in state["receipts" if answer is ACCEPTED else "pending"]


def test_a_receipt_from_another_process_outlives_our_failed_delivery(zing_workspace, monkeypatch):
    def post(event):
        state = engagement._read_state()
        del state["pending"][event["event_id"]]
        state["receipts"][event["event_id"]] = {"accepted": 1, "duplicates": 0, "recorded_at": "now"}
        engagement._write_state(state)
        raise OFFLINE

    monkeypatch.setattr(engagement, "_post", post)
    assert engagement.record_opened("uoink://item/mine", "0" * 64)["state"] == "accepted"
    assert engagement.status() == {"pending": 0, "receipts": 1, "rejections": 0}


def test_the_spool_is_free_while_uoink_answers(zing_workspace, monkeypatch):
    def post(event):
        with storage.file_lock(storage.workspace_root() / ".engagement.lock", "held", wait_s=0.0):
            return ACCEPTED

    monkeypatch.setattr(engagement, "_post", post)
    assert engagement.record_opened("uoink://item/mine", "0" * 64)["state"] == "accepted"


def test_a_spool_held_too_long_is_named(zing_workspace, monkeypatch):
    monkeypatch.setattr(model_fetch, "_try_lock", lambda stream: False)
    clock = iter(range(0, 1000, 20))
    monkeypatch.setattr(storage.time, "monotonic", lambda: next(clock))
    with pytest.raises(engagement.EngagementStorageError, match="another process"):
        engagement.record_opened("uoink://item/mine", "0" * 64)
