"""A reader that opened a study keeps that study, whatever lands meanwhile.

Real storage, ingest, match checkpoints and director inventory on a real
folder. Media tools, models and rendering are fake (see test_study_generations).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import mcp_server, storage
from myzing.match import api as match_api
from myzing.schemas import Breakdown
from myzing.study import api, caption_geometry, ingest
from myzing.study.proc import MediaError
from tests.test_study_generations import URL, snapshot, source, tools  # noqa: F401 - fixtures


@pytest.fixture
def runs(tools, monkeypatch):  # noqa: F811
    """Each study writes text boxes that say which study wrote them."""
    count = []

    def read_geometry(path, duration):
        count.append(1)
        return caption_geometry.CaptionGeometry(duration, provenance={"run": len(count)})

    monkeypatch.setattr(caption_geometry, "read_geometry", read_geometry)
    shots = api.shots_mod.detect_shots
    monkeypatch.setattr(api.shots_mod, "detect_shots", lambda p, d, f, **options: shots(p, d, f))
    real, order = storage.commit_study, {}

    def commit(b, slug, markdown):
        folder = real(b, slug, markdown)
        order[storage.generation_of(b)] = len(count)
        return folder

    monkeypatch.setattr(storage, "commit_study", commit)
    return order


# -- match ---------------------------------------------------------------------

@pytest.fixture
def match_job(runs, monkeypatch, tmp_path):
    """match() with real studies and checkpoints; planning and rendering are fake."""
    from myzing.composition import Composition

    clips = tmp_path / "clips"
    clips.mkdir()
    (clips / "take.mp4").write_bytes(b"raw take")
    reference = tmp_path / "reference.mp4"
    reference.write_bytes(b"reference video")
    seen = SimpleNamespace(reports=[], planned=[], before_report=lambda video: None, out=tmp_path / "out", clips=clips)

    def plan_drafts(root, recipe, out, **options):
        seen.planned.append(options)
        plan = Path(out) / "plan-A.json"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("{}", encoding="utf-8")
        report = Path(out) / "comparison.json"
        report.write_text("{}", encoding="utf-8")
        return {"plans": {"A": str(plan)}, "comparison_path": str(report), "summary": {"shortages": []}}

    def render(plan, video, **options):
        Path(video).parent.mkdir(parents=True, exist_ok=True)
        Path(video).write_bytes(b"rendered draft")
        return SimpleNamespace(audio_measurements=None, warnings=[])

    def color(video, plan):
        seen.before_report(video)
        return {}

    def report(recipe, b, geometry, *args, **kwargs):
        seen.reports.append((storage.generation_of(b), geometry["provenance"]["run"]))
        return {"dimensions": {}, "music": None, "audio_measurements": None, "warnings": []}

    monkeypatch.setattr("myzing.match.preflight.check", lambda *a, **k: {"problems": [], "warnings": []})
    monkeypatch.setattr(match_api, "capabilities", lambda: {"fonts": False, "color": True, "audio": False, "layout": False})
    monkeypatch.setattr("myzing.director.api.plan_drafts", plan_drafts)
    monkeypatch.setattr(match_api, "_load_plan", lambda path, root: Composition())
    monkeypatch.setattr(match_api, "_save_plan", lambda path, plan, root: None)
    monkeypatch.setattr(match_api, "_prepare_plan", lambda source, *a: {
        "path": str(source), "outputs": [str(source)], "warnings": []})
    monkeypatch.setattr("myzing.render.composition.render_composition", render)
    monkeypatch.setattr(match_api.evidence, "decode", lambda video, plan: {"duration": 1.0})
    monkeypatch.setattr(match_api.evidence, "report", report)
    monkeypatch.setattr(match_api, "_inspect", lambda *a: {"outputs": [], "inspection": None, "warnings": []})
    monkeypatch.setattr("myzing.match.picture.measure_output_color", color)
    monkeypatch.setattr("myzing.match.skin.measure_plan", lambda plan: None)
    seen.run = lambda **options: match_api.match(str(reference), str(clips), str(seen.out), **{"answers": {}, **options})
    return seen


def test_match_report_pairs_the_shots_and_text_boxes_of_one_study(match_job, runs):
    def studied_again(video):
        api.study(str(video), workspace=match_job.out / "verification", caption_geometry=True)

    match_job.before_report = studied_again
    result = match_job.run()
    assert result["status"] != "failed" and match_job.reports, result.get("error") or result["failures"]
    generation, boxes = match_job.reports[0]
    assert runs[generation] == boxes


def test_match_finishes_when_its_reference_is_studied_again(match_job, runs, monkeypatch):
    real, restudied = match_api._study, []

    def study_then_another_lands(path, workspace, **options):
        studied = real(path, workspace, **options)
        if not restudied:
            restudied.append(1)
            api.study(str(path), workspace=workspace, caption_geometry=True)
        return studied

    monkeypatch.setattr(match_api, "_study", study_then_another_lands)
    first = match_job.run()
    resumed = match_job.run(resume=True, answers=None)
    assert "error" not in resumed, resumed["error"]
    assert "error" not in first, first["error"]


def test_match_planning_uses_the_studies_match_measured(match_job, runs, monkeypatch):
    match_job.run()
    pinned = match_job.planned[0]["study_runs"]
    assert pinned and all(generation in runs for generation in pinned.values())


def test_planning_opens_the_run_it_was_given(match_job, runs):
    from myzing.director.inventory import inventory

    match_job.run()
    pinned = match_job.planned[0]["study_runs"]
    (slug, run), = pinned.items()
    take = match_job.clips / "take.mp4"
    api.study(str(take), workspace=match_job.out, caption_geometry=True)
    storage.write_status_at(match_job.out / "breakdowns" / slug, state="running")  # and a third is on its way

    def boxes(**options):
        (clip,), _ = inventory(match_job.out, **options)
        return clip.status, clip.text_geometry and clip.text_geometry["provenance"]["run"]

    assert boxes(study_runs=pinned) == ("ready", runs[run])
    assert boxes()[0] != "ready"
    storage.write_status_at(match_job.out / "breakdowns" / slug, state="done")
    assert boxes() == ("ready", max(runs.values()))


def test_resume_studies_again_when_a_study_was_deleted(match_job, runs):
    match_job.run()
    for record in match_job.out.glob("reference/breakdowns/*/breakdown.json"):
        record.unlink()
    resumed = match_job.run(resume=True, answers=None)
    assert "error" not in resumed and "reference-study" not in resumed["reused_steps"]


# -- readers outside match -------------------------------------------------------

def test_text_boxes_of_a_failed_run_are_not_paired_with_an_older_record(runs, source, tmp_path, monkeypatch):  # noqa: F811
    """playbook measure: a cached record from before run folders."""
    from myzing.playbook import measure

    work = tmp_path / "working" / "one"
    failed = work / "breakdowns" / "x" / "gen" / "0badf00d"
    failed.mkdir(parents=True)
    (failed / "caption-geometry.json").write_text(json.dumps({"run": "failed"}), encoding="utf-8")
    old = Breakdown.from_dict({"meta": {"source_url": "a.mp4", "platform": "file", "duration": 1.0}})
    (tmp_path / "measured").mkdir()
    (tmp_path / "measured" / "one.json").write_text(old.to_json(), encoding="utf-8")
    monkeypatch.setattr(measure, "library", lambda root: {"entries": [{"id": "one", "url": "https://example.test/a"}]})
    monkeypatch.setattr(measure, "warn_channels", lambda data: None)
    seen = []
    monkeypatch.setattr(measure, "extract", lambda b, geometry: seen.append(geometry) or {})
    measure.measure(tmp_path)
    assert seen == [None]

    own = work / "breakdowns" / "x" / "caption-geometry.json"
    own.write_text(json.dumps({"run": "own"}), encoding="utf-8")
    measure.measure(tmp_path)
    assert seen[1] == {"run": "own"}


def test_a_video_replaced_by_one_of_the_same_size_is_not_served(tools, source):  # noqa: F811
    api.study(str(source))
    slug = storage.slug_for(str(source))
    video = storage.find_media(slug)
    other = video.with_suffix(".tmp")
    other.write_bytes(b"x" * video.stat().st_size)
    os.replace(other, video)
    assert storage.study_media(slug, storage.load_breakdown(slug)) is None
    assert not mcp_server.h_get_frames(slug, [0.0])["ok"]


def test_a_moved_library_still_finds_its_videos(tools, source):  # noqa: F811
    api.study(str(source))
    slug = storage.slug_for(str(source))
    video = storage.find_media(slug)
    os.utime(video, ns=(1, 1))  # copying a library can change file dates
    assert storage.study_media(slug, storage.load_breakdown(slug)) == video


def test_a_reader_waits_for_a_locked_record(tools, source, monkeypatch):  # noqa: F811
    api.study(str(source))
    slug = storage.slug_for(str(source))
    clock, real = [0.0], Path.read_bytes
    monkeypatch.setattr(storage.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(storage.time, "monotonic", lambda: clock[0])

    def held_for_a_second(path):
        if path.name == "breakdown.json" and clock[0] < 1:
            raise PermissionError("in use by another process")
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", held_for_a_second)
    assert storage.load_breakdown(slug).shots

    clock[0] = -1e9
    with pytest.raises(PermissionError):  # and gives up in the end
        storage.load_breakdown(slug)


# -- the snapshot itself -----------------------------------------------------------

def test_a_replaced_study_opens_by_its_run(runs, source):  # noqa: F811
    first = api.study(str(source), caption_geometry=True)
    slug = storage.slug_for(str(source))
    storage.annotate_study(slug, first, note="kept")
    run = storage.generation_of(first)
    opened = storage.open_study(slug)
    second = storage.generation_of(api.study(str(source), caption_geometry=True))

    again = storage.open_study(slug, run)
    assert again.breakdown.to_dict() == opened.breakdown.to_dict()
    assert again.breakdown.provenance["note"] == "kept"
    assert again.media == opened.media and again.media.is_file()
    assert again.geometry == opened.geometry and again.geometry.is_file()
    assert storage.open_study(slug).generation == storage.open_study(slug, second).generation == second


def test_a_run_that_was_never_a_study_is_replaced_not_guessed(runs, source):  # noqa: F811
    api.study(str(source))
    slug = storage.slug_for(str(source))
    storage.new_generation(slug)
    with pytest.raises(storage.StudyReplaced):
        storage.open_study(slug, "0badf00d")


def test_a_run_folder_that_cannot_keep_the_old_record_keeps_the_study(runs, source, monkeypatch):  # noqa: F811
    first = api.study(str(source))
    slug = storage.slug_for(str(source))
    before = (storage.breakdown_dir(slug) / "breakdown.json").read_bytes()
    real = os.replace

    def full_disk(src, dest):
        if Path(dest).parent.name == storage.generation_of(first):
            raise OSError("no space left on device")
        return real(src, dest)

    monkeypatch.setattr(os, "replace", full_disk)
    with pytest.raises(OSError, match="no space"):
        api.study(str(source))
    assert (storage.breakdown_dir(slug) / "breakdown.json").read_bytes() == before


def test_moments_reads_the_study_it_matched(runs, source, monkeypatch):  # noqa: F811
    from myzing.director import moments

    first = api.study(str(source))
    slug = storage.slug_for(str(source))
    real = storage.read_status_at

    def studied_again(folder, **options):
        monkeypatch.setattr(storage, "read_status_at", real)
        monkeypatch.setattr(api.transcribe_mod, "transcribe", lambda *a, **k: api.transcribe_mod.TranscribeResult())
        api.study(str(source))
        return real(folder, **options)

    monkeypatch.setattr(storage, "read_status_at", studied_again)
    assert [w.text for w in moments.load_clip(slug).words] == [w.text for w in first.words] == ["hi"]


# -- nothing is added to a finished study ------------------------------------------

def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def add_ons(monkeypatch):
    """The three measurements that run on a study after it is finished."""
    from myzing import thumbs
    from myzing.audio.models import AudioMap, Loudness, Tempo
    from myzing.study import font_match

    monkeypatch.setattr("myzing.audio.api.analyze", lambda media, *, breakdown, tags: AudioMap(
        str(media), breakdown.meta.duration, 48000, 600, False, Tempo(), [], [], [], Loudness(None, None, None)))
    monkeypatch.setattr(font_match, "match_geometry", lambda media, geometry: font_match.FontCandidates(
        provenance={"boxes": geometry.provenance["run"]}))
    monkeypatch.setattr(thumbs.shutil, "which", lambda name: name)
    monkeypatch.setattr(thumbs, "_hook_evidence", lambda b: None)
    monkeypatch.setattr(thumbs, "craft_thumbnail_prompts", lambda b, candidates: [])
    monkeypatch.setattr(thumbs, "select_thumbnail_candidates", lambda *a: [
        {"selector": "contrast", "timestamp": 1.0, "perceptual_hash": 1}])
    monkeypatch.setattr(thumbs, "_extract_source_frame",
                        lambda media, t, target, ffmpeg: target.write_bytes(media.parent.name.encode()))

    def run(slug):
        opened = storage.open_study(slug)
        studied = {"path": str(opened.path), "generation": opened.generation, "media": str(opened.media)}
        audio = match_api._audio(studied, True)
        fonts, _ = font_match.match_study(slug)
        images = thumbs.generate_thumbnails(slug)
        return SimpleNamespace(audio=Path(audio["path"]), fonts=fonts, manifest=Path(images["manifest_path"]),
                               image=Path(images["candidates"][0]["frame_path"]),
                               portable=opened.folder / images["candidates"][0]["frame"])

    return run


def test_later_measurements_leave_the_study_as_it_was(runs, source, add_ons):  # noqa: F811
    from myzing.director.inventory import audio_map_path

    first = api.study(str(source), caption_geometry=True)
    slug = storage.slug_for(str(source))
    folder = storage.breakdown_dir(slug)
    before = _files(folder)

    added = add_ons(slug)
    now = _files(folder)
    assert {name: now[name] for name in before} == before
    extra = set(now) - set(before)
    run = storage.generation_of(first)
    assert extra and all(name.startswith(f"derived/{run}/") for name in extra)
    assert json.loads(added.fonts.read_text(encoding="utf-8"))["font_candidates"]["provenance"] == {"boxes": 1}
    assert added.portable.read_bytes() == added.image.read_bytes() == run.encode()
    opened, warnings = storage.open_study(slug), []
    assert audio_map_path(opened, warnings) == added.audio and not warnings
    source_name = json.loads(added.audio.read_text(encoding="utf-8"))["source"]
    assert not Path(source_name).is_absolute() and (added.audio.parent / source_name).samefile(opened.media)

    api.study(str(source), caption_geometry=True)  # a newer study, and its own add-ons
    kept = _files(folder / "derived" / run)
    again = add_ons(slug)
    assert again.image != added.image and again.fonts != added.fonts and again.audio != added.audio
    assert _files(folder / "derived" / run) == kept
    assert audio_map_path(opened, warnings) == added.audio  # work on the first run still has its map
    assert audio_map_path(storage.open_study(slug), warnings) == again.audio


def test_later_measurements_leave_an_old_layout_study_as_it_was(tools, add_ons):  # noqa: F811
    storage.media_target("old", "mp4").write_bytes(b"old video")
    folder = storage.save_breakdown(Breakdown.from_dict(
        {"meta": {"source_url": "old.mp4", "platform": "file", "media_path": "media.mp4", "duration": 9}}), slug="old")
    caption_geometry.CaptionGeometry(9, provenance={"run": 0}).write(folder)
    before = _files(folder)
    add_ons("old")
    now = _files(folder)
    assert {name: now[name] for name in before} == before
    assert all(name.startswith("derived/legacy/") for name in set(now) - set(before))


# -- only a video that plays and is on disk becomes a study --------------------------

@pytest.mark.parametrize("plays", [lambda at: at < 1, lambda at: at > 1], ids=["only the start", "only the end"])
def test_a_first_download_that_does_not_play_is_refused_and_fetched_again(tools, plays):  # noqa: F811
    slug = storage.slug_for(URL)
    tools.frames = plays
    with pytest.raises(MediaError, match="no picture"):
        api.study(URL)
    assert not (storage.breakdown_dir(slug) / "breakdown.json").exists()
    assert storage.find_media(slug) is None

    tools.frames = lambda at: True
    assert api.study(URL).meta.duration == 42.5
    assert len(tools.commands("yt-dlp")) == 2


@pytest.mark.parametrize("bad", [{"duration": "0"}, {"width": 0}])
def test_a_video_without_length_or_size_never_becomes_a_study(tools, source, bad):  # noqa: F811
    from tests.test_study_ingest import probe_json

    tools.probe_stdouts = [probe_json(**bad)]
    with pytest.raises(MediaError, match="no measurable|no picture size"):
        api.study(str(source))
    assert not list(storage.breakdowns_root().glob("*/breakdown.json"))


def test_length_and_size_are_checked_again_before_saving(tools, source, monkeypatch):  # noqa: F811
    from tests.test_study_ingest import probe_json

    slug = storage.slug_for(str(source))
    api.study(str(source))
    before = snapshot(slug)
    monkeypatch.setattr(ingest, "_check_plays", lambda *a: None)
    tools.probe_stdouts = [probe_json(width=0)]
    with pytest.raises(ValueError, match="no measurable length"):
        api.study(str(source))
    assert snapshot(slug) == before


def test_a_saved_copy_that_stopped_playing_is_downloaded_again(tools):  # noqa: F811
    old = storage.media_target(storage.slug_for(URL), "mp4")  # left by an older Zing whose study failed
    old.write_bytes(b"half a video")
    tools.frames = lambda at, media: media != old
    b = api.study(URL)
    assert b.provenance["study_media"]["acquisition"] == "download"
    assert any("does not play" in w for w in b.warnings)
    assert old.read_bytes() == b"half a video"


def test_a_kept_copy_with_a_broken_end_falls_back_to_the_download(tools, tmp_path):  # noqa: F811
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"kept but cut short")
    tools.frames = lambda at, media: at < 1 or media.read_bytes() != kept.read_bytes()
    b = api.study(URL, kept_media=kept)
    assert b.provenance["study_media"]["acquisition"] == "download"


@pytest.mark.parametrize("where", ["media.mp4", "breakdown.md"])
@pytest.mark.parametrize("first", [True, False])
def test_a_disk_that_cannot_keep_the_files_stops_the_study(tools, tmp_path, monkeypatch, where, first):  # noqa: F811
    import errno

    slug = storage.slug_for(URL)
    before = None if first else (api.study(URL), snapshot(slug))[1]
    kept = tmp_path / "kept.mp4"
    kept.write_bytes(b"another copy")
    real = os.fsync

    def failing(handle):
        if any(p.name == where and os.path.samestat(os.fstat(handle), p.stat())
               for p in storage.breakdown_dir(slug).glob("gen/*/*") if p.is_file()):
            raise OSError(errno.EIO, "input/output error")
        return real(handle)

    monkeypatch.setattr(os, "fsync", failing)
    with pytest.raises(OSError, match="input/output error"):
        api.study(URL, kept_media=kept)
    if first:
        assert not (storage.breakdown_dir(slug) / "breakdown.json").exists()
        assert where != "media.mp4" or storage.find_media(slug) is None
    else:
        assert snapshot(slug) == before


def test_a_read_only_source_can_be_studied(tools, source):  # noqa: F811
    source.chmod(0o444)
    try:
        api.study(str(source))
    finally:
        source.chmod(0o644)
    assert storage.find_media(storage.slug_for(str(source))) is not None


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg not installed")
def test_real_files_that_do_and_do_not_play(tmp_path):
    def make(name, *args):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(tmp_path / name)], check=True)
        return tmp_path / name

    def test_card(seconds, rate="30"):
        return "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate={rate}:duration={seconds}"

    h264 = "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "30"
    tone = "-f", "lavfi", "-i", "sine=duration=9"
    good = make("good.mp4", *test_card(6), *h264, "-movflags", "+faststart")
    plays = [good,
             make("one-frame.mp4", *test_card(1), *h264, "-frames:v", "1"),
             make("a-frame-every-five-seconds.mp4", *test_card(20, "1/5"), *h264),
             make("longer-sound.mkv", *test_card(3), *tone, *h264, "-c:a", "aac")]
    data = good.read_bytes()
    broken = {"cut-short.mp4": data[:len(data) * 2 // 3], "blank-end.mp4": data[:len(data) // 2].ljust(len(data), b"\0"),
              "blank.mp4": data[:data.index(b"mdat") + 4].ljust(len(data), b"\0")}

    for path in plays:
        assert ingest._why_unplayable(path) is None, path.name
    for name, content in broken.items():
        (tmp_path / name).write_bytes(content)
        assert "no picture" in ingest._why_unplayable(tmp_path / name), name


# -- what one MCP call hands to the next ---------------------------------------------

def another_ending(source: Path) -> None:
    """Another video that lands in the same study: same name, size and first megabyte."""
    data = source.read_bytes()
    source.write_bytes(data[:-4] + b"END!")


def old_layout(source: Path) -> str:
    """A study from before run folders: its video and stills sit beside the record."""
    slug = storage.slug_for(str(source))
    storage.media_target(slug, "mp4").write_bytes(source.read_bytes())
    storage.save_breakdown(Breakdown.from_dict({
        "meta": {"source_url": str(source), "platform": "file", "media_path": "media.mp4", "duration": 9},
        "shots": [{"index": 0, "start": 0, "end": 9, "keyframe": "frames/shot_000.jpg"}]}), slug=slug)
    (storage.breakdown_dir(slug) / "frames").mkdir()
    return slug


@pytest.fixture
def stills(monkeypatch):
    monkeypatch.setattr(mcp_server.shutil, "which", lambda name: name)
    monkeypatch.setattr(mcp_server, "_extract_frame_jpeg", lambda media, at: media.read_bytes()[-8:])


def test_get_frames_says_when_the_study_it_was_asked_about_was_replaced(tools, source, stills):  # noqa: F811
    slug = storage.slug_for(str(source))
    api.study(str(source))
    first = mcp_server.h_get_breakdown(slug)
    assert mcp_server.h_get_frames(slug, [1.0], first["generation"])["frames"][0]["jpeg"]

    another_ending(source)
    api.study(str(source))
    second = mcp_server.h_get_breakdown(slug)
    refused = mcp_server.h_get_frames(slug, [1.0], first["generation"])
    assert not refused["ok"] and refused["study_replaced"] and "frames" not in refused
    assert refused["generation"] == second["generation"] != first["generation"]
    assert "get_breakdown again" in refused["error"]
    for generation in ((), (second["generation"],)):  # and the old call still works
        served = mcp_server.h_get_frames(slug, [1.0], *generation)
        assert served["ok"] and served["generation"] == second["generation"]


@pytest.mark.parametrize("old", [False, True])
def test_get_breakdown_names_the_frames_folder_and_keeps_dir(tools, source, old):  # noqa: F811
    slug = old_layout(source) if old else storage.slug_for(str(source))
    if not old:
        api.study(str(source))
    (Path(mcp_server.h_get_breakdown(slug)["dir"]) / "frames" / "hook_001.jpg").write_bytes(b"still")
    for detail in ("full", "summary"):
        answer = mcp_server.h_get_breakdown(slug, detail)
        frames = Path(answer["frames_dir"])
        assert frames == Path(answer["dir"]) / "frames" and answer["hook_frames"] == ["hook_001.jpg"]
        assert (frames / answer["hook_frames"][0]).is_file()
        assert answer["generation"] == storage.open_study(slug).generation
    shot = mcp_server.h_get_breakdown(slug)["breakdown"]["shots"][0]
    assert (Path(answer["dir"]) / shot["keyframe"]).parent == frames


@pytest.mark.parametrize("same_video", [True, False])
def test_notes_survive_a_second_study_and_say_which_run_they_are_about(tools, source, same_video):  # noqa: F811
    slug = storage.slug_for(str(source))
    first = api.study(str(source))
    run = storage.generation_of(first)
    note, receipt = {"title": "Ice, explained", "project_name": "p"}, {"event_id": "e", "state": "accepted"}
    storage.annotate_study(slug, first, project_reference=note, engagement=receipt)
    if not same_video:
        another_ending(source)
    for _ in range(2):  # a third study still names the run the notes came from
        api.study(str(source))
        found = storage.load_breakdown(slug).provenance
        if same_video:
            assert found["project_reference"] == note and found["engagement"] == receipt
            assert found["note_origin"] == {"project_reference": run, "engagement": run}
            assert "note_history" not in found
        else:
            assert not {"project_reference", "engagement", "note_origin"} & set(found)
            assert found["note_history"] == [{"generation": run, "project_reference": note},
                                             {"generation": run, "engagement": receipt}]


def test_a_new_note_replaces_the_carried_one_and_its_origin(tools, source):  # noqa: F811
    slug = storage.slug_for(str(source))
    storage.annotate_study(slug, api.study(str(source)), project_reference={"title": "old"}, engagement={"state": "spooled"})
    second = api.study(str(source))
    storage.annotate_study(slug, second, project_reference={"title": "new"})
    found = storage.load_breakdown(slug).provenance
    assert found["project_reference"] == {"title": "new"} and list(found["note_origin"]) == ["engagement"]


def test_a_project_note_on_an_old_layout_study_is_kept_when_the_file_is_the_same(tools, source):  # noqa: F811
    slug = old_layout(source)
    note = {"title": "Ice, explained", "sha256": storage._sha256(source)}
    b = storage.load_breakdown(slug)
    storage.annotate_study(slug, b, project_reference=note)
    api.study(str(source))
    found = storage.load_breakdown(slug).provenance
    assert found["project_reference"] == note and found["note_origin"] == {"project_reference": "legacy"}


def test_direction_is_written_before_anyone_else_can_change_the_judgment(tools, source, monkeypatch):  # noqa: F811
    from myzing import direction

    slug = storage.slug_for(str(source))
    api.study(str(source))
    monkeypatch.setattr(storage, "LOCK_WAIT_S", 0.0)
    held = []

    def render(direct, slug):
        try:
            with storage.record_lock(slug):
                held.append(False)
        except storage.StudyBusy:
            held.append(True)
        return f"# {direct['headline']}\n"

    monkeypatch.setattr(direction, "render_direction", render)
    monkeypatch.setattr(mcp_server, "load_prompt", lambda section: None)
    receipt = mcp_server.h_save_judgment(slug, {"headline": "Film the ice"}, section="direct")
    assert held == [True]
    assert Path(receipt["direction_md"]).read_text(encoding="utf-8") == "# Film the ice\n"
    assert storage.load_breakdown(slug).judgment["direct"]["headline"] == "Film the ice"


def test_disk_report_counts_stills_and_later_measurements_of_replaced_studies(tools, source):  # noqa: F811
    slug = storage.slug_for(str(source))
    api.study(str(source))
    first = storage.open_study(slug)
    first.derived.mkdir(parents=True)
    (first.derived / "audio-map.json").write_bytes(b"x" * 1000)
    assert storage.retained_runs() == (0, 0)
    api.study(str(source))
    own = sum(p.stat().st_size for p in first.run_folder.rglob("*") if p.is_file() and p.stem != "media")
    assert (first.run_folder / "frames").is_dir()
    assert storage.retained_runs() == (1, own + 1000)
