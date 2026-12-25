"""One build per lesson folder, with status shared by CLI and MCP processes."""

import json
import os
import threading
from pathlib import Path

from myzing.match.process import run_lock
from myzing.project.locking import _pid_alive
from myzing.storage import _write_atomic, read_status_at
from . import LessonError, TightError
from .contract import require
from .render import _music_record

STATUS = "lesson-status.json"
_JOBS: dict[str, threading.Thread] = {}  # builds running in this process, by lesson folder
_LOCK = threading.RLock()


def lease(directory):
    return run_lock(directory, folder=".lesson-job", busy_message="A lesson build is already running")


def _write(directory, state, **values):
    _write_atomic(directory / STATUS, json.dumps({"state": state, **values}, indent=2) + "\n")


def _lock_held(directory):
    """True while any process holds the folder's run lock; probing never creates the lock file."""
    if not (directory / ".lesson-job" / "run.lock").is_file():
        return False
    try:
        with lease(directory):
            return False
    except ValueError:
        return True


def _read_state(directory):
    path = directory / STATUS
    state = read_status_at(directory, filename=STATUS)
    if state is None and not path.exists():
        state = {"state": "draft"}
    if not isinstance(state, dict) or state.get("state") not in ("draft", "running", "done", "failed"):
        raise LessonError("Cannot read lesson-status.json. Run zing lesson build again.")
    return state


def status(directory):
    directory = Path(directory).expanduser().resolve()
    if not (directory / "plan.json").is_file():
        raise LessonError("Choose a lesson folder containing plan.json")
    # A worker saves its result before unregistering or releasing its lease.
    # If it vanished after our read, check the file once more for that result.
    for _ in range(2):
        state = _read_state(directory)
        if state["state"] != "running":
            break
        with _LOCK:
            here = str(directory) in _JOBS
        pid = state.get("pid")
        foreign = type(pid) is int and 0 < pid <= 0x7FFFFFFF and pid != os.getpid()
        if here or (foreign and _pid_alive(pid) and _lock_held(directory)):
            break
    else:
        state["state"] = "interrupted"
        state["hint"] = "The build stopped before finishing. Run zing lesson build again."
    return {**state, "directory": str(directory), "running": state["state"] == "running"}


def build(directory, *, background=False, **options):
    from .voice import generate
    from .render import render

    directory = Path(directory).expanduser().resolve()
    if not directory.is_dir():
        raise LessonError("Choose a lesson directory created with zing lesson new")
    if options.get("take") and options.get("out") and (
            Path(options["take"]).resolve() == Path(options["out"]).resolve()):
        raise LessonError("Choose an output different from the take")
    lock = lease(directory)
    try:
        lock.__enter__()
    except ValueError as exc:
        if background:
            return {"directory": str(directory), "status": "already_running"}
        raise LessonError(str(exc)) from exc

    def worker():
        try:
            audio = {
                k: v
                for k, v in options.items()
                if k in ("provider", "voice", "speed", "take", "lines_dir", "human", "music")
            }
            if options.get("music"):       # refuse a track before voicing the whole lesson
                _music_record(options["music"], options.get("music_credit"), options.get("music_permission"),
                              options.get("music_rights"))
            timings = generate(directory, **audio)
            _write(directory, "running", pid=os.getpid(), step="tight")
            picture = {
                k: v for k, v in options.items() if k in ("look", "sheet", "out", "music", "music_credit", "music_permission",
                                                       "music_rights")
            }
            result = render(directory, **picture)
            if timings.get("notes"):
                result["notes"] = timings["notes"]
            _write(directory, "done", **result)
            return result
        except Exception as exc:
            from myzing.factory.tools import FactoryError

            message = str(exc) if isinstance(exc, (FactoryError, ValueError, OSError)) else type(exc).__name__
            try:
                _write(directory, "failed", error=message, **(exc.report if isinstance(exc, TightError) else {}))
            except OSError:
                pass  # The saved running marker reads as interrupted once this worker is gone.
            if not background:
                raise
        finally:
            with _LOCK:
                if _JOBS.get(str(directory)) is threading.current_thread():
                    _JOBS.pop(str(directory))
            lock.__exit__(None, None, None)

    thread = (
        threading.Thread(target=worker, name=f"zing-lesson-{directory.name}", daemon=True)
        if background
        else threading.current_thread()
    )
    try:
        require(directory)
        with _LOCK:
            _JOBS[str(directory)] = thread
        _write(directory, "running", pid=os.getpid(), step="voice")
        if background:
            thread.start()
            return {"directory": str(directory), "status": "started"}
    except Exception as exc:
        with _LOCK:
            if _JOBS.get(str(directory)) is thread:
                _JOBS.pop(str(directory))
        try:
            _write(directory, "failed", error=str(exc))
        except OSError:
            pass  # Report the check failure itself; the status reads as interrupted.
        lock.__exit__(None, None, None)
        raise
    return worker()
