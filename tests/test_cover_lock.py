"""Saving a cover set is exclusive, but a killed render must not block the next one."""
import json
import subprocess
import sys

import pytest

from myzing.cover import render
from myzing.match.process import run_lock
from test_cover_contract import spec_at


@pytest.fixture
def capture(tmp_path, monkeypatch):
    """The capture step without Node or a browser."""
    spec_at(tmp_path)

    def run(node, script, page, job, output, **options):
        for name in ("plate-square.jpg", "sheet.jpg"):
            (output / name).write_bytes(b"image")
        row = {"file": "plate-square.jpg", "layout": {"boxes": []}}
        return subprocess.CompletedProcess([], 0, json.dumps({"files": [row]}), "")
    monkeypatch.setattr(render, "node_sidecar", lambda: ("node", tmp_path))
    monkeypatch.setattr(render, "run", run)
    return tmp_path


def test_render_works_after_an_earlier_one_was_killed_while_saving(capture):
    script = """
import os, subprocess, sys
from pathlib import Path
from myzing.cover import render
def run(node, script, page, job, output, **options):
    (output / "sheet.jpg").write_bytes(b"image")
    row = '{"files": [{"file": "sheet.jpg", "layout": {"boxes": []}}]}'
    return subprocess.CompletedProcess([], 0, row, "")
render.node_sidecar, render.run = lambda: ("node", "."), run
render._publish = lambda *args: os._exit(9)
render.render(Path(sys.argv[1]), style="plate", size="square")
"""
    assert subprocess.run([sys.executable, "-c", script, str(capture)], timeout=60).returncode == 9
    result = render.render(capture, style="plate", size="square")
    assert [open(file, "rb").read() for file in result["files"]] == [b"image"]


def test_two_renders_do_not_save_at_once(capture):
    with run_lock(capture, folder=".cover-job"), pytest.raises(ValueError, match="Another cover render"):
        render.render(capture, style="plate", size="square")
    assert not (capture / "out").exists()
