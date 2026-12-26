"""A % in a project's folder must not change the numbered frame files FFmpeg writes and reads."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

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


@pytest.mark.usefixtures("sound_left_as_is")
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


@pytest.mark.usefixtures("sound_left_as_is")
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


def written(argv):
    """The path FFmpeg writes one picture to: the image writer expands %d unless -update makes the name literal."""
    literal = ("-update", "1") in zip(map(str, argv), map(str, argv[1:]))
    return Path(str(argv[-1]) if literal else str(argv[-1]) % 1)


@pytest.fixture
def numbered_folder(tmp_path):
    """50%done holds %d, which FFmpeg fills in even where the file name has no number."""
    d = tmp_path / "50%done" / "clip01"
    d.mkdir(parents=True)
    return d


def test_cover_frame_is_extracted_into_its_own_folder(numbered_folder, monkeypatch):
    from myzing.cover import CoverError, starter
    video = numbered_folder / "episode.mp4"
    video.write_bytes(b"video")
    seen = []
    monkeypatch.setattr(starter, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(starter, "run", lambda *a, **k: seen.append((Path(str(a[-1])), written(a))))
    with pytest.raises(CoverError, match="No frame at that time"):
        starter.new(numbered_folder / "cover", video=video, at=1)
    (asked, got), = seen
    assert got == asked


@pytest.mark.usefixtures("sound_left_as_is")
def test_pick_thumbnail_and_contact_sheet_stay_in_their_folder(numbered_folder, monkeypatch):
    from myzing.factory import pick, tools
    seen = []

    def still(*argv, **kwargs):
        seen.append(written(argv))
        Image.new("RGB", (64, 64)).save(numbered_folder / "option.pick.jpg")
    monkeypatch.setattr(pick, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(pick, "run", still)
    pick._thumb(numbered_folder / "option.mp4")
    assert seen == [numbered_folder / "option.pick.jpg"]

    def sheet(*argv, **kwargs):
        assert written(argv).parent == numbered_folder and "sheet" in written(argv).name
        raise Stop
    monkeypatch.setattr(render, "scene_data", lambda *a, **k: {"duration": 1, "shots": []})
    monkeypatch.setattr(render, "check_brief", lambda *a: None)
    monkeypatch.setattr(render, "capture", lambda *a, **k: None)
    monkeypatch.setattr(render, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(render, "run", lambda *a, **k: Path(a[-1]).write_bytes(b"video"))
    monkeypatch.setattr(tools, "run", sheet)
    with pytest.raises(Stop):
        render.render(numbered_folder)
