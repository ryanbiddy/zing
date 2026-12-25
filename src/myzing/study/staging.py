"""Keep the earlier study until a second one of the same source has finished.

A second study used to write its video, frames and caption geometry straight
over the first one's, so one that failed half way cost the user the saved
video. It now works in a folder of its own inside the breakdown folder and
moves its files into place at the end, just before breakdown.json is replaced.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Iterator

from myzing import storage

JOURNAL = "journal.json"
_HOST = sha256(socket.gethostname().encode()).hexdigest()[:4]
_NAME = re.compile(r"\.study-([0-9a-f]{4})-(\d+)-[0-9a-f]{4}")
_RUNNING: set[Path] = set()     # this process's own work folders
_MOVING = threading.Lock()      # two jobs in one server never move files in at once


class Staged:
    """One study's own copies of whatever it changes in finished folders."""

    def __init__(self, saved: Path):
        self.saved = saved
        self.root: Path | None = None               # made only when needed
        self.folders: dict[str, Path] = {}          # work subfolder -> the folder its files go to
        self.replaced: set[tuple[str, str]] = set()  # saved files that go without a same-named successor

    def folder(self, saved: Path) -> Path:
        """Where this run writes files that belong in ``saved``."""
        if self.root is None:
            self.root = self.saved / f".study-{_HOST}-{os.getpid()}-{secrets.token_hex(2)}"
            self.root.mkdir()
            _RUNNING.add(self.root)
        key = next((k for k, v in self.folders.items() if v == saved), str(len(self.folders)))
        self.folders[key] = saved
        work = self.root / key
        work.mkdir(exist_ok=True)
        return work

    def replaces(self, media: Path) -> None:
        """The saved file with this name goes too when the new study is saved."""
        for key, saved in self.folders.items():
            if media.parent in (saved, self.root / key):
                self.replaced.add((key, media.name))

    def measured_at(self) -> str:
        """The new study's time, to the second. It also tells the new record from
        the earlier one, so a study finished within the same second waits it out."""
        for _ in range(100):
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if self.root is None or now != _measured_at(self.saved):
                break
            time.sleep(0.02)
        return now

    @contextmanager
    def publish(self) -> Iterator[None]:
        """Move the new files into place around the save of breakdown.json.
        If a move or the save fails, every earlier file goes back."""
        if self.root is None:
            yield
            return
        with _MOVING:
            yield from self._move()

    def _move(self) -> Iterator[None]:
        moves = []
        for key, saved in self.folders.items():
            names = {p.name for p in (self.root / key).iterdir()}
            names |= {name for k, name in self.replaced if k == key}
            moves += [[key, saved.name, name, os.path.lexists(saved / name)] for name in sorted(names)]
        storage._write_atomic(self.root / JOURNAL, json.dumps(
            {"measured_at": _measured_at(self.saved), "moves": moves}))
        try:
            for key, _, name, existed in moves:
                saved, new = self.folders[key] / name, self.root / key / name
                if existed:
                    kept = self.root / f"{key}-saved"
                    kept.mkdir(exist_ok=True)
                    _set_aside(saved, kept / name, new)
                if os.path.lexists(new):
                    storage._replace(new, saved)
            yield
        except BaseException:
            _put_back(self.saved, self.root)
            raise
        with suppress(OSError):                     # saved already; recover() tidies up
            (self.root / JOURNAL).unlink()

    def discard(self) -> None:
        """Drop this run's folder, unless it still holds an earlier file."""
        if self.root is not None:
            _RUNNING.discard(self.root)
            if not (self.root / JOURNAL).exists():
                _remove(self.root)


def recover(saved: Path) -> None:
    """Clear what killed studies left in ``saved``. One killed while its files
    were moving into place gets the earlier study's files put back first."""
    from myzing.project.locking import _pid_alive

    for root in sorted(saved.glob(".study-*")):
        name = _NAME.fullmatch(root.name)
        if name is None or name[1] != _HOST or root in _RUNNING:
            continue
        if int(name[2]) != os.getpid() and _pid_alive(int(name[2])):
            continue
        with suppress(ValueError, KeyError, TypeError):     # a journal nobody can read: touch nothing
            _put_back(saved, root)
            _remove(root)


def _measured_at(saved: Path) -> str | None:
    """Which study breakdown.json holds. Later notes on it do not change this."""
    try:
        data = json.loads((saved / "breakdown.json").read_text(encoding="utf-8"))
        return str(data["provenance"]["measured_at"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return None


def _set_aside(saved: Path, kept: Path, new: Path) -> None:
    """Keep the earlier file as ``kept``. A file about to be replaced is linked
    rather than moved, so its folder never goes without a video."""
    if new.is_file() and saved.is_file() and os.access(saved, os.W_OK):
        with suppress(OSError):                     # no hard links on this drive: move it
            os.link(saved, kept)
            return
    storage._replace(saved, kept)


def _remove(root: Path) -> None:
    for path in root.rglob("*"):                    # Windows does not delete read-only copies
        if path.is_file() and not path.is_symlink() and not os.access(path, os.W_OK):
            with suppress(OSError):
                path.chmod(0o600)
    shutil.rmtree(root, ignore_errors=True)


def _put_back(saved: Path, root: Path) -> None:
    """Undo an unfinished publish. Safe to repeat, and does nothing once the
    new breakdown.json is in place."""
    try:
        journal = json.loads((root / JOURNAL).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    if journal["measured_at"] == _measured_at(saved):
        for key, folder, name, existed in reversed(journal["moves"]):
            target, new, kept = saved.parent / folder / name, root / key / name, root / f"{key}-saved" / name
            if os.path.lexists(target) and not os.path.lexists(new) and (not existed or os.path.lexists(kept)):
                storage._replace(target, new)       # the new file had moved in
            if existed and os.path.lexists(kept) and not os.path.lexists(target):
                storage._replace(kept, target)
    (root / JOURNAL).unlink()
