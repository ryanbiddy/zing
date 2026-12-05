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
    assert result["moments"] == 4 and result["problems"] == []  # two line ends and two settled pulses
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
    assert result["moments"] == 4  # two line ends and two settled pulses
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


def test_tight_measures_the_caption_band(tmp_path, spoken):
    spoken["beats"][-1]["lines"][0]["text"] = "MMMMMMMMMMMMMMMMMMMM."
    save(tmp_path, "lesson", spoken)
    voice.generate(tmp_path, lines_dir=tmp_path / "lines")
    issues = render.tight(tmp_path)["problems"]
    assert any(i["rule"] == "edge" and i["element"] == "cap" for i in issues), issues


BAD = '<g id="scBad" data-o="0" data-fit="off"><rect id="bad" x="0" y="0" width="400" height="400" fill="#E4472B"/></g>'


def test_tight_samples_after_the_last_line(tmp_path, spoken):
    spoken["stage"] += BAD
    spoken["beats"][-1]["lines"][0]["ops"].append({"at": "end", "do": "show", "el": "scBad"})
    save(tmp_path, "lesson", spoken)
    result = render.tight(tmp_path, sheet=True)
    assert any(i["rule"] == "edge" and i["element"] == "bad" for i in result["problems"]), result
    assert result["moments"] > 2


def test_tight_samples_a_change_the_next_line_hides(tmp_path, spoken):
    spoken["stage"] += BAD
    spoken["beats"][0]["lines"][0]["ops"].append({"at": "end", "do": "show", "el": "scBad"})
    spoken["beats"][-1]["lines"][0]["ops"].append({"at": 0, "do": "hide", "el": "scBad"})
    save(tmp_path, "lesson", spoken)
    issues = render.tight(tmp_path)["problems"]
    assert any(i["rule"] == "edge" and i["element"] == "bad" for i in issues), issues


def test_tight_measures_a_scene_swap_once_it_lands(tmp_path, spoken):
    spoken["stage"] += '<g id="scNext" data-o="0"><rect id="next" x="60" y="310" width="960" height="1230" fill="#17A35B"/></g>'
    spoken["beats"][-1]["lines"][0]["ops"] = [
        {"at": 0, "do": "hide", "el": "scShop", "dur": 0.15},
        {"at": 0, "delay": 0.15, "do": "fade", "el": "scNext", "dur": 0.2},
    ]
    save(tmp_path, "lesson", spoken)
    result = render.tight(tmp_path)
    assert result["problems"] == [] and result["moments"] == 4


@pytest.mark.parametrize("human", [False, True])
def test_end_card_keeps_ai_credit_without_human_flag(tmp_path, spoken, human):
    from myzing.lesson import data_path
    from myzing.story.render import capture

    if human:
        voice.generate(tmp_path, lines_dir=tmp_path / "lines", human=True)
    else:
        timings = json.loads((tmp_path / "timings.json").read_text(encoding="utf-8"))
        save(tmp_path, "timings", {**timings, "synthetic": False})
    data = render._payload(tmp_path, None)
    page = data_path("lesson.html").read_text(encoding="utf-8")
    scene = tmp_path / "credit.html"
    scene.write_text(
        page.replace(
            "  const eo = ",
            '  if (!$("endcard").textContent.includes("Narration is an AI voice.")) $("topic").style.display = "none";\n'
            "  const eo = ",
        ),
        encoding="utf-8",
    )
    report = capture(data, tmp_path, tmp_path / "frames", scene=scene, measure=True)
    assert any(item["rule"] == "topic" for item in report["problems"]) is human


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
