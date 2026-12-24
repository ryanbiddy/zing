"""Factory results, status polling and shared project ownership at the CLI and MCP boundaries."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from myzing import mcp_server
from myzing.factory import command, jobs, pipeline, serve
from myzing.factory.tools import FactoryError


@pytest.fixture
def project(tmp_path, monkeypatch, zing_workspace):
    root = tmp_path / "project"
    pipeline._write(root / "factory.json", {**pipeline.SETTINGS, "offline": True})
    pipeline._write(root / "source.json", {"media": str(tmp_path / "episode.mp4")})
    moments = [{"start": 1, "end": 4, "hook": "Rocket"}, {"start": 5, "end": 8, "hook": "Moon"}]
    pipeline._write(root / "moments.json", {"moments": moments})
    monkeypatch.setattr(pipeline, "_moments", lambda *a, **k: moments)
    monkeypatch.setattr(pipeline.review, "build", lambda *a: None)

    def fail(*args, **kwargs):
        raise FactoryError("YuNet model missing")

    monkeypatch.setattr(pipeline, "_clip", fail)
    return root


def test_cli_all_failed_is_nonzero_and_keeps_json(project, capsys):
    code = command.run(["run", str(project)])
    out = capsys.readouterr()
    result = json.loads(out.out)
    assert result == pipeline.status(project)
    assert result["state"] == "done"
    assert result["failed"] == {"clip01": "YuNet model missing", "clip02": "YuNet model missing"}
    assert code == 1
    assert "No clips rendered. 2 clips failed. YuNet model missing" in out.err


def test_mcp_completed_run_reports_failure(project, monkeypatch):
    monkeypatch.setattr(mcp_server, "_FACTORY_JOBS", {})
    monkeypatch.setattr(mcp_server.threading.Thread, "start", lambda self: None)
    started = mcp_server.h_factory_run(str(project))
    assert started["ok"] and started["status"] == "started"
    mcp_server._FACTORY_JOBS[str(project)].run()
    result = mcp_server.h_factory_status(str(project))
    assert not result["running"]
    assert result["failed"] == pipeline.status(project)["failed"]
    assert result["ok"] is False
    assert result["error"] == "No clips rendered. 2 clips failed. YuNet model missing"


@pytest.mark.parametrize("outcome", [
    {"state": "done"},
    {"state": "waiting", "task": "scout"},
    {"state": "done", "failed": {"clip01": "Missing model"}},
])
def test_factory_finishes_during_status_read(project, monkeypatch, outcome):
    pipeline._write(project / "status.json", {"state": "running"})
    read = pipeline.status

    def finish_after_read(root):
        snapshot = read(root)
        if snapshot["state"] == "running":
            pipeline._write(root / "status.json", outcome)
        return snapshot

    monkeypatch.setattr(pipeline, "status", finish_after_read)
    result = mcp_server.h_factory_status(str(project))
    assert result["running"] is False
    assert {key: result[key] for key in outcome} == outcome
    assert result["ok"] is ("failed" not in outcome)
    if "failed" in outcome:
        assert "Missing model" in result["error"]


def test_factory_without_a_worker_still_reports_interruption(project):
    pipeline._write(project / "status.json", {"state": "running"})
    result = mcp_server.h_factory_status(str(project))
    assert result["state"] == "interrupted" and not result["running"]
    assert pipeline.status(project)["state"] == "running"


def test_cli_and_dashboard_report_a_stopped_run_as_interrupted(project, capsys):
    """A run killed mid-way must not read as running, which also keeps the dashboard's Run button disabled."""
    pipeline._write(project / "status.json", {"state": "running"})
    with jobs.claim(project):
        assert serve.Studio(project).state()["state"] == "running"
    assert serve.Studio(project).state()["state"] == "interrupted"
    assert command.run(["status", str(project)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["state"] == "interrupted" and result["running"] is False and result["hint"]


def test_cli_run_is_visible_without_an_mcp_worker(project, monkeypatch):
    from myzing.factory.judge import Judge

    def during_run(*args, **kwargs):
        status = mcp_server.h_factory_status(str(project))
        assert status["state"] == "running" and status["running"]
        assert mcp_server.h_factory_run(str(project))["status"] == "already_running"
        assert not mcp_server.h_factory_run(str(project), color_strength=.8)["ok"]
        assert not mcp_server.h_factory_run(str(project), no_sync_check=True)["ok"]
        assert "in progress" in mcp_server.h_factory_edit(str(project), "clip01", "rate")["error"]
        assert "in progress" in mcp_server.h_factory_answer(str(project), "scout", {})["error"]
        assert "in progress" in mcp_server.h_factory_clip(str(project))["error"]
        with pytest.raises(FactoryError, match="in progress"):
            pipeline.run(project, Judge(project))
        return []

    monkeypatch.setattr(pipeline, "_moments", during_run)
    assert command.run(["run", str(project)]) == 0
    assert mcp_server.h_factory_status(str(project))["state"] == "done"


def test_crashed_process_does_not_block_a_new_run(project):
    script = """
import os, sys
from pathlib import Path
from myzing.factory import jobs, pipeline

root = Path(sys.argv[1])
with jobs.claim(root):
    pipeline._write(root / "status.json", {"state": "running"})
    os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(project)], check=True, timeout=20)
    assert mcp_server.h_factory_status(str(project))["state"] == "interrupted"
    with jobs.claim(project):
        assert jobs.active(project)


@pytest.mark.parametrize("action, options", [
    ("run", ["--no-sync-check"]), ("clip", ["--start", "2", "--end", "7"]),
    ("trim", ["clip01", "--start", "2", "--end", "7"]), ("edit", ["clip01", "--hook", "Title"]),
    ("answer", ["scout"]), ("redo", ["scout"]), ("color", ["--color-exposure", "0.3"]),
])
def test_cli_refuses_changes_while_the_project_is_busy(project, capsys, action, options):
    before = {file: file.read_bytes() for file in project.glob("*.json")}
    if action == "answer":
        options = [*options, str(project / "factory.json")]
    with jobs.claim(project):
        assert command.run([action, str(project), *options]) == 2
    assert "in progress" in capsys.readouterr().err
    assert {file: file.read_bytes() for file in project.glob("*.json")} == before


def test_busy_project_still_allows_reading_color_settings(project, capsys):
    with jobs.claim(project):
        assert command.run(["color", str(project)]) == 0
    assert "color" in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("action", ["render", "attach", "rate", "copy"])
def test_busy_project_rejects_direct_clip_changes(project, capsys, action, monkeypatch):
    monkeypatch.setattr(serve.render, "render", lambda *a, **kw: pytest.fail("started a second render"))
    clip = project / "clip01"
    pipeline._write(clip / "plan.json", {"hook": "Original"})
    before = {file: file.read_bytes() for file in project.rglob("*.json")}
    studio = serve.Studio(project)
    with jobs.claim(project):
        if action in {"rate", "copy"}:
            with pytest.raises(jobs.Busy):
                if action == "rate":
                    studio.rate({"clip": clip.name, "v": "post"})
                else:
                    studio.text({"clip": clip.name, "field": "x", "text": "Replacement"})
        else:
            args = (["render", str(clip), "--4k"] if action == "render" else
                    ["scenes", "attach", str(clip), "v1", "still.jpg", "--made-with", "camera", "--kind", "own"])
            assert command.run(args) == 2
            assert "in progress" in capsys.readouterr().err
    assert {file: file.read_bytes() for file in project.rglob("*.json")} == before


@pytest.mark.parametrize("ending", [{"state": "done"}, {"state": "failed", "error": "Could not render"}])
def test_dashboard_busy_message_does_not_overwrite_active_run(project, ending):
    other = project.parent / "other"
    pipeline._write(other / "factory.json", {"offline": True})
    studio = serve.Studio(project)
    with jobs.claim(project), jobs.claim(other):
        pipeline._write(project / "status.json", {"state": "running"})
        studio.run({})
        studio.jobs.join()
        assert "could not start" in studio.state()["error"]
        assert pipeline._read(project / "status.json") == {"state": "running"}
        pipeline._write(project / "status.json", ending)
    assert studio.state().get("error") == ending.get("error")
    pipeline._write(project / "status.json", {"state": "running"})
    with jobs.claim(project):
        assert not studio.state().get("error")
    studio.close()


def test_dashboard_lock_failure_is_local_and_does_not_replace_the_result(project, monkeypatch):
    def denied(_project):
        raise OSError("lock unavailable")

    pipeline._write(project / "status.json", {"state": "done"})
    studio = serve.Studio(project)
    monkeypatch.setattr(jobs, "claim", denied)
    studio.run({})
    studio.jobs.join()
    assert studio.state()["error"] == "run: lock unavailable"
    assert not studio.state().get("error")
    assert pipeline._read(project / "status.json") == {"state": "done"}
    studio.close()


def test_dashboard_reports_its_error_before_unlocking(project, monkeypatch):
    studio = serve.Studio(project)
    write = serve._write
    held = []

    def record(path, value):
        held.append(jobs.active(project))
        write(path, value)

    def fail():
        raise FactoryError("render failed")

    monkeypatch.setattr(serve, "_write", record)
    studio.queue("clip01", fail)
    studio.jobs.join()
    assert held == [True]
    assert studio.state()["error"] == "clip01: render failed"
    assert not jobs.active(project)
    studio.close()


def test_mcp_worker_start_failure_releases_the_project(project, monkeypatch):
    def broken_start(self):
        raise RuntimeError("thread did not start")

    monkeypatch.setattr(mcp_server, "_FACTORY_JOBS", {})
    monkeypatch.setattr(mcp_server.threading.Thread, "start", broken_start)
    assert not mcp_server.h_factory_run(str(project))["ok"]
    assert not mcp_server._FACTORY_JOBS
    monkeypatch.setattr(pipeline, "_moments", lambda *args, **kwargs: [])
    assert command.run(["run", str(project)]) == 0


@pytest.mark.parametrize("writer, name", [
    (pipeline, "status.json"), (serve, "status.json"), (pipeline, "moments.json"),
])
def test_status_write_survives_a_reader_holding_the_file(project, monkeypatch, writer, name):
    status = project / name
    pipeline._write(status, {"state": "running"})
    replace = os.replace
    blocked = False

    def busy_once(source, destination):
        nonlocal blocked
        if Path(destination) == status and not blocked:
            blocked = True
            raise PermissionError("reader still has status.json open")
        return replace(source, destination)

    monkeypatch.setattr(os, "replace", busy_once)
    writer._write(status, {"state": "waiting"})
    assert blocked
    assert pipeline._read(status) == {"state": "waiting"}


@pytest.mark.parametrize("name", ["status.json", "moments.json"])
def test_persistent_status_write_error_keeps_the_previous_file(project, monkeypatch, name):
    status = project / name
    pipeline._write(status, {"state": "running"})
    before = set(project.iterdir())

    def denied(source, destination):
        raise PermissionError("read-only project")

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(PermissionError, match="read-only project"):
        pipeline._write(status, {"state": "waiting"})
    assert set(project.iterdir()) == before
    assert pipeline._read(status) == {"state": "running"}


@pytest.mark.parametrize("name", ["status.json", "moments.json"])
def test_status_read_survives_a_writer_replacing_the_file(project, monkeypatch, name):
    status = project.resolve() / name
    pipeline._write(project / "status.json", {"state": "waiting"})
    read_text = Path.read_text
    blocked = False

    def busy_once(path, *args, **kwargs):
        nonlocal blocked
        if path == status and not blocked:
            blocked = True
            raise PermissionError("writer replacing status.json")
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", busy_once)
    assert mcp_server.h_factory_status(str(project))["state"] == "waiting"
    assert blocked


@pytest.mark.parametrize("bad", ["{", "[]", "null", '"running"'])
def test_corrupt_status_is_not_a_new_factory_run(project, bad):
    (project / "status.json").write_text(bad, encoding="utf-8")
    with pytest.raises(json.JSONDecodeError if bad == "{" else ValueError):
        pipeline.status(project)
    assert not mcp_server.h_factory_status(str(project))["ok"]


@pytest.mark.parametrize("state,failed,renders", [
    ("done", {}, []),
    ("waiting", {"clip01": "failed"}, []),
    ("stopped", {"clip01": "failed"}, []),
    ("done", {"clip01": "failed"}, ["clip.mp4"]),
])
def test_empty_pending_stopped_and_partial_runs_stay_successful(project, monkeypatch, capsys, state, failed, renders):
    result = {"state": state, "failed": failed, "clips": [{"renders": renders}]}
    monkeypatch.setattr(pipeline, "run", lambda *a, **k: result)
    monkeypatch.setattr(pipeline, "status", lambda *a: result.copy())
    assert command.run(["run", str(project)]) == 0
    out = capsys.readouterr()
    assert json.loads(out.out) == result and not out.err
    assert mcp_server.h_factory_status(str(project))["ok"]
