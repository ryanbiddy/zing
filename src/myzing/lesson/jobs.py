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

STATUS = "lesson-status.json"


def lease(directory):
    return run_lock(directory, folder=".lesson-job", busy_message="A lesson build is already running")


def _write(directory, state, **values):
    _write_atomic(directory / STATUS, json.dumps({"state": state, **values}, indent=2) + "\n")


def status(directory):
    directory = Path(directory).expanduser().resolve()
    if not (directory / "plan.json").is_file():
        raise LessonError("Choose a lesson folder containing plan.json")
    path = directory / STATUS
    state = read_status_at(directory, filename=STATUS)
    if state is None and not path.exists():
        state = {"state": "draft"}
    if not isinstance(state, dict) or state.get("state") not in ("draft", "running", "done", "failed"):
        raise LessonError("Cannot read lesson-status.json. Run zing lesson build again.")
    if state["state"] == "running" and not _pid_alive(state.get("pid", -1)):
        state["state"] = "interrupted"
    return {**state, "directory": str(directory), "running": state["state"] == "running"}


def build(directory, *, background=False, **options):
    from .voice import generate
    from .render import render

    directory = Path(directory).expanduser().resolve()
    if not directory.is_dir():
        raise LessonError("Choose a lesson directory created with zing lesson new")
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
            timings = generate(directory, **audio)
            _write(directory, "running", pid=os.getpid(), step="tight")
            picture = {
                k: v for k, v in options.items() if k in ("look", "sheet", "out", "music", "music_credit")
            }
            result = render(directory, **picture)
            if timings.get("notes"):
                result["notes"] = timings["notes"]
            _write(directory, "done", **result)
            return result
        except Exception as exc:
            from myzing.factory.tools import FactoryError

            message = str(exc) if isinstance(exc, (FactoryError, ValueError, OSError)) else type(exc).__name__
            _write(directory, "failed", error=message, **(exc.report if isinstance(exc, TightError) else {}))
            if not background:
                raise
        finally:
            lock.__exit__(None, None, None)

    try:
        require(directory)
        _write(directory, "running", pid=os.getpid(), step="voice")
        if background:
            threading.Thread(target=worker, name=f"zing-lesson-{directory.name}", daemon=True).start()
            return {"directory": str(directory), "status": "started"}
    except Exception as exc:
        _write(directory, "failed", error=str(exc))
        lock.__exit__(None, None, None)
        raise
    return worker()
