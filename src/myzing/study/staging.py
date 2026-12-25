"""Keep the earlier study until a second one of the same source has finished.

A second study works in a folder of its own inside the breakdown folder. At the
end its files move into place, with a complete backup of everything they
replace, and the rename of breakdown.json is what makes the new study count.
Until that rename, any error or kill is undone from the backups.

Only FileNotFoundError means a file is absent. Every other error is raised, so
a failed lookup is never taken for a missing file.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import stat
import threading
import time
from contextlib import suppress
from hashlib import file_digest, sha256
from pathlib import Path, PurePosixPath

from myzing import storage

JOURNAL = "journal.json"
RECORD = "breakdown.json"
BUSY_S = 5.0                    # how long another live program gets to finish moving its files
_HOST = sha256(socket.gethostname().encode()).hexdigest()[:4]
_NAME = re.compile(r"\.study-([0-9a-f]{4})-(\d+)-[0-9a-f]{4}")
_RUNNING: set[Path] = set()     # this process's own work folders
_LOCK = threading.Lock()        # held to publish, recover, and change _RUNNING; no callback runs under it


class Staged:
    """One study's own copies of whatever it changes in finished folders."""

    def __init__(self, saved: Path):
        self.saved = saved
        self.root: Path | None = None           # made only when there is something to protect
        self.video: dict[str, str] = {}         # work subfolder -> the video this study chose and probed

    def folder(self, saved: Path) -> Path:
        """Where this run writes files that belong in ``saved``: the study's own
        folder, or the one that keeps a trimmed link's original."""
        key = next(k for k in "01" if _target(self.saved, k) == saved)
        with _LOCK:
            if self.root is None:
                root = self.saved / f".study-{_HOST}-{os.getpid()}-{secrets.token_hex(2)}"
                root.mkdir()
                self.root = root
                _RUNNING.add(root)
            for name in {"0", key}:
                (self.root / name).mkdir(exist_ok=True)
        return self.root / key

    def chose(self, video: Path) -> None:
        """The video that was probed. No other video in that folder is kept."""
        if self.root is not None and video.parent.parent == self.root:
            self.video[video.parent.name] = video.name

    def publish(self, breakdown) -> None:
        """Move the new files into place. If it raises, the earlier study is
        back, or the next study of this source puts it back first."""
        with _LOCK:
            _recover(self.saved)
            try:
                self._publish(breakdown)
            except BaseException:
                with suppress(OSError):         # what cannot be undone now stays recorded for the next study
                    _settle(self.saved, self.root)
                raise
            with suppress(OSError):             # saved already; recovery tidies up
                _settle(self.saved, self.root)

    def _publish(self, breakdown) -> None:
        new, root = self.root / "0", self.root
        earlier = _look(self.saved / RECORD)
        if earlier is not None:
            if not breakdown.judgment:
                with suppress(ValueError, AttributeError):      # a damaged record has no judgment to keep
                    breakdown.judgment = json.loads((self.saved / RECORD).read_bytes()).get("judgment") or breakdown.judgment
            _copy(self.saved / RECORD, new / (RECORD + ".bak"))
        storage._write_breakdown_json(new, breakdown)
        items = self._items()
        for key, name, size, _ in items:
            if size is not None:
                backup = root / "saved" / key / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                _copy(_target(self.saved, key) / name, backup)
                if os.lstat(backup).st_size != size:
                    raise OSError(f"could not back up {name}: it changed while it was copied")
        installs = [(key, name) for key, name, _, goes in items if not goes and (key, name) != ("0", RECORD)]
        for key, name in installs:
            state = os.lstat(root / key / name)
            if not state.st_mode & stat.S_IWRITE:               # never a link: _copy() copies read-only files
                os.chmod(root / key / name, state.st_mode | stat.S_IWRITE)
            (_target(self.saved, key) / name).parent.mkdir(parents=True, exist_ok=True)
        storage._write_atomic(root / JOURNAL, json.dumps(items))
        for key, name in installs:
            _rename(root / key / name, _target(self.saved, key) / name)
        for key, name, _, goes in items:
            if goes:
                _move_out(_target(self.saved, key) / name, root)
        _rename(new / RECORD, self.saved / RECORD)              # from here the new study counts

    def _items(self) -> list[tuple[str, str, int | None, bool]]:
        """Every saved file that will change: work subfolder, name, its size now
        (None: not there), and whether it only goes."""
        items = []
        for key in sorted(k for k in os.listdir(self.root) if k in ("0", "1")):
            work, saved, video = self.root / key, _target(self.saved, key), self.video.get(key)
            folders = _files(work)
            for folder, names in folders.items():
                written = []
                for name in names:
                    if not folder and _is_video(name) and name != video:
                        continue                                # a rejected copy that could not be deleted
                    here, there = os.lstat(work / folder / name), _look(saved / folder / name)
                    written.append(there)
                    if there is None or not os.path.samestat(here, there):
                        items.append((key, (PurePosixPath(folder) / name).as_posix(), there and there.st_size, False))
                for name in _names(saved / folder):
                    if name not in names and (folder or (video and _is_video(name))):
                        there = _look(saved / folder / name)
                        # On a drive that ignores case this can be a file just written.
                        if there and not any(w and os.path.samestat(w, there) for w in written):
                            items.append((key, (PurePosixPath(folder) / name).as_posix(), there.st_size, True))
        return items

    def discard(self) -> None:
        """Drop this run's folder, unless it still holds an unfinished move."""
        if self.root is not None:
            with _LOCK, suppress(OSError):
                _RUNNING.discard(self.root)
                if _look(self.root / JOURNAL) is None:
                    _remove(self.root)


def has_earlier(saved: Path) -> bool:
    """Is there a study or a video here that a new study must not harm?"""
    return any(name == RECORD or _is_video(name) for name in _names(saved))


def take(saved: Path, work: Path, *beside: str) -> Path | None:
    """This study's own link or copy of a saved video, and of named files beside
    it, so nothing another study does can change them. None if it is gone."""
    with _LOCK:
        if _look(saved) is None:
            return None
        for name in (saved.name, *beside):
            if _look(saved.with_name(name)) is not None:
                _copy(saved.with_name(name), work / name)
    return work / saved.name


def recover(saved: Path) -> None:
    """Settle what stopped studies left in ``saved``."""
    with _LOCK:
        _recover(saved)


def _recover(saved: Path) -> None:
    from myzing.project.locking import _pid_alive

    for name in sorted(_names(saved)):
        match, root = _NAME.fullmatch(name), saved / name
        if match is None:
            continue
        host, pid = match[1], int(match[2])
        try:
            unfinished = _look(root / JOURNAL) is not None
        except NotADirectoryError:
            continue
        if unfinished:
            # Always settled: a later study must not be saved on top of it.
            deadline = time.monotonic() + BUSY_S
            while (host != _HOST or (pid != os.getpid() and _pid_alive(pid))) and time.monotonic() < deadline:
                time.sleep(0.05)
                if _look(root / JOURNAL) is None:
                    break
            else:
                _settle(saved, root)
        elif host == _HOST and root not in _RUNNING and (pid == os.getpid() or not _pid_alive(pid)):
            _remove(root)


def _settle(saved: Path, root: Path) -> None:
    """Undo an unfinished publish, or tidy up after a finished one. Can be
    stopped and repeated anywhere: backups are never moved."""
    if _look(root / JOURNAL) is not None:
        items = _read_journal(root)
        if items is None:
            return                                              # damaged: touch nothing
        if _look(root / "0" / RECORD) is not None:              # still waiting, so it was never saved
            _undo(saved, root, items)
        (root / JOURNAL).unlink()
    _remove(root)


def _undo(saved: Path, root: Path, items: list) -> None:
    # Files that only went come back first, so an earlier video is there again
    # before the new one is touched. Files that are new here go last.
    for key, name, size, _ in sorted(items, key=lambda item: (item[2] is None, not item[3])):
        target, backup = _target(saved, key) / name, root / "saved" / key / name
        now = _look(target)
        if size is None:
            if now is not None:
                _move_out(target, root)
            continue
        kept = os.lstat(backup)
        if now is None or not _same(target, now, backup, kept):
            fresh = root / f"{secrets.token_hex(4)}.tmp"
            _copy(backup, fresh)
            target.parent.mkdir(parents=True, exist_ok=True)
            _rename(fresh, target)
        elif now.st_mode != kept.st_mode:
            os.chmod(target, stat.S_IMODE(kept.st_mode))


def _read_journal(root: Path) -> list | None:
    """The journal's items, or None if it or its backups are not whole."""
    text = (root / JOURNAL).read_bytes()
    try:
        items = [tuple(item) for item in json.loads(text)]
        seen = set()
        for key, name, size, goes in items:
            parts = PurePosixPath(name).parts
            if (key not in ("0", "1") or not parts or any(p in ("..", "/") or re.search(r'[\\:]', p) for p in parts)
                    or (key, name) in seen or not isinstance(goes, bool)
                    or not (size is None and not goes or type(size) is int)):
                return None
            seen.add((key, name))
    except (ValueError, TypeError):
        return None
    if ("0", RECORD) not in seen:
        return None
    try:
        whole = stat.S_ISDIR(os.lstat(root / "0").st_mode) and all(
            os.lstat(root / "saved" / key / name).st_size == size for key, name, size, _ in items if size is not None)
    except (FileNotFoundError, NotADirectoryError):
        return None
    return items if whole else None


def _target(saved: Path, key: str) -> Path:
    return saved if key == "0" else saved.with_name(saved.name + "-reference-source")


def _is_video(name: str) -> bool:
    return Path(name).stem == "media" and Path(name).suffix.lower() in storage._MEDIA_EXTS


def _look(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _names(folder: Path) -> list[str]:
    try:
        return os.listdir(folder)
    except FileNotFoundError:
        return []


def _files(work: Path, folder: str = "") -> dict[str, list[str]]:
    """Names of the files in every folder under ``work``."""
    found: dict[str, list[str]] = {folder: []}
    for name in sorted(os.listdir(work / folder)):
        inner = (PurePosixPath(folder) / name).as_posix()
        if stat.S_ISDIR(os.lstat(work / inner).st_mode):
            found |= _files(work, inner)
        else:
            found[folder].append(name)
    return found


def _copy(source: Path, target: Path) -> None:
    """A link where that is safe, or a copy. Read-only files are always copied,
    so the flag can be changed on one without changing the other."""
    if stat.S_ISREG(mode := os.lstat(source).st_mode) and mode & stat.S_IWRITE:
        with suppress(OSError):                                 # no hard links on this drive
            os.link(source, target)
            return
        target.unlink(missing_ok=True)                          # never write through a link that was made after all
    shutil.copy2(source, target, follow_symlinks=False)


def _rename(source: Path, target: Path) -> None:
    if os.name == "nt":                                         # Windows does not replace a read-only file
        there = _look(target)
        if there and not there.st_mode & stat.S_IWRITE:
            os.chmod(target, stat.S_IWRITE)
    storage._replace(source, target)


def _move_out(path: Path, root: Path) -> None:
    storage._replace(path, root / f"{secrets.token_hex(4)}.out")


def _same(a: Path, a_state: os.stat_result, b: Path, b_state: os.stat_result) -> bool:
    if os.path.samestat(a_state, b_state):
        return True
    if a_state.st_size != b_state.st_size or stat.S_IFMT(a_state.st_mode) != stat.S_IFMT(b_state.st_mode):
        return False
    if stat.S_ISLNK(a_state.st_mode):
        return os.readlink(a) == os.readlink(b)
    with a.open("rb") as one, b.open("rb") as two:
        return file_digest(one, "sha256").digest() == file_digest(two, "sha256").digest()


def _remove(root: Path) -> None:
    for folder, _, names in os.walk(root):                      # Windows does not delete read-only copies
        for name in names:
            path = Path(folder, name)
            with suppress(OSError):
                if not os.lstat(path).st_mode & stat.S_IWRITE:
                    os.chmod(path, stat.S_IWRITE)
    shutil.rmtree(root, ignore_errors=True)
