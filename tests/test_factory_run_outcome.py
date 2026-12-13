"""A completed run with only failed clips must fail at both caller boundaries."""
import json
import os
from pathlib import Path

import pytest

from myzing import mcp_server
from myzing.factory import command, pipeline, serve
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


@pytest.mark.parametrize("writer", [pipeline, serve])
def test_status_write_survives_a_reader_holding_the_file(project, monkeypatch, writer):
    status = project / "status.json"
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


def test_persistent_status_write_error_keeps_the_previous_file(project, monkeypatch):
    status = project / "status.json"
    pipeline._write(status, {"state": "running"})
    before = set(project.iterdir())

    def denied(source, destination):
        raise PermissionError("read-only project")

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(PermissionError, match="read-only project"):
        pipeline._write(status, {"state": "waiting"})
    assert set(project.iterdir()) == before
    assert pipeline._read(status) == {"state": "running"}


def test_status_read_survives_a_writer_replacing_the_file(project, monkeypatch):
    status = project / "status.json"
    pipeline._write(status, {"state": "waiting"})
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


def test_corrupt_status_is_not_a_new_factory_run(project):
    (project / "status.json").write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        pipeline.status(project)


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
