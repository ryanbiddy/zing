"""A reader that opened a study keeps that study, whatever lands meanwhile.

Real storage, ingest, match checkpoints and director inventory on a real
folder. Media tools, models and rendering are fake (see test_study_generations).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import mcp_server, storage
from myzing.match import api as match_api
from myzing.schemas import Breakdown
from myzing.study import api, caption_geometry
from tests.test_study_generations import source, tools  # noqa: F401 - fixtures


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
