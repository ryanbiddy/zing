"""Moving a second study into place, with a fault at every file call.

Real files in a real folder. Each case runs one publish (or one recovery) and
breaks exactly one numbered call: it raises before or after taking effect, the
disk stays full from there on, or the program is gone. There is one right answer
each time: the earlier study until breakdown.json has moved, the new one after.

Every case breaks one call in eight, each starting at a different one, so a
normal run stays short. ZING_EVERY_FAULT=1 breaks every call in every case.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import stat
import zlib
from pathlib import Path

import pytest

from myzing import storage
from myzing.study import staging
from tests.test_study_report import sample

SLUG = "talk"
OLD, NEW, BROKEN = b"the first video, whole", b"the second video, whole", b"cut sh"
CALLS = [(os, name) for name in ("lstat", "listdir", "scandir", "replace", "link", "unlink", "mkdir", "chmod", "rmdir")]
CALLS += [(shutil, "copy2"), (Path, "open"), (Path, "read_bytes")]
NEEDS_SPACE = {"link", "mkdir", "copy2", "replace"}


def steps(request):
    """The calls this case breaks, one after another."""
    if os.environ.get("ZING_EVERY_FAULT") == "1":
        return itertools.count(1)
    return itertools.count(1 + zlib.crc32(request.node.name.encode()) % 8, 8)


class Killed(BaseException):
    """The program is gone: nothing it does from here on reaches the disk."""


class Faults:
    """Counts file calls and breaks the numbered one."""

    def __init__(self, monkeypatch, at=0, mode="", after_each=lambda: None):
        self.count, self.at, self.mode, self.dead, self.busy = 0, at, mode, False, False
        self.after_each, self.log = after_each, []
        for owner, name in CALLS:
            monkeypatch.setattr(owner, name, self.wrap(name, getattr(owner, name)))

    def wrap(self, name, real):
        def call(*args, **kwargs):
            if self.busy:
                return real(*args, **kwargs)
            if self.dead:
                raise Killed
            self.count += 1
            self.log.append((name, *(Path(a).name for a in args[:2] if isinstance(a, (str, Path)))))
            hit = self.count == self.at
            if hit and self.mode == "kill":
                self.dead = True
                raise Killed
            if hit and self.mode == "before" or self.mode == "full" and self.count >= self.at and name in NEEDS_SPACE:
                raise OSError(28 if self.mode == "full" else 5, f"fault before {name}")
            self.busy = True
            try:
                result = real(*args, **kwargs)
                self.after_each()
            finally:
                self.busy = False
            if hit and self.mode == "after":
                raise OSError(5, f"fault after {name}")
            return result
        return call


def write(folder: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


SCENES = {
    "same ending": ({"media.mp4": OLD, "frames/a.jpg": b"old a", "frames/b.jpg": b"old b"},
                    {"media.mp4": NEW, "frames/a.jpg": b"new a", "frames/c.jpg": b"new c"}),
    "other ending": ({"media.mov": OLD, "frames/a.jpg": b"old a"}, {"media.mp4": NEW, "frames/a.jpg": b"new a"}),
    "damaged video first in line": ({"media.mp4": BROKEN, "media.webm": OLD}, {"media.mp4": NEW}),
    "no frames before": ({"media.mp4": OLD}, {"media.mp4": NEW, "frames/a.jpg": b"new a", "media.info.json": b"{}"}),
    "trimmed link": ({"media.mp4": OLD, "+media.webm": OLD}, {"media.mp4": NEW, "+media.mp4": NEW}),
    "read-only": ({"media.mp4": OLD, "frames/a.jpg": b"old a"}, {"media.mp4": NEW, "frames/a.jpg": b"new a"}),
    "rejected copy left behind": ({"media.webm": OLD, "caption-geometry.json": b"{}"},
                                  {"media.mp4": NEW, "caption-geometry.json": b"{}", "-media.webm": BROKEN}),
}


class Scene:
    def __init__(self, name: str):
        self.name, (self.before, self.after) = name, SCENES[name]
        self.saved = storage.breakdown_dir(SLUG)
        self.original = self.saved.with_name(SLUG + "-reference-source")

    def split(self, files):
        return ({k: v for k, v in files.items() if k[0] not in "+-"}, {k[1:]: v for k, v in files.items() if k[0] == "+"})

    def reset(self) -> None:
        for folder in (self.saved, self.original):
            if folder.exists():
                staging._remove(folder)
        staging._RUNNING.clear()
        mine, original = self.split(self.before)
        write(self.saved, mine)
        write(self.original, original)
        breakdown = sample()
        breakdown.judgment = {"hook": {"why": "written by a person"}}
        storage._write_breakdown_json(self.saved, breakdown)
        (self.saved / "breakdown.md").write_bytes(b"old text")
        if self.name == "read-only":
            for path in (self.saved / "media.mp4", self.saved / "frames" / "a.jpg"):
                path.chmod(stat.S_IREAD)

    def second(self) -> staging.Staged:
        staged = staging.Staged(self.saved)
        mine, original = self.split(self.after)
        rejected = {k[1:]: v for k, v in self.after.items() if k[0] == "-"}
        # The saved caption-geometry.json is not among the new files: a study only takes away what it replaces.
        write(staged.folder(self.saved), {**mine, "breakdown.md": b"new text"} | rejected)
        if rejected:
            (staged.root / "0" / "caption-geometry.json").unlink()
        staged.chose(staged.root / "0" / "media.mp4")
        if original:
            write(staged.folder(self.original), original)
            staged.chose(staged.root / "1" / "media.mp4")
        if self.name == "read-only":
            (staged.root / "0" / "media.mp4").chmod(stat.S_IREAD)
        return staged

    def publish(self, staged) -> None:
        breakdown = sample()
        breakdown.judgment, breakdown.meta.title = {}, "the second study"
        try:
            staged.publish(breakdown)
        finally:
            staged.discard()

    def look(self, leftovers=False) -> dict:
        found = {}
        for folder in (self.saved, self.original):
            for path in sorted(folder.rglob("*")):
                name = path.relative_to(self.saved.parent).as_posix()
                if path.is_file() and (leftovers or "/.study-" not in name):
                    found[name] = path.read_bytes(), bool(path.stat().st_mode & stat.S_IWRITE)
        return found

    def has_video(self) -> None:
        for folder in (self.saved, self.original):
            if folder.exists() and any(k[0] == "+" for k in self.before) or folder == self.saved:
                videos = [p.read_bytes() for p in sorted(folder.iterdir()) if staging._is_video(p.name)]
                assert OLD in videos or NEW in videos, f"no video in {folder.name}: {videos}"


@pytest.fixture(params=SCENES)
def scene(request, zing_workspace, monkeypatch):
    monkeypatch.setattr(os, "fsync", lambda fd: None)           # thousands of moves; no power cut is simulated here
    return Scene(request.param)


@pytest.fixture(params=["links", "no links"])
def links(request, monkeypatch):
    if request.param == "no links":
        def refuse(*args, **kwargs):
            raise OSError(1, "no hard links on this drive")
        monkeypatch.setattr(os, "link", refuse)


def both(scene) -> tuple[dict, dict]:
    scene.reset()
    old = scene.look()
    scene.publish(scene.second())
    new = scene.look(leftovers=True)
    assert old != new and not [name for name in new if "/.study-" in name]
    return old, new


def is_saved(scene) -> bool:
    return json.loads((scene.saved / "breakdown.json").read_bytes())["meta"]["title"] == "the second study"


def test_the_second_study_replaces_the_first(scene, links):
    _, new = both(scene)
    mine, original = scene.split(scene.after)
    want = {f"{SLUG}/{k}": v for k, v in mine.items()} | {f"{scene.original.name}/{k}": v for k, v in original.items()}
    text = {f"{SLUG}/{k}" for k in ("breakdown.json", "breakdown.json.bak", "breakdown.md")}
    assert {k: v[0] for k, v in new.items() if k not in text} == want and text <= set(new)
    record = json.loads(new[f"{SLUG}/breakdown.json"][0])
    assert record["judgment"] == {"hook": {"why": "written by a person"}} and storage.find_media(SLUG).read_bytes() == NEW


@pytest.mark.parametrize("mode", ["before", "after", "kill", "full"])
def test_a_fault_at_every_step(scene, links, monkeypatch, request, mode):
    old, new = both(scene)
    outcomes = {"old": 0, "new": 0}
    for at in steps(request):
        scene.reset()
        staged = scene.second()
        raised = None
        with monkeypatch.context() as m:
            faults = Faults(m, at, mode, scene.has_video)
            try:
                scene.publish(staged)
            except (OSError, Killed) as exc:
                raised = exc
        if faults.count < at:
            break
        where = (at, faults.log[-1], mode, raised)
        saved = is_saved(scene)
        want = new if saved else old
        assert saved or raised, where                           # a study that was not saved says so
        if mode in ("before", "after") or saved:
            assert scene.look() == want, where                  # put back at once
        staging._RUNNING.clear()                                # as in the next program
        with monkeypatch.context() as m:
            Faults(m, after_each=scene.has_video)
            staging.recover(scene.saved)
        assert scene.look(leftovers=True) == want, where
        outcomes["new" if saved else "old"] += 1
    assert at > 40 and all(outcomes.values()), outcomes


@pytest.mark.parametrize("mode", ["before", "after", "kill", "full"])
def test_a_fault_at_every_step_of_putting_it_back(scene, links, monkeypatch, request, mode):
    old, _ = both(scene)

    def killed_before_the_record_moved():
        scene.reset()
        real = staging._rename

        def rename(source, target):
            if target == scene.saved / "breakdown.json":
                raise Killed
            real(source, target)
        with monkeypatch.context() as m:
            m.setattr(staging, "_rename", rename)
            m.setattr(staging, "_settle", lambda *a: None)
            m.setattr(staging.Staged, "discard", lambda self: None)
            with pytest.raises(Killed):
                scene.publish(scene.second())
        staging._RUNNING.clear()
        assert scene.look() != old

    for at in steps(request):
        killed_before_the_record_moved()
        with monkeypatch.context() as m:
            faults = Faults(m, at, mode, scene.has_video)
            try:
                staging.recover(scene.saved)
            except (OSError, Killed):
                pass
        if faults.count < at:
            break
        with monkeypatch.context() as m:
            Faults(m, after_each=scene.has_video)
            staging.recover(scene.saved)
        assert scene.look(leftovers=True) == old, (at, faults.log[-1], mode)
    assert at > 20
