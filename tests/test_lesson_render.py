"""Real geometry and MP4 checks use the same optional fixture as story capture."""

import json
import shutil

import pytest

from myzing.factory import tools
from myzing.lesson import render, voice
from test_factory_brand_kit import browser_tools  # noqa: F401 (pytest fixture)
from test_lesson import save, setup_files, skit, line_files


pytestmark = pytest.mark.usefixtures("browser_tools")


@pytest.fixture
def spoken(tmp_path):
    _, lesson = setup_files(tmp_path, skit())
    voice.generate(tmp_path, lines_dir=line_files(tmp_path, lesson, 5))
    return lesson


def test_tight_catches_measured_geometry(tmp_path, spoken):
    result = render.tight(tmp_path, sheet=True)
    assert result["moments"] == 2 and result["problems"] == []
    assert (tmp_path / "tight-sheet.jpg").stat().st_size > 1000
    spoken["stage"] = """
      <g id="scShop" data-o="1" data-fit="off">
        <g id="tile"><rect id="cart" x="5" y="1610" width="60" height="90" fill="#002C9B"/>
        <text id="tiny" x="15" y="1655" font-size="24">LONG LABEL</text></g>
        <g id="other"><rect x="35" y="1620" width="75" height="80" fill="#FFD23F"/>
        <text x="15" y="1656" font-size="24">MORE TEXT</text></g>
        <g id="sizes" data-o="0">
          <path stroke-width="2"/><path stroke-width="3"/><path stroke-width="4"/><path stroke-width="5"/>
          <text font-size="14"/><text font-size="18"/><text font-size="30"/><text font-size="44"/><text font-size="56"/>
        </g>
      </g>"""
    save(tmp_path, "lesson", spoken)
    issues = render.tight(tmp_path)["problems"]
    assert {i["rule"] for i in issues} >= {
        "edge",
        "captions",
        "small",
        "spill",
        "clash",
        "overlap",
        "fill",
        "centre",
        "scale",
    }
    assert all(i["moment"] and i["element"] and i["measured"] is not None for i in issues)
    assert any(i["rule"] == "small" and i["element"] == "tiny" and i["measured"] == 24 for i in issues)
    assert not (tmp_path / "lesson.mp4").exists()


def test_real_lesson_build(tmp_path, spoken):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg not installed")
    from myzing.lesson import jobs

    result = jobs.build(tmp_path, lines_dir=tmp_path / "lines", sheet=True)
    assert result["moments"] == 2
    assert result["problems"] == []
    probe = tools.run(
        tools.ffprobe(),
        "-v",
        "error",
        "-show_streams",
        "-of",
        "json",
        result["rendered"],
        capture_output=True,
        text=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    video = next(s for s in streams if s["codec_type"] == "video")
    assert video["width"] == 1080 and video["height"] == 1920
    assert any(s["codec_type"] == "audio" for s in streams)
    receipt = json.loads((tmp_path / "lesson-receipt.json").read_text(encoding="utf-8"))
    assert receipt["voice"]["synthetic"] and receipt["sources"]
    assert jobs.status(tmp_path)["state"] == "done"


def test_tight_detects_missing_topic_and_empty_stage(tmp_path, spoken):
    from myzing.lesson import data_path
    from myzing.story.render import capture

    data = render._payload(tmp_path, None)
    page = data_path("lesson.html").read_text(encoding="utf-8")
    scene = tmp_path / "hidden.html"
    scene.write_text(
        page.replace(
            "  const eo = ",
            '  $("topic").style.display = "none"; $("world").style.display="none";\n  const eo = ',
        ),
        encoding="utf-8",
    )
    report = capture(data, tmp_path, tmp_path / "frames", scene=scene, measure=True)
    assert {item["rule"] for item in report["problems"]} == {"topic", "fill"}
    assert all(item["measured"] == 0 for item in report["problems"])
