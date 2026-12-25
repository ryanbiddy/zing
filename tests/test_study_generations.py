"""A failed, killed or superseded study never costs the user the saved video.

Real storage and real ingest on a real folder. Only the media tools and the
measurement stages are fake, so this runs in the fast suite on every platform.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from myzing import doctor, engagement, mcp_server, storage
from myzing.schemas import Breakdown
from myzing.study import api, ingest, source_map
from myzing.study.proc import MediaError
from tests.test_study_api import wire_measurement_stages_only
from tests.test_study_ingest import FakeTools, use

URL = "https://www.tiktok.com/@cleo/video/777"
BAD = b"BAD-VIDEO"
MEGABYTE = 1 << 20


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


@pytest.fixture
def tools(monkeypatch, zing_workspace):
    fake = Tools()
    use(monkeypatch, fake)
    wire_measurement_stages_only(monkeypatch)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port))])
    monkeypatch.setattr(source_map, "build_source_map", lambda p, d, f, shots:
                        source_map.SourceMap(f, d, [s.start for s in shots[1:]]))

    def frames(media, folder, shots, duration, warnings):
        (folder / "frames").mkdir()
        for shot in shots:
            shot.keyframe = f"frames/shot_{shot.index:03d}.jpg"
            (folder / shot.keyframe).write_bytes(b"jpeg")

    monkeypatch.setattr(api.keyframes_mod, "extract_keyframes", frames)
    return fake


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "talk.mp4"
    path.write_bytes(b"v" * MEGABYTE + b"tail-of-the-file")
    return path


def damage(path: Path) -> None:
    """Same name, size and first megabyte, so it lands in the same study."""
    data = path.read_bytes()
    path.write_bytes(data[:-len(BAD)] + BAD)


def snapshot(slug: str) -> dict:
    """Everything a reader of the current study can open."""
    b = storage.load_breakdown(slug)
    folder = storage.breakdown_dir(slug)
    media = storage.study_media(slug, b)
    assert media is not None and media == storage.find_media(slug)
    return {
        "record": (folder / "breakdown.json").read_bytes(),
        "video": media.read_bytes(),
        "frames": [(folder / s.keyframe).read_bytes() for s in b.shots],
    }


# -- the two reported losses ---------------------------------------------------

def test_failed_restudy_of_a_damaged_source_keeps_the_saved_video(tools, source):
    good = source.read_bytes()
    api.study(str(source))
    slug = storage.slug_for(str(source))
    before = snapshot(slug)
    damage(source)
    assert storage.slug_for(str(source)) == slug

    with pytest.raises(MediaError, match="moov atom"):
        api.study(str(source))

    assert snapshot(slug) == before
    assert storage.find_media(slug).read_bytes() == good


def test_failed_restudy_from_an_emptied_kept_copy_keeps_the_saved_video(tools, tmp_path):
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"kept-video")
    api.study(URL, kept_media=kept)
    before = snapshot("tiktok-777")
    kept.write_bytes(b"")
    tools.online = False

    with pytest.raises(MediaError) as failure:
        api.study(URL, kept_media=kept)

    assert "network is unreachable" in str(failure.value)  # both reasons, not only the last
    assert "kept media failed probe" in str(failure.value)
    assert snapshot("tiktok-777") == before


# -- any other way to fail -----------------------------------------------------

STAGES = [("shots_mod", "detect_shots"), ("keyframes_mod", "extract_keyframes"),
          ("transcribe_mod", "transcribe"), ("captions_mod", "read_captions"),
          ("audio_mod", "measure_audio"), ("report", "render_markdown")]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
@pytest.mark.parametrize("module,name", STAGES)
def test_failure_in_any_stage_keeps_the_saved_study(tools, source, monkeypatch, module, name, error):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    before = snapshot(slug)

    def fail(*args, **kwargs):
        raise error("stage stopped")

    monkeypatch.setattr(getattr(api, module), name, fail)
    with pytest.raises(error):
        api.study(str(source))
    assert snapshot(slug) == before


@pytest.mark.parametrize("target", ["breakdown.json", "breakdown.json.bak", "gen"])
def test_failed_save_keeps_the_saved_study(tools, source, monkeypatch, target):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    before = snapshot(slug)
    real = os.replace

    def full_disk(src, dest):
        if Path(dest).name == target:
            raise OSError("no space left on device")
        return real(src, dest)

    if target == "gen":
        monkeypatch.setattr(Path, "write_text", lambda *a, **k: (_ for _ in ()).throw(OSError("no space left on device")))
    elif target == "breakdown.json.bak":  # the backup is a copy, not a replace
        real = storage.shutil.copyfile
        monkeypatch.setattr(storage.shutil, "copyfile", full_disk)
    else:
        monkeypatch.setattr(os, "replace", full_disk)
    with pytest.raises(OSError, match="no space"):
        api.study(str(source))
    assert snapshot(slug) == before


def test_video_changed_while_measuring_is_not_saved(tools, source, monkeypatch):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    before = snapshot(slug)

    def meddle(media, *args, **kwargs):
        media.unlink()
        media.write_bytes(b"x" * source.stat().st_size)  # same size, other bytes
        return api.audio_mod.AudioResult(audio=storage.load_breakdown(slug).audio)

    monkeypatch.setattr(api.audio_mod, "measure_audio", meddle)
    with pytest.raises(ValueError, match="changed during the study"):
        api.study(str(source))
    assert snapshot(slug) == before


def test_missing_keyframe_is_not_saved(tools, source, monkeypatch):
    def nothing_written(media, folder, shots, duration, warnings):
        shots[0].keyframe = "frames/shot_000.jpg"

    monkeypatch.setattr(api.keyframes_mod, "extract_keyframes", nothing_written)
    with pytest.raises(ValueError, match="frames/shot_000.jpg"):
        api.study(str(source))
    assert not list(storage.breakdowns_root().glob("*/breakdown.json"))


def test_source_changing_while_it_is_copied_is_refused(tools, source, monkeypatch):
    real = ingest.shutil.copy2

    def copy(src, dest):
        real(src, dest)
        with open(dest, "ab") as stream:
            stream.write(b"more")

    monkeypatch.setattr(ingest.shutil, "copy2", copy)
    with pytest.raises(OSError, match="changed while it was being copied"):
        api.study(str(source))


# -- what a passing re-study does ----------------------------------------------

def test_unchanged_restudy_links_instead_of_copying(tools, source, monkeypatch):
    first = api.study(str(source))
    slug = storage.slug_for(str(source))
    video = storage.find_media(slug)
    monkeypatch.setattr(ingest.shutil, "copy2", lambda *a: pytest.fail("identical video was copied"))
    second = api.study(str(source))

    assert storage.generation_of(first) != storage.generation_of(second)
    assert video.is_file() and storage.find_media(slug).samefile(video)
    assert storage.retained_runs() == (1, _own_bytes(slug, first))


def _own_bytes(slug, b):
    """What the replaced run alone holds: its text files and stills, not the shared video."""
    folder = storage.study_folder(storage.breakdown_dir(slug), b)
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and p.stem != "media")


def test_url_study_that_fails_late_does_not_download_twice(tools, monkeypatch):
    with monkeypatch.context() as broken:
        broken.setattr(api.audio_mod, "measure_audio", lambda *a: (_ for _ in ()).throw(RuntimeError("stopped")))
        with pytest.raises(RuntimeError):
            api.study(URL)
    b = api.study(URL)

    assert len(tools.commands("yt-dlp")) == 1
    assert b.provenance["study_media"]["acquisition"] == "cache_reuse"
    assert any("reusing already-downloaded media: media.mp4" in w for w in b.warnings)
    assert b.meta.author == "cleo"  # the download's own details came along


def test_unusable_kept_copy_downloads_instead_of_reusing_an_older_video(tools, tmp_path):
    api.study(URL)
    b = api.study(URL, kept_media=tmp_path / "gone.mp4")
    assert len(tools.commands("yt-dlp")) == 2
    assert b.provenance["study_media"]["acquisition"] == "download"


def test_study_made_before_run_folders_is_read_and_never_rewritten(tools, source):
    slug = storage.slug_for(str(source))
    old = storage.media_target(slug, "mp4")
    old.write_bytes(b"old-layout-video")
    storage.save_breakdown(Breakdown.from_dict({"meta": {
        "source_url": str(source), "platform": "file", "media_path": "media.mp4"}, "judgment": {"study": {"a": 1}}}),
        slug=slug)
    assert storage.study_media(slug, storage.load_breakdown(slug)) == old

    api.study(str(source))

    now = storage.load_breakdown(slug)
    assert old.read_bytes() == b"old-layout-video"
    assert storage.find_media(slug).read_bytes() == source.read_bytes()
    assert now.judgment == {"study": {"a": 1}}
    assert now.provenance["judgment_origin"]["study"] == {"generation": "legacy", "bound": False}


def test_in_place_original_is_never_treated_as_a_cached_copy(tools, source, monkeypatch):
    with monkeypatch.context() as local:
        local.setenv("ZING_LOCAL_MEDIA_IN_PLACE", "1")
        api.study(str(source))
    slug = storage.slug_for(str(source))
    assert storage.load_breakdown(slug).meta.media_path == str(source.resolve())
    assert storage.find_media(slug) is None

    api.study(str(source))
    assert not storage.find_media(slug).samefile(source)  # a hard link would let edits leak in


# -- one record, one video -----------------------------------------------------

def test_get_breakdown_paths_all_join_onto_dir(tools, source):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    reply = mcp_server.h_get_breakdown(slug)
    base = Path(reply["dir"])
    assert reply["breakdown"]["meta"]["media_path"] == "media.mp4"
    assert (base / "media.mp4").read_bytes() == source.read_bytes()
    assert [s["keyframe"] for s in reply["breakdown"]["shots"]] == ["frames/shot_000.jpg"]
    assert (base / "frames" / "shot_000.jpg").is_file()


def test_truncated_video_is_reported_missing_not_served(tools, source):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    storage.find_media(slug).write_bytes(b"cut short")
    assert storage.find_media(slug) is None
    assert storage.list_breakdowns()[0]["has_media"] is False


def test_note_about_a_replaced_study_never_lands_on_the_new_one(tools, source, monkeypatch):
    first = api.study(str(source))
    slug = storage.slug_for(str(source))
    api.study(str(source))
    with pytest.raises(storage.StudyReplaced):
        storage.annotate_study(slug, first, project_reference={"a": 1})

    first.provenance["source_handoff"] = {
        "acquisition": "kept_media", "refetch": False, "source_ref": "uoink://item/1", "sha256": "0" * 64}
    monkeypatch.setattr(engagement, "record_opened", lambda *a: {"state": "pending"})
    mcp_server._record_engagement_if_earned(first, slug)
    stored = storage.load_breakdown(slug)
    assert "engagement" not in stored.provenance and "project_reference" not in stored.provenance


def test_judgment_saved_while_a_note_is_added_survives(tools, source):
    b = api.study(str(source))
    slug = storage.slug_for(str(source))
    storage.save_judgment(slug, {"study": {"hook": "question"}})
    storage.annotate_study(slug, b, source_sha256="abc")  # b was loaded before the judgment
    stored = storage.load_breakdown(slug)
    assert stored.judgment == {"study": {"hook": "question"}}
    assert stored.provenance["source_sha256"] == "abc"


def test_late_judgment_is_kept_as_history(tools, source):
    first = api.study(str(source))
    slug = storage.slug_for(str(source))
    run = storage.generation_of(first)
    saved = mcp_server.h_save_judgment(slug, {"hook": "x"}, section="custom", generation=run)
    assert saved["ok"] and "superseded" not in saved
    second = storage.generation_of(api.study(str(source)))

    late = mcp_server.h_save_judgment(slug, {"hook": "late"}, section="custom", generation=run)

    assert late["ok"] and late["superseded"] is True
    b = storage.load_breakdown(slug)
    assert b.judgment["custom"]["hook"] == "x"
    assert b.provenance["judgment_origin"]["custom"] == {"generation": run, "bound": True}
    assert b.provenance["judgment_history"][0]["judgment"]["custom"]["hook"] == "late"
    api.study(str(source))
    assert len(storage.load_breakdown(slug).provenance["judgment_history"]) == 1
    assert second != run


# -- records that cannot be trusted --------------------------------------------

def test_two_videos_that_share_a_folder_name_are_not_mixed(tools):
    first, second = "https://youtu.be/AbCdEfGhIjK", "https://youtu.be/abcdefghijk"
    assert storage.slug_for(first) == storage.slug_for(second)
    api.study(first)
    before = snapshot(storage.slug_for(first))
    with pytest.raises(ValueError, match="source_conflict"):
        api.study(second)
    assert snapshot(storage.slug_for(first)) == before
    api.study("https://www.youtube.com/watch?v=AbCdEfGhIjK")  # the same video by another link


def test_damaged_record_is_set_aside_and_no_video_is_guessed(tools, source):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    record = storage.breakdown_dir(slug) / "breakdown.json"
    record.write_text('{"meta":', encoding="utf-8")
    storage.media_target(slug, "mp4").write_bytes(b"older layout leftovers")
    assert storage.find_media(slug) is None

    api.study(str(source))
    assert storage.find_media(slug).read_bytes() == source.read_bytes()
    aside = list(record.parent.glob("breakdown.json.damaged-*"))
    assert [p.read_text(encoding="utf-8") for p in aside] == ['{"meta":']


def test_damaged_run_marker_is_an_error_not_an_old_study():
    for marker in ({}, {"generation": "../../other"}, "x", {"generation": 3}):
        with pytest.raises(ValueError, match="study_media"):
            storage.generation_of({"provenance": {"study_media": marker}})


# -- trims -----------------------------------------------------------------------

def test_trims_share_one_playable_download(tools, monkeypatch):
    cut_from = []

    def select(original, folder, *args, **kwargs):
        cut_from.append(Path(original))
        out = Path(folder) / "reference-selection.mp4"
        out.write_bytes(b"trim-%d" % len(cut_from))
        return out, {"start": 0, "end": 5, "analysis_limited": False}

    monkeypatch.setattr("myzing.reference_range.select_local", select)
    with monkeypatch.context() as broken:
        broken.setattr(tools, "info", {})
        real = Tools.__call__
        broken.setattr(Tools, "__call__", lambda self, cmd, timeout=None: (
            subprocess.CompletedProcess(cmd, 1, "", "moov atom not found") if cmd[0] == "ffprobe"
            else real(self, cmd, timeout)))
        with pytest.raises(MediaError):
            api.study(URL, ref_start=0, ref_end=5)

    api.study(URL, ref_start=0, ref_end=5)
    b = api.study(URL, ref_start=5, ref_end=10)

    assert len(tools.commands("yt-dlp")) == 3  # broken one, good one, second range has its own cache name
    again = api.study(URL, ref_start=5, ref_end=10)
    assert len(tools.commands("yt-dlp")) == 3
    assert again.provenance["study_media"]["acquisition"] == "cache_reuse"
    assert cut_from[-1] == cut_from[-2] and cut_from[-1].is_file()
    assert b.meta.media_path.endswith("/media.mp4")
    names = {p.name for p in storage.study_folder(
        next(storage.breakdowns_root().glob(f"*/gen/{storage.generation_of(b)}")).parents[1], b).iterdir()}
    # The trim was renamed, not kept twice; the record is here because ``again`` replaced it.
    assert names == {"media.mp4", "frames", "breakdown.md", "breakdown.json"}


# -- the lock --------------------------------------------------------------------

HOLD = """
import sys, time
from myzing import storage
with storage.record_lock(sys.argv[1]):
    print("held", flush=True)
    sys.stdin.read()
"""


def test_another_process_holding_the_record_blocks_then_releases_on_kill(tools, source, monkeypatch):
    api.study(str(source))
    slug = storage.slug_for(str(source))
    before = snapshot(slug)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    holder = subprocess.Popen([sys.executable, "-c", HOLD, slug], env=env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert holder.stdout.readline().strip() == "held"
        monkeypatch.setattr(storage, "LOCK_WAIT_S", 0.2)
        with pytest.raises(storage.StudyBusy, match="another process"):
            api.study(str(source))
        reply = mcp_server.h_save_judgment(slug, {"a": 1}, section="custom")
        assert not reply["ok"] and "not saved" in reply["error"]
        assert snapshot(slug) == before
    finally:
        holder.kill()
        holder.wait()
        holder.stdin.close()
        holder.stdout.close()
    monkeypatch.setattr(storage, "LOCK_WAIT_S", 30)
    assert mcp_server.h_save_judgment(slug, {"a": 1}, section="custom")["ok"]


def test_storage_that_ignores_locks_is_refused(tools, source, monkeypatch):
    monkeypatch.setattr("myzing.model_fetch._try_lock", lambda stream: True)
    monkeypatch.setattr("myzing.model_fetch._unlock", lambda stream: None)
    monkeypatch.setattr(storage, "_LOCKS_WORK", set())
    with pytest.raises(storage.StudyBusy, match="ignores file locks"):
        api.study(str(source))
    assert not list(storage.breakdowns_root().glob("*/breakdown.json"))


def test_writers_at_the_same_time_lose_nothing(tools, source):
    b = api.study(str(source))
    slug, root = storage.slug_for(str(source)), storage.workspace_root()
    errors = []

    def write(number):
        try:
            with storage.use_workspace(root):
                storage.save_judgment(slug, {f"s{number}": {"n": number}})
                storage.annotate_study(slug, Breakdown.from_dict(b.to_dict()), **{f"note{number}": number})
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stored = storage.load_breakdown(slug)
    assert not errors
    assert set(stored.judgment) == {f"s{n}" for n in range(8)}
    assert all(stored.provenance[f"note{n}"] == n for n in range(8))


# -- found in review --------------------------------------------------------------

def test_a_first_download_of_a_look_alike_id_is_never_reused(tools, monkeypatch):
    upper, lower = "https://youtu.be/AbCdEfGhIjK", "https://youtu.be/abcdefghijk"
    slug, real, raced = storage.slug_for(lower), storage.new_generation, []

    def other_video_lands_first(name):
        if not raced:
            raced.append(1)
            folder = real(name)
            (folder / "media.mp4").write_bytes(b"the other video")
            storage.publish_source(name, upper, folder / "media.mp4")
        return real(name)

    monkeypatch.setattr(storage, "new_generation", other_video_lands_first)
    with pytest.raises(ValueError, match="source_conflict"):
        api.study(lower)
    assert storage.find_media(slug).read_bytes() == b"the other video"
    assert not (storage.breakdown_dir(slug) / "breakdown.json").exists()


def test_download_after_an_audio_only_kept_copy_is_probed_itself(tools, tmp_path):
    from tests.test_study_ingest import probe_json
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"sound only")
    audio_only = json.dumps({"streams": [{"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "5"}})
    tools.probe_stdouts = [audio_only, probe_json()]
    b = api.study(URL, kept_media=kept)
    assert b.provenance["study_media"]["acquisition"] == "download" and b.meta.duration == 42.5


def _run_job(slug, source):
    storage.write_status(slug, state="running")
    mcp_server._run_study(api.study, source, slug, storage.workspace_root())
    return storage.read_status(slug)


def test_job_whose_source_changed_does_not_publish_an_empty_study(tools, source):
    queued = storage.slug_for(str(source))
    source.write_bytes(b"another film altogether")
    status = _run_job(queued, str(source))
    assert status["state"] == "failed" and "source changed" in status["error"]
    assert not (storage.breakdown_dir(queued) / "breakdown.json").exists()
    assert storage.find_media(storage.slug_for(str(source))).read_bytes() == source.read_bytes()


def test_job_is_done_even_when_the_receipt_cannot_be_added(tools, source, monkeypatch):
    def busy(*args):
        raise storage.StudyBusy("held elsewhere")

    monkeypatch.setattr(mcp_server, "_record_engagement_if_earned", busy)
    slug = storage.slug_for(str(source))
    status = _run_job(slug, str(source))
    assert status["state"] == "done" and "held elsewhere" in status["warning"]
    reply = mcp_server.h_get_breakdown(slug)
    assert reply["state"] == "done" and "held elsewhere" in reply["warning"]


def test_match_keeps_the_study_it_measured(tools, source, monkeypatch):
    from myzing.match import api as match

    b = api.study(str(source))
    slug = storage.slug_for(str(source))
    record = storage.breakdown_dir(slug) / "breakdown.json"
    studied = {"path": str(record), "generation": storage.generation_of(b)}
    assert match._studied(studied).breakdown.meta.media_path == b.meta.media_path
    api.study(str(source))
    assert match._studied(studied).breakdown.meta.media_path == b.meta.media_path

    measured = []

    def analyze(media, *, breakdown, tags):
        measured.append(storage.generation_of(breakdown))
        raise RuntimeError("far enough")

    monkeypatch.setattr("myzing.audio.api.analyze", analyze)
    monkeypatch.setattr("myzing.inspect.timeline.inspect_timeline", lambda *a, breakdown, **k: analyze(None, breakdown=breakdown.breakdown, tags=None))
    for use_it in (lambda: match._audio({**studied, "media": str(source)}, True),
                   lambda: match._inspect_impl(None, None, {**studied, "slug": slug}, storage.workspace_root(), 1)):
        with pytest.raises(RuntimeError, match="far enough"):
            use_it()
    assert measured == [studied["generation"]] * 2

    (storage.study_folder(record.parent, b) / "breakdown.json").unlink()
    with pytest.raises(storage.StudyReplaced, match="cannot be opened"):
        match._studied(studied)


def test_a_shared_video_is_never_opened_for_writing(tools, source, monkeypatch):
    api.study(str(source))
    opened, real = [], Path.open

    def watch(self, mode="r", *args, **kwargs):
        if self.stem == "media" and set(mode) & set("wa+"):
            opened.append(self)
        return real(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", watch)
    api.study(str(source))
    assert opened == []


def test_old_layout_reads_the_file_its_record_names_and_never_comes_back(tools, source):
    slug = storage.slug_for(str(source))
    storage.media_target(slug, "mkv").write_bytes(b"stale")
    named = storage.media_target(slug, "mov")
    named.write_bytes(b"studied")
    old = Breakdown.from_dict({"meta": {"source_url": str(source), "platform": "file", "media_path": "media.mov"}})
    storage.save_breakdown(old, slug=slug)
    assert storage.find_media(slug) == storage.study_media(slug, old) == named
    new = storage.generation_of(api.study(str(source)))
    with pytest.raises(storage.StudyReplaced):
        storage.annotate_study(slug, old, note=1)
    assert storage.generation_of(storage.load_breakdown(slug)) == new


@pytest.mark.parametrize("how", ["in_place", "trim"])
def test_original_changing_between_hash_and_read_is_refused(tools, source, monkeypatch, how):
    from myzing.project import api as projects

    options = {}
    if how == "in_place":
        monkeypatch.setenv("ZING_LOCAL_MEDIA_IN_PLACE", "1")
    else:
        def select(original, folder, *args, **kwargs):
            out = Path(folder) / "reference-selection.mp4"
            out.write_bytes(b"trim")
            return out, {"start": 0, "end": 5, "analysis_limited": False,
                         "source_sha256": ingest._digest(Path(original))}
        monkeypatch.setattr("myzing.reference_range.select_local", select)
        options = {"ref_start": 0, "ref_end": 5}
    real = projects.hash_file

    def hash_then_change(path):
        value = real(path)
        source.write_bytes(source.read_bytes() + b"more")
        return value

    monkeypatch.setattr(projects, "hash_file", hash_then_change)
    with pytest.raises(MediaError, match="changed while"):
        api.study(str(source), **options)


def test_direction_file_always_shows_the_stored_judgment(tools, source, monkeypatch):
    from myzing import direction

    api.study(str(source))
    slug = storage.slug_for(str(source))
    monkeypatch.setattr(mcp_server, "load_prompt", lambda section: None)
    monkeypatch.setattr(direction, "render_direction", lambda body, name: body["say"])
    real = storage.save_judgment

    def then_another_lands(*args, **options):
        saved = real(*args, **options)
        monkeypatch.setattr(storage, "save_judgment", real)
        mcp_server.h_save_judgment(slug, {"say": "second"}, section="direct")
        return saved

    monkeypatch.setattr(storage, "save_judgment", then_another_lands)
    reply = mcp_server.h_save_judgment(slug, {"say": "first"}, section="direct")
    assert Path(reply["direction_md"]).read_text(encoding="utf-8") == "second"


def test_text_box_file_is_named_where_it_is(tools, source, monkeypatch):
    real = api.report.render_markdown

    def with_boxes(b):
        folder = storage.breakdown_dir(storage.slug_for(str(source)))
        (storage.study_folder(folder, b) / "caption-geometry.json").write_text("{}", encoding="utf-8")
        return real(b)

    monkeypatch.setattr(api.report, "render_markdown", with_boxes)
    monkeypatch.setattr(api.audio_mod, "measure_audio", lambda *a: api.audio_mod.AudioResult(
        audio=Breakdown.from_dict({"meta": {"source_url": "", "platform": "file"}}).audio,
        provenance={"caption_geometry": {"file": "caption-geometry.json"}}))
    b = api.study(str(source))
    slug = storage.slug_for(str(source))
    assert (storage.breakdown_dir(slug) / b.provenance["caption_geometry"]["file"]).is_file()
    assert mcp_server.h_get_breakdown(slug)["breakdown"]["provenance"]["caption_geometry"]["file"] == "caption-geometry.json"


# -- doctor and audio maps ---------------------------------------------------------

def test_doctor_reports_what_failed_runs_hold(tools, source, monkeypatch, tmp_path):
    assert "no earlier" in doctor.check_study_files().detail
    api.study(str(source))
    damage(source)
    with pytest.raises(MediaError):
        api.study(str(source))
    check = doctor.check_study_files()
    assert check.data == {"retained_runs": 1, "retained_bytes": source.stat().st_size}
    assert check.ok and not check.fix

    monkeypatch.setenv("ZING_HOME", str(tmp_path / "OneDrive - Work" / "zing"))
    synced = doctor.check_study_files()
    assert synced.mark == "warning" and "ZING_HOME" in synced.fix


def test_audio_map_of_an_earlier_run_is_ignored_with_a_warning(tools, source):
    from myzing.director.inventory import audio_map_path

    b = api.study(str(source))
    folder = storage.breakdown_dir(storage.slug_for(str(source)))
    beside, warnings = folder / "audio-map.json", []
    opened = storage.open_study(folder.name)
    assert audio_map_path(opened, warnings) is None
    beside.write_text(json.dumps({"source": "media.mp4"}), encoding="utf-8")
    assert audio_map_path(opened, warnings) is None and len(warnings) == 1
    beside.write_text(json.dumps({"source": b.meta.media_path}), encoding="utf-8")
    assert audio_map_path(opened, warnings) == beside
    own = opened.derived / "audio-map.json"
    own.parent.mkdir(parents=True)
    own.write_text("{}", encoding="utf-8")
    assert audio_map_path(opened, warnings) == own and len(warnings) == 1


def test_a_video_another_run_can_find_is_never_opened_for_writing(tools, monkeypatch):
    # Once source.json names the download, a second study may link it at any moment.
    source_record = storage.breakdown_dir(storage.slug_for(URL)) / storage.SOURCE_RECORD
    plain, opened = Path.open, []

    def watch(path, mode="r", *args, **kwargs):
        if path.name == "media.mp4" and mode not in ("r", "rb") and source_record.exists():
            opened.append((path, mode))
        return plain(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", watch)
    api.study(URL)
    assert source_record.exists() and opened == []


def test_a_download_with_no_length_is_not_kept_for_the_next_try(tools):
    from tests.test_study_ingest import probe_json
    no_length = json.dumps({"streams": [{"codec_type": "video", "codec_name": "h264", "width": 640, "height": 360,
                                         "avg_frame_rate": "30/1", "r_frame_rate": "30/1"}], "format": {}})
    tools.probe_stdouts = [no_length]
    with pytest.raises(MediaError, match="no measurable duration"):
        ingest.ingest(URL)
    assert storage.find_media(storage.slug_for(URL)) is None
    tools.probe_stdouts = [probe_json()]
    assert api.study(URL).meta.duration == 42.5
    assert len(tools.commands("yt-dlp")) == 2


def test_a_note_on_an_old_study_keeps_a_newer_judgment(zing_workspace):
    old = Breakdown.from_dict({"meta": {"source_url": "talk.mp4", "platform": "file"}, "judgment": {"hook": "first"}})
    storage.save_breakdown(old, slug="talk")
    storage.save_judgment("talk", {"hook": "second", "cta": "new"})
    storage.annotate_study("talk", old, source_sha256="abc")
    stored = storage.load_breakdown("talk")
    assert stored.judgment == {"hook": "second", "cta": "new"} and stored.provenance["source_sha256"] == "abc"


def test_match_takes_a_study_record_without_a_run(tmp_path):
    from myzing.match.api import _studied
    path = tmp_path / "breakdown.json"
    path.write_text(json.dumps({"meta": {"source_url": "talk.mp4", "platform": "file"}}), encoding="utf-8")
    assert _studied({"path": str(path)}).breakdown.meta.source_url == "talk.mp4"


def test_a_site_whose_name_ends_like_another_is_not_that_site():
    assert storage._url_identity("https://m.youtube.com/watch?v=abc") == ("youtube", "abc")
    assert storage._url_identity("https://notyoutube.com/watch?v=abc") is None
    assert storage._url_identity("https://vm.tiktok.com/xyz") == ("tiktok", "xyz")
    assert storage._url_identity("https://nottiktok.com/xyz") is None
