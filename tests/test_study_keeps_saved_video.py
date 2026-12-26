"""A second study that fails leaves the first one exactly as it was.

Real storage and real ingest on a real folder. Only the media tools and the
measurement stages are fake, so this runs in the fast suite on every platform.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from myzing import storage
from myzing.study import api, ingest, source_map, staging
from myzing.study.proc import MediaError
from tests.test_study_api import wire_measurement_stages_only
from tests.test_study_ingest import FakeTools, probe_json, use

URL = "https://www.tiktok.com/@cleo/video/777"
BAD = b"BAD-VIDEO"
HEAD = b"v" * (1 << 20)     # a local file's folder name comes from its first megabyte and its size


class Tools(FakeTools):
    """ffprobe refuses empty and damaged files; the web can be switched off."""

    online = True

    def __call__(self, cmd, timeout=None):
        if cmd[0] == "ffprobe":
            data = Path(cmd[-1]).read_bytes()
            if not data or data.endswith(BAD):
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="moov atom not found")
        if cmd[0] == "yt-dlp" and not self.online:
            self.calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="network is unreachable")
        return super().__call__(cmd, timeout)


def wire(monkeypatch) -> Tools:
    fake = Tools()
    use(monkeypatch, fake)
    wire_measurement_stages_only(monkeypatch)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port))])
    monkeypatch.setattr(source_map, "build_source_map", lambda p, d, f, shots:
                        source_map.SourceMap(f, d, [s.start for s in shots[1:]]))

    def frames(media, folder, shots, duration, warnings):
        (folder / "frames").mkdir(exist_ok=True)
        for shot in shots:
            shot.keyframe = f"frames/shot_{shot.index:03d}.jpg"
            (folder / shot.keyframe).write_bytes(b"frame of " + media.read_bytes()[-12:])

    monkeypatch.setattr(api.keyframes_mod, "extract_keyframes", frames)
    return fake


@pytest.fixture
def tools(monkeypatch, zing_workspace):
    return wire(monkeypatch)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "talk.mp4"
    path.write_bytes(HEAD + b"first-version")
    return path


def snapshot(slug: str) -> dict:
    """Every file in the study's folder, with its bytes."""
    folder = storage.breakdown_dir(slug)
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def studied(source) -> tuple[str, dict]:
    api.study(str(source))
    slug = storage.slug_for(str(source))
    storage.save_judgment(slug, {"hook": {"why": "written by a person"}})
    before = snapshot(slug)
    assert {"breakdown.json", "breakdown.md", "frames/shot_000.jpg"} <= set(before)
    return slug, before


def second_version(source: Path, ending: bytes = b"other-version") -> None:
    source.write_bytes(HEAD + ending)       # same name, size and first megabyte


def test_source_that_went_bad(tools, source):
    slug, before = studied(source)
    second_version(source, b"dead" + BAD)
    with pytest.raises(MediaError, match="ffprobe failed on media.mp4"):
        api.study(str(source))
    assert snapshot(slug) == before


@pytest.mark.parametrize("kept_bytes", [b"", b"cut short" + BAD])
def test_kept_copy_that_went_bad(tools, tmp_path, kept_bytes):
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"good video")
    api.study(URL, kept_media=kept)
    before = snapshot("tiktok-777")
    kept.write_bytes(kept_bytes)
    tools.online = False
    with pytest.raises(MediaError, match="could not fetch"):
        api.study(URL, kept_media=kept)
    assert snapshot("tiktok-777") == before
    tools.online = True
    b = api.study(URL, kept_media=kept)     # as before: a bad kept copy means a fresh download
    assert storage.find_media("tiktok-777").read_bytes() == b"fake-video" and b.meta.title == "why ice"
    assert sorted(snapshot("tiktok-777")) == sorted([*before, "breakdown.json.bak", "media.info.json"])


STAGES = [("shots_mod", "detect_shots"), ("keyframes_mod", "extract_keyframes"), ("transcribe_mod", "transcribe"),
          ("captions_mod", "read_captions"), ("audio_mod", "measure_audio"), ("report", "render_markdown")]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
@pytest.mark.parametrize("module,name", STAGES)
def test_any_stage_that_fails(tools, source, monkeypatch, module, name, error):
    slug, before = studied(source)
    second_version(source)

    def fail(*args, **kwargs):
        raise error("stage broke")

    monkeypatch.setattr(getattr(api, module), name, fail)
    with pytest.raises(error, match="stage broke"):
        api.study(str(source))
    assert snapshot(slug) == before


def test_finished_second_study_replaces_the_first(tools, source):
    slug, before = studied(source)
    second_version(source)
    b = api.study(str(source))
    after = snapshot(slug)
    assert sorted(after) == sorted([*before, "breakdown.json.bak"])
    assert after["media.mp4"] == source.read_bytes()
    assert after["frames/shot_000.jpg"].endswith(b"ther-version")
    assert after["breakdown.json.bak"] == before["breakdown.json"]
    assert b.judgment == storage.load_breakdown(slug).judgment == {"hook": {"why": "written by a person"}}


def fail_at(monkeypatch, step: int, error: OSError) -> list:
    """Make the numbered write or rename fail, counting from when the new files start to move in."""
    seen = []
    real = {name: getattr(os, name) for name in ("replace", "link")}

    def wrap(name):
        def call(src, dst, *args, **kwargs):
            if seen or Path(dst).name == staging.JOURNAL:
                seen.append((name, Path(dst).name))
                if len(seen) == step:
                    raise error
            return real[name](src, dst, *args, **kwargs)
        return call

    for name in real:
        monkeypatch.setattr(os, name, wrap(name))
    monkeypatch.setattr("time.sleep", lambda s: None)
    return seen


def count_steps(source, monkeypatch) -> int:
    with monkeypatch.context() as m:
        seen = fail_at(m, 0, OSError())
        api.study(str(source))
    return len(seen)


def test_disk_full_or_locked_file_at_every_step_of_the_move(tools, source, monkeypatch):
    slug, _ = studied(source)
    second_version(source)
    steps = count_steps(source, monkeypatch)
    assert steps == 6       # journal, frame, video, text, breakdown.json.bak, breakdown.json
    failures = 0
    for step in range(1, steps + 1):
        before = snapshot(slug)
        second_version(source, f"version-{step:05d}".encode())
        with monkeypatch.context() as m:
            fail_at(m, step, OSError(28, "No space left on device"))
            try:
                api.study(str(source))
            except OSError:
                failures += 1
                after = snapshot(slug)
                after.pop("breakdown.json.bak"), before.pop("breakdown.json.bak")
                assert after == before, step
            else:
                assert storage.find_media(slug).read_bytes() == source.read_bytes()
    assert failures == steps


def test_file_that_stays_locked_goes_back_at_the_next_study(tools, source, monkeypatch):
    slug, before = studied(source)
    second_version(source)
    folder, real = storage.breakdown_dir(slug), os.replace

    def locked(src, dst):
        if Path(dst) == folder / "breakdown.json" or Path(src).suffix == ".tmp":    # the last move, and every undo
            raise PermissionError(13, "open in another program")
        return real(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", locked)
        m.setattr("time.sleep", lambda s: None)
        with pytest.raises(PermissionError):
            api.study(str(source))
    assert snapshot(slug)["frames/shot_000.jpg"] != before["frames/shot_000.jpg"]   # it could not be undone yet
    second_version(source, b"dead" + BAD)
    with pytest.raises(MediaError):
        api.study(str(source))
    assert snapshot(slug) == before


def test_files_the_first_study_did_not_have_are_taken_out_again(tools, tmp_path, monkeypatch):
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"good video")
    api.study(URL, kept_media=kept)
    before, folder = snapshot("tiktok-777"), storage.breakdown_dir("tiktok-777")
    assert "media.info.json" not in before
    kept.write_bytes(BAD)       # so the second study downloads, which adds media.info.json
    real = staging._rename

    def full_disk(source, target):
        if target == folder / "breakdown.json":
            assert (folder / "media.info.json").is_file()
            raise OSError(28, "No space left on device")
        real(source, target)

    monkeypatch.setattr(staging, "_rename", full_disk)
    with pytest.raises(OSError, match="No space left"):
        api.study(URL, kept_media=kept)
    assert snapshot("tiktok-777") == before


def test_killed_right_after_the_save_keeps_the_new_study(tools, source, monkeypatch):
    slug, _ = studied(source)
    second_version(source)
    real = Path.unlink
    with monkeypatch.context() as m:
        def stopped(path, *args, **kwargs):
            if path.name == staging.JOURNAL:
                raise PermissionError(13, "stopped before tidying up")
            return real(path, *args, **kwargs)
        m.setattr(Path, "unlink", stopped)
        api.study(str(source))
    storage.save_judgment(slug, {"hook": {"why": "a later note"}})
    folder = storage.breakdown_dir(slug)
    left = {k: v for k, v in snapshot(slug).items() if not k.startswith(".study-")}
    assert list(folder.glob(".study-*"))
    second_version(source, b"dead" + BAD)
    with pytest.raises(MediaError):
        api.study(str(source))
    assert snapshot(slug) == left and left["media.mp4"].endswith(b"other-version")


@pytest.mark.parametrize("text", ["{}", "[]", "null", "cut sho",
                                  '[["0", "media.mp4", 16, false], ["0", "breakdown.json", null, false]]',
                                  '[["0", "../media.mp4", 16, false], ["0", "breakdown.json", null, false]]'])
def test_unreadable_leftover_does_not_block_the_next_study(tools, source, text):
    slug, _ = studied(source)
    left = storage.breakdown_dir(slug) / f".study-{staging._HOST}-{os.getpid()}-abcd"
    (left / "saved" / "0").mkdir(parents=True)
    (left / "saved" / "0" / "media.mp4").write_bytes(b"an earlier video")
    (left / staging.JOURNAL).write_text(text, encoding="utf-8")
    second_version(source)
    api.study(str(source))
    assert storage.find_media(slug).read_bytes() == source.read_bytes()
    assert (left / "saved" / "0" / "media.mp4").is_file()


@pytest.mark.parametrize("damage", ["cut short", "gone"])
def test_backup_that_is_not_whole_is_never_put_back(tools, source, damage):
    slug, before = studied(source)
    folder = storage.breakdown_dir(slug)
    left = folder / f".study-{staging._HOST}-{os.getpid()}-abcd"
    (left / "0").mkdir(parents=True)
    (left / "0" / "breakdown.json").write_bytes(b"{}")
    (left / "saved" / "0").mkdir(parents=True)
    (left / "saved" / "0" / "breakdown.json").write_bytes(before["breakdown.json"])
    if damage == "cut short":
        (left / "saved" / "0" / "media.mp4").write_bytes(b"half")
    items = [["0", name, len(before[name]), False] for name in ("breakdown.json", "media.mp4")]
    (left / staging.JOURNAL).write_text(json.dumps(items), encoding="utf-8")
    left_as_it_was = snapshot(slug)
    second_version(source, b"dead" + BAD)
    with pytest.raises(MediaError, match="ffprobe failed on media.mp4"):
        api.study(str(source))
    assert snapshot(slug) == left_as_it_was


KILLED = """
import os, sys
from pathlib import Path
import pytest
from myzing.study import api, staging
from tests.test_study_keeps_saved_video import wire
patch = pytest.MonkeyPatch()
wire(patch)
step, seen = int(sys.argv[2]), []
for name in ("replace", "link"):
    def call(src, dst, *args, real=getattr(os, name), **kwargs):
        if seen or Path(dst).name == staging.JOURNAL:
            seen.append(dst)
            if len(seen) > step:
                os._exit(9)     # no cleanup of any kind runs
        return real(src, dst, *args, **kwargs)
    setattr(os, name, call)
api.study(sys.argv[1])
"""


@pytest.mark.parametrize("step", range(6))
def test_killed_while_the_files_move_in(tools, source, step):
    slug, before = studied(source)
    second_version(source)
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "ZING_HOME": str(storage.workspace_root()),
           "PYTHONPATH": os.pathsep.join([str(root / "src"), str(root)])}
    code = subprocess.run([sys.executable, "-c", KILLED, str(source), str(step)], env=env, cwd=root).returncode
    assert code == 9
    assert storage.find_media(slug) is not None         # never a moment without a video
    second_version(source, b"dead" + BAD)
    with pytest.raises(MediaError):
        api.study(str(source))
    after = snapshot(slug)
    if after["breakdown.json"] == before["breakdown.json"]:
        assert {k: v for k, v in after.items() if k in before} == before
        # Only what an interrupted save_breakdown has always left.
        assert all(k == "breakdown.json.bak" or k.endswith(".part") for k in after.keys() - before.keys())
    else:                                               # killed after the save: the new study stands
        assert after["media.mp4"].endswith(b"other-version") and b"ther-version" in after["frames/shot_000.jpg"]


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing violation on rename")
@pytest.mark.parametrize("name", ["media.mp4", "frames/shot_000.jpg", "breakdown.md", "breakdown.json"])
def test_file_open_in_another_program(tools, source, name):
    slug, before = studied(source)
    second_version(source)
    with (storage.breakdown_dir(slug) / name).open("rb"):
        with pytest.raises(PermissionError):
            api.study(str(source))
    after = snapshot(slug)
    after.pop("breakdown.json.bak", None)
    assert after == before


def test_first_study_that_fails_late_still_keeps_its_download(tools, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(api.report, "render_markdown", lambda b: (_ for _ in ()).throw(RuntimeError("late")))
        with pytest.raises(RuntimeError):
            api.study(URL)
    b = api.study(URL)
    assert "reusing already-downloaded media: media.mp4" in b.warnings and len(tools.commands("yt-dlp")) == 1
    assert sorted(snapshot("tiktok-777")) == ["breakdown.json", "breakdown.md", "frames/shot_000.jpg",
                                              "media.info.json", "media.mp4"]


def test_reencoded_download_replaces_the_file_it_came_from(tools, monkeypatch):
    folder = storage.breakdown_dir("tiktok-777")
    folder.mkdir(parents=True)
    (folder / "media.webm").write_bytes(b"download")
    tools.probe_stdouts = [probe_json(codec="vp9")]
    with monkeypatch.context() as m:
        m.setattr(api.shots_mod, "detect_shots", lambda *a: (_ for _ in ()).throw(RuntimeError("late")))
        with pytest.raises(RuntimeError):
            api.study(URL)
    assert snapshot("tiktok-777") == {"media.webm": b"download"}
    tools.probe_stdouts = [probe_json(codec="vp9"), probe_json()]
    b = api.study(URL)
    assert b.meta.media_path == "media.mp4" and storage.find_media("tiktok-777").read_bytes() == b"fake-cfr-video"
    assert "media.webm" not in snapshot("tiktok-777")


def test_bad_kept_copy_does_not_leave_the_older_video_first_in_line(tools, tmp_path):
    kept = tmp_path / "kept.mov"
    kept.write_bytes(b"good video")
    api.study(URL, kept_media=kept)
    kept.write_bytes(BAD)
    b = api.study(URL, kept_media=kept)
    assert b.meta.media_path == "media.mp4" == storage.find_media("tiktok-777").name


def test_newer_kept_copy_with_another_ending_is_the_one_used(tools, tmp_path):
    first, second = tmp_path / "kept.mov", tmp_path / "kept.mkv"
    first.write_bytes(b"older video"), second.write_bytes(b"newer video")
    api.study(URL, kept_media=first)
    b = api.study(URL, kept_media=second)
    found = storage.find_media("tiktok-777")
    assert b.meta.media_path == found.name and found.read_bytes() == b"newer video"
    assert [k for k in snapshot("tiktok-777") if k.startswith("media.")] == [found.name]


def test_saved_file_that_matches_the_bad_kept_copy_is_not_deleted(tools, tmp_path):
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"good video")
    api.study(URL, kept_media=kept)
    kept.write_bytes(BAD)
    storage.find_media("tiktok-777").write_bytes(BAD)
    before = snapshot("tiktok-777")
    tools.online = False
    with pytest.raises(MediaError, match="could not fetch"):
        api.study(URL, kept_media=kept)
    assert snapshot("tiktok-777") == before


def test_trim_of_a_link_keeps_its_saved_original_too(tools, tmp_path, monkeypatch):
    def select(original, folder, *args, **kwargs):
        target = Path(folder) / "reference-selection.mp4"
        target.write_bytes(b"trim of " + Path(original).read_bytes())
        return target, {"source": str(Path(original).resolve()), "analysis_limited": False}

    monkeypatch.setattr("myzing.reference_range.select_local", select)
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"one")
    from myzing import reference_range
    slug = reference_range.slug(URL, 1, 2, None)
    first = api.study(URL, kept_media=kept, ref_start=1, ref_end=2)
    before, original = snapshot(slug), snapshot(slug + "-reference-source")
    assert original == {"media.mp4": b"one"} and before["media.mp4"] == b"trim of one"

    kept.write_bytes(b"two")
    with monkeypatch.context() as m:
        m.setattr(api.audio_mod, "measure_audio", lambda *a: (_ for _ in ()).throw(RuntimeError("late")))
        with pytest.raises(RuntimeError):
            api.study(URL, kept_media=kept, ref_start=1, ref_end=2)
    assert (snapshot(slug), snapshot(slug + "-reference-source")) == (before, original)

    second = api.study(URL, kept_media=kept, ref_start=1, ref_end=2)
    assert snapshot(slug)["media.mp4"] == b"trim of two"
    assert snapshot(slug + "-reference-source") == {"media.mp4": b"two"}
    assert sorted(snapshot(slug)) == sorted([*before, "breakdown.json.bak"])
    source = second.provenance["reference_range"]["source"]
    assert source == first.provenance["reference_range"]["source"] and Path(source).read_bytes() == b"two"


def test_read_only_source_leaves_nothing_behind(tools, source):
    slug, before = studied(source)
    second_version(source, b"dead" + BAD)
    source.chmod(0o444)
    try:
        with pytest.raises(MediaError):
            api.study(str(source))
    finally:
        source.chmod(0o644)
    assert snapshot(slug) == before
    assert not list(storage.breakdown_dir(slug).glob(".study-*"))


def test_only_leftovers_of_dead_studies_on_this_computer_are_cleared(tools, source):
    slug, _ = studied(source)
    folder, host = storage.breakdown_dir(slug), staging._HOST
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        other = "0000" if host != "0000" else "1111"
        live = [folder / f".study-{host}-{child.pid}-aaaa", folder / f".study-{other}-{child.pid}-bbbb"]
        dead = folder / f".study-{host}-{os.getpid()}-cccc"
        for path in [*live, dead]:
            (path / "0").mkdir(parents=True)
        api.study(str(source))
        assert all(path.is_dir() for path in live) and not dead.exists()
    finally:
        child.communicate(b"\n")
    api.study(str(source))
    assert not live[0].exists() and live[1].is_dir()


def test_two_studies_at_once_in_one_program_leave_one_complete_study(tools, source, monkeypatch):
    slug, before = studied(source)
    second_version(source)
    real, nested = api.shots_mod.detect_shots, []

    def detect(*args, **kwargs):
        if not nested:
            nested.append(1)
            api.study(str(source))      # another job starts and finishes while this one measures
        return real(*args, **kwargs)

    monkeypatch.setattr(api.shots_mod, "detect_shots", detect)
    api.study(str(source))
    after = snapshot(slug)
    assert sorted(after) == sorted([*before, "breakdown.json.bak"]) and after["media.mp4"] == source.read_bytes()


def test_two_studies_in_the_same_second_are_never_mixed_up(tools, tmp_path, monkeypatch):
    def run(name, callback=None):
        kept = tmp_path / f"{name}.mp4"
        kept.write_bytes(name.encode())
        return api.study(URL, kept_media=kept, phase_callback=callback)

    run("first")
    real = Path.unlink

    def stopped(path, *args, **kwargs):
        if path.name == staging.JOURNAL:
            raise PermissionError(13, "stopped before tidying up")
        return real(path, *args, **kwargs)

    with monkeypatch.context() as m:
        def another(phase):
            if phase == "markdown":
                run("inner")
                m.setattr(Path, "unlink", stopped)
        run("outer", another)
    before = {k: v for k, v in snapshot("tiktok-777").items() if not k.startswith(".study-")}
    assert before["media.mp4"] == b"outer" and before["frames/shot_000.jpg"] == b"frame of outer"
    staging.recover(storage.breakdown_dir("tiktok-777"))
    assert snapshot("tiktok-777") == before


def test_first_study_is_written_in_place(tools, source):
    assert ingest.ingest(str(source)).staged.root is None


def leftover(slug: str, pid: int, host: str = "", backup: bytes = b"the only copy") -> Path:
    """A study that stopped with the saved video already moved out."""
    folder = storage.breakdown_dir(slug)
    root = folder / f".study-{host or staging._HOST}-{pid}-abcd"
    record = (folder / "breakdown.json").read_bytes()
    for name, data in {"0/breakdown.json": b"{}", "saved/0/breakdown.json": record, "saved/0/media.mp4": backup}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    items = [["0", "breakdown.json", len(record), False], ["0", "media.mp4", len(backup), False]]
    (root / staging.JOURNAL).write_text(json.dumps(items), encoding="utf-8")
    (folder / "media.mp4").unlink()
    return root


@pytest.fixture
def unread(monkeypatch):
    """Make the next reads of a journal fail; returns how many are still to fail."""
    left, real, clock = [0], Path.read_bytes, [0.0]

    def read(path):
        if path.name == staging.JOURNAL and left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use")
        return real(path)

    def sleep(seconds):
        clock[0] += seconds
    monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.setattr(staging.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(staging.time, "sleep", sleep)
    return left


@pytest.fixture
def ended():
    """The number of a program that is not running any more."""
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    return child.pid


@pytest.mark.parametrize("state", ["never readable", "a folder"])
def test_journal_that_cannot_be_read_is_set_aside_with_its_backup(tools, source, unread, ended, state):
    slug, _ = studied(source)
    root, folder = leftover(slug, ended), storage.breakdown_dir(slug)
    aside, text = root.with_name(root.name + "-unreadable"), (root / staging.JOURNAL).read_bytes()
    if state == "a folder":
        (root / staging.JOURNAL).unlink()
        (root / staging.JOURNAL).mkdir()
    else:
        unread[0] = 10**6
    staging.recover(folder)
    assert not root.exists() and (aside / "saved/0/media.mp4").read_bytes() == b"the only copy"

    unread[0] = 0                               # readable again: it must not undo the study that finishes next
    if state == "a folder":
        (aside / staging.JOURNAL).rmdir()
        (aside / staging.JOURNAL).write_bytes(text)
    second_version(source)
    api.study(str(source))
    done = snapshot(slug)
    staging.recover(folder)
    assert snapshot(slug) == done and done["media.mp4"].endswith(b"other-version")
    assert (aside / "saved/0/media.mp4").read_bytes() == b"the only copy"


def test_journal_that_is_busy_for_a_moment_is_used(tools, source, unread, ended):
    slug, before = studied(source)
    root = leftover(slug, ended, backup=before["media.mp4"])
    unread[0] = 2
    staging.recover(storage.breakdown_dir(slug))
    assert snapshot(slug) == before and not root.exists()


@pytest.mark.parametrize("owner", ["running", "another computer", "ended, but the folder is held open"])
def test_unreadable_journal_that_may_still_be_in_use_stops_the_study(tools, source, unread, ended, monkeypatch, owner):
    slug, _ = studied(source)
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        root = leftover(slug, child.pid if owner == "running" else ended,
                        ("0000" if staging._HOST != "0000" else "1111") if owner == "another computer" else "")
        if owner.startswith("ended"):
            real = os.replace

            def held(src, dst):
                if Path(src) == root:
                    raise PermissionError(13, "open in another program")
                return real(src, dst)
            monkeypatch.setattr(os, "replace", held)
        as_it_was = snapshot(slug)
        unread[0] = 10**6
        with pytest.raises(OSError) as stopped:
            api.study(str(source))
        assert str(root) in str(stopped.value) and "move" in str(stopped.value)
        unread[0] = 0
        assert snapshot(slug) == as_it_was
    finally:
        child.communicate(b"\n")


def test_journal_that_another_program_just_removed_is_left_to_it(tools, source, monkeypatch, ended):
    slug, _ = studied(source)
    root, real = leftover(slug, ended), Path.read_bytes

    def gone(path):
        if path.name == staging.JOURNAL:
            raise FileNotFoundError(2, "gone")
        return real(path)
    with monkeypatch.context() as m:
        m.setattr(Path, "read_bytes", gone)
        staging.recover(storage.breakdown_dir(slug))
    assert (root / "saved/0/media.mp4").read_bytes() == b"the only copy"


def test_backup_that_cannot_be_looked_at_stops_the_study_and_is_not_set_aside(tools, source, monkeypatch, ended):
    slug, before = studied(source)
    root, real = leftover(slug, ended, backup=before["media.mp4"]), os.lstat

    def denied(path, *args, **kwargs):
        if Path(path) == root / "saved/0/media.mp4":
            raise PermissionError(13, "denied")
        return real(path, *args, **kwargs)
    with monkeypatch.context() as m:
        m.setattr(os, "lstat", denied)
        with pytest.raises(PermissionError, match="denied"):
            api.study(str(source))
    assert (root / staging.JOURNAL).is_file()
    staging.recover(storage.breakdown_dir(slug))
    assert snapshot(slug) == before


@pytest.mark.parametrize("ending", ["webm", "ts", "mpg"])
def test_rejected_copy_that_cannot_be_deleted_does_not_keep_the_old_video(tools, tmp_path, monkeypatch, ending):
    kept = tmp_path / f"kept.{ending}"
    kept.write_bytes(b"good video")
    api.study(URL, kept_media=kept)
    before, real = snapshot("tiktok-777"), Path.unlink
    kept.write_bytes(BAD)

    def stuck(path, *args, **kwargs):
        if path.name == f"media.{ending}":
            raise PermissionError(13, "open in another program")
        return real(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", stuck)
    with monkeypatch.context() as m:
        m.setattr(api.report, "render_markdown", lambda b: (_ for _ in ()).throw(RuntimeError("late")))
        with pytest.raises(RuntimeError):
            api.study(URL, kept_media=kept)
    assert snapshot("tiktok-777") == before
    b = api.study(URL, kept_media=kept)
    assert [k for k in snapshot("tiktok-777") if k.startswith("media.") and k != "media.info.json"] == ["media.mp4"]
    assert b.meta.media_path == "media.mp4" and storage.find_media("tiktok-777").read_bytes() == b"fake-video"


def published(slug: str, chosen: str, prepare) -> dict:
    staged = staging.Staged(storage.breakdown_dir(slug))
    work = staged.folder(storage.breakdown_dir(slug))
    prepare(work)
    staged.chose(work / chosen)
    try:
        staged.publish(storage.load_breakdown(slug))
    finally:
        staged.discard()
    return snapshot(slug)


def test_chosen_video_that_is_the_saved_one_stays_beside_a_rejected_copy(tools, source):
    slug, before = studied(source)

    def prepare(work):
        staging.take(storage.breakdown_dir(slug) / "media.mp4", work)
        (work / "media.webm").write_bytes(BAD)
    after = published(slug, "media.mp4", prepare)
    assert after["media.mp4"] == before["media.mp4"] and "media.webm" not in after


def test_saved_video_whose_name_differs_only_in_capitals(tools, source):
    slug, _ = studied(source)
    folder = storage.breakdown_dir(slug)
    (folder / "media.mp4").rename(folder / "media.MP4")
    after = published(slug, "media.mp4", lambda work: (work / "media.mp4").write_bytes(b"new video"))
    assert [v for k, v in after.items() if k.lower() == "media.mp4"] == [b"new video"]
