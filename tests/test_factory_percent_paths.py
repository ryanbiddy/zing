"""A % in a project's folder must not change the numbered frame files FFmpeg writes and reads."""
from __future__ import annotations

from pathlib import Path

import pytest

from myzing.factory import cut, export, render


class Stop(Exception):
    pass


def patterns(argv):
    """The frame patterns in an FFmpeg command, expanded for frame 1 with the printf rules FFmpeg uses."""
    return [Path(str(a) % 1) for a in argv if str(a).endswith(("%05d.jpg", "%05d.png"))]


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "100% Ünï" / "clip01"
    d.mkdir(parents=True)
    return d


def test_cut_writes_frames_inside_a_percent_folder(folder, monkeypatch):
    seen = []
    monkeypatch.setattr("myzing.layout.detector.require_model", lambda: folder / "model")
    monkeypatch.setattr(cut, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(cut, "run", lambda *a, **k: seen.extend(patterns(a)))
    monkeypatch.setattr(cut, "silences", lambda *a: [])
    monkeypatch.setattr(cut, "cams", lambda *a: {})
    cut.cut(folder, folder / "ep.mp4", [{"w": "Hello.", "s": 0, "e": 1}], 0, 1)
    assert seen == [folder / "frames" / "00001.jpg"]


def test_render_reads_captured_frames_inside_a_percent_folder(folder, monkeypatch):
    def run(*argv, **kwargs):
        assert patterns(argv) == [folder / "out" / "00001.jpg"]
        raise Stop
    monkeypatch.setattr(render, "scene_data", lambda *a, **k: {"duration": 1, "shots": []})
    monkeypatch.setattr(render, "check_brief", lambda *a: None)
    monkeypatch.setattr(render, "capture", lambda *a, **k: None)
    monkeypatch.setattr(render, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(render, "run", run)
    with pytest.raises(Stop):
        render.render(folder)


def test_export_reads_captured_layers_inside_a_percent_folder(folder, monkeypatch):
    def run(*argv, **kwargs):
        got, = patterns(argv)
        assert got.name == "00001.png" and got.parent.name == "speaker" and got.is_relative_to(folder)
        raise Stop
    monkeypatch.setattr(render, "scene_data", lambda *a, **k: {"duration": 1, "fps": 30, "W": 1080, "H": 1920})
    monkeypatch.setattr(render, "capture", lambda *a, **k: None)
    monkeypatch.setattr(export, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(export, "run", run)
    with pytest.raises(Stop):
        export.export(folder)
