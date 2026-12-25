"""A clip says where it is from on screen, with or without a short tag."""
from __future__ import annotations

import json
import re

import pytest

from myzing.factory import pipeline, render
from test_factory_caption_craft import words
from test_factory_caption_faces import data
from test_factory_looks import scene

NAME = "NASA, Houston We Have a Podcast, Ep. 136"


def texts(markup):
    return " ".join(re.findall(r"<text[^>]*>([^<]*)<", markup))


@pytest.mark.parametrize("source,label", [
    ({"media": "/a/ep136.mp4", "name": NAME, "tag": ""}, {"sourceTag": "", "sourceName": NAME}),
    ({"media": "/a/ep136.mp4", "name": NAME, "tag": "@NASA"}, {"sourceTag": "@NASA"}),
    ({"media": "/a/ep136.mp4", "name": "ep136", "tag": ""}, {"sourceTag": ""}),         # only a file name: say nothing
    ({"media": "C:\\a\\ep136.mp4", "name": "ep136"}, {"sourceTag": ""}),
    (None, {"sourceTag": ""}),
])
def test_scene_data_names_the_source(tmp_path, source, label):
    d = tmp_path / "clip01"
    pipeline._write(d / "words.json", {"words": words("We fly home."), "duration": 2})
    pipeline._write(d / "cams.json", {"size": [1280, 720], "frames": 60, "cams": [
        {"from": 0, "to": 2, "mode": "face", "cx": .5, "cy": .4, "fh": .3}]})
    pipeline._write(d / "plan.json", {"hook": "A flight", "shots": [{"from": 0, "layout": "solo"}], "visuals": {}})
    if source:
        pipeline._write(tmp_path / "source.json", source)
    got = render.scene_data(d, "9x16", "desk", parallax=False, front=False, sharpen=False)
    assert {k: v for k, v in got.items() if k in ("sourceTag", "sourceName")} == label


@pytest.mark.parametrize("shape", ["9x16", "1x1", "16x9"])
@pytest.mark.parametrize("look", ["desk", "pop", "story", "editorial", "newsroom"])
@pytest.mark.parametrize("name", [NAME, "Lex Fridman Podcast #400: a very long episode name that keeps going on, with three guests"])
def test_end_card_names_the_episode_without_a_tag(look, shape, name):
    value = data(shape=shape, theme=render.theme(look), sourceName=name,
                 shots=[{"from": 0, "to": 3, "layout": "graphic", "graphic": {"kind": "endcard", "name": "A guest"}}])
    got = scene(value, "await window.seek(1); console.log(JSON.stringify([$('gfxIn').innerHTML, SW, SH9]));")
    assert name in texts(got[0]) and "full episode" in texts(got[0]).lower()
    for x, y, size, anchor, text in re.findall(
            r'<text x="([\d.]+)" y="([\d.]+)"[^>]*font-size="([\d.]+)"[^>]*text-anchor="(\w+)"[^>]*>([^<]*)<', got[0]):
        assert float(y) < got[2] * .9 and float(size) >= 12


def test_a_tag_still_wins_and_nothing_is_invented():
    shots = [{"from": 0, "to": 3, "layout": "graphic", "graphic": {"kind": "endcard", "name": "A guest"}}]
    code = "await window.seek(1); console.log(JSON.stringify($('gfxIn').innerHTML));"
    tagged = scene(data(theme=render.theme("desk"), sourceTag="@NASA", shots=shots), code)
    assert "Full episode: @NASA podcast" in texts(tagged)
    assert "Full episode" not in texts(scene(data(theme=render.theme("desk"), shots=shots), code))


@pytest.mark.parametrize("name,line", [("The Daily", "The Daily"), (NAME, "NASA, Houston We Have a Podcast…")])
def test_packs_with_a_source_line_show_the_name_on_one_line(name, line):
    got = scene(data(theme=render.theme("zing"), sourceName=name),
                "await window.seek(1); console.log(JSON.stringify([$('srctag').textContent, $('srctag').style.display]));")
    assert got == [line, ""]
    got = scene(data(theme=render.theme("editorial"), sourceName=name),
                "await window.seek(1); console.log(JSON.stringify($('kicker').innerHTML));")
    assert line.upper() in texts(got)
