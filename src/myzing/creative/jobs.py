"""Short-lived Creative jobs for stdio hosts. A lease identifies a live worker."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
import threading

from myzing import storage, uoink_bridge
from myzing.match.process import run_lock

from . import evidence, library

_GUARD = threading.Lock()
_PLAYERS: dict[Path, threading.Event] = {}


def message(error):
    # Downloader and browser failures can include signed URLs or the session
    # capability. Keep them out of status files as well as the wire response.
    text = re.sub(r"(?i)https?://\S+", "[link]", uoink_bridge.redact(str(error)))
    return (text.strip() or "Creative job failed.")[:500]


def _directory(job):
    if not isinstance(job, str) or not re.fullmatch("[0-9a-f]{16}", job):
        raise ValueError("Use the job ID returned by a Creative tool.")
    root = library.folder() / ".jobs"
    path = root / job
    if root.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(library.folder().resolve()):
        raise ValueError("Invalid Creative job location.")
    return path


def start(action, work, *, player=False):
    """One media job and one optional player per workspace. Never save arguments."""
    job = secrets.token_hex(8)
    workspace = storage.resolve_workspace()
    directory = _directory(job)
    lease = ExitStack()
    stop = threading.Event()
    status = directory / "status.json"
    state = dict(job=job, action=action, started=datetime.now(timezone.utc).isoformat())

    def publish(phase, **fields):
        evidence.save(status, dict(state, state=phase, **fields))

    def cleanup():
        if player:
            with _GUARD:
                _PLAYERS.pop(directory, None)
        lease.close()

    def worker():
        try:
            with storage.use_workspace(workspace):
                def ready():
                    publish("open", hint="Close the player when finished or call creative_player with stop_job.")
                result = work(stop, ready) if player else work()
                publish("done", result=result)
        except BaseException as exc:
            publish("failed", error=message(exc))
        finally:
            cleanup()

    try:
        lane = "player" if player else "media"
        lease.enter_context(run_lock(directory.parent, folder=lane,
                                     busy_message=f"A Creative {lane} job is already running. Wait for it to finish."))
        directory.mkdir()
        lease.enter_context(run_lock(directory.parent, folder=job))
        publish("running")
        if player:
            with _GUARD:
                _PLAYERS[directory] = stop
        threading.Thread(target=worker, name=f"Zing Creative {action}", daemon=True).start()
    except BaseException:
        try:
            if status.is_file():
                publish("failed", error="Could not start the worker.")
        finally:
            cleanup()
        raise
    return dict(job=job, action=action, state="started", hint="Poll creative_status with this job ID.")


def status(job):
    path = _directory(job)

    def read():
        record = storage.read_status_at(path)
        if not record or record.get("job") != job:
            raise ValueError("No readable Creative job with this ID in this workspace.")
        return record
    record = read()
    if record["state"] in ("running", "open"):
        # Each directory is unique. The worker holds this lease from before
        # publication through its final save, including across processes.
        if (path / "run.lock").is_file():
            try:
                with run_lock(path.parent, folder=job):
                    pass
            except ValueError:
                return record
        record = read()
        if record["state"] in ("running", "open"):
            return dict(record, state="interrupted", error="The Creative worker stopped. Run the command again.")
    return record


def stop_player(job):
    directory = _directory(job)
    with _GUARD:
        event = _PLAYERS.get(directory)
        if event is None:
            raise ValueError("No live player with this ID on this server.")
        event.set()
    return dict(job=job, state="closing", hint="Poll creative_status while the current import finishes.")
