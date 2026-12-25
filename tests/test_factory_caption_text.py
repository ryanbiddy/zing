"""Captions stay off words already in the picture, and off a photo's credit line."""
from __future__ import annotations

import json

import pytest

from myzing.factory import render
from test_factory_caption_craft import words
from test_factory_caption_faces import data, frames
from test_factory_looks import scene

BANDS = ["desk", "story", "editorial", "newsroom"]
SHAPES = ["9x16", "1x1", "4x5", "16x9"]
# A post on a 1280x720 podcast's screen, as the camera pass boxed it.
POST = {"mode": "wide", "faces": 0, "text": True, "text_box": [.029, .337, .929, .715]}
FACE = {"mode": "face", "cx": .5, "cy": .3, "fh": .25}

INK = r"""
  const out = [];
  for (const t of TIMES) {
    await window.seek(t);
    const cap = $('cap'), svg = cap.firstChild.innerHTML, num = (s, k) => parseFloat(s.match(new RegExp(` ${k}="([-\\d.]+)"`))[1]);
    const up = cap.style.transform === 'translateY(-100%)' ? num(svg, 'height') : 0, y0 = parseFloat(cap.style.top)-up;
    const lines = +cap.style.opacity ? [...svg.matchAll(/<text[^>]*>/g)].map(m => [y0+num(m[0],'y')-num(m[0],'font-size')*.75, y0+num(m[0],'y')+num(m[0],'font-size')*.22]) : [];
    const S = geometry(shotAt(t).layout).spk, [, ty, s] = $('spkImg').style.transform.match(/-?[\d.]+(?:e-?\d+)?/g).map(Number);
    const box = camAt(t).text_box, ih = D.srcSize[1], c = $('credit').style, p = $('top').style;
    out.push({t, caption:lines.length ? [Math.min(...lines.map(l => l[0])), Math.max(...lines.map(l => l[1]))] : null,
      text:box ? [S.y+box[1]*ih*s+ty, S.y+box[3]*ih*s+ty] : null, picture:[S.y+ty, S.y+ty+ih*s], H:SH9,
      card:p.display === 'none' ? null : [parseFloat(p.top), parseFloat(p.top)+parseFloat(p.height)],
      credit:$('credit').textContent ? [parseFloat(c.top), parseFloat(c.top)+parseFloat(c.font.match(/([\d.]+)px/)[1])*1.2] : null});
  }
  console.log(JSON.stringify(out));
"""


def run(value, times):
    return scene(value, INK.replace("TIMES", json.dumps(times)))


def clip(look, shape, cams, shots=None, **extra):
    return data(shape=shape, src=(1280, 720), theme=render.theme(look), duration=8, frames=240, cams=cams,
                words=words(" ".join(["We train at the base and fly into space."]*2)),
                shots=shots or [{"from": 0, "to": 8, "idx": 0, "layout": "solo"}], **extra)


def hit(a, b):
    return a[0] < b[1] and a[1] > b[0]


TIMES = [k*.25+.05 for k in range(30)]


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("look", [*BANDS, "pop"])
def test_captions_stay_off_a_post_on_screen(look, shape):
    value = clip(look, shape, [{"from": 0, "to": 3, **FACE}, {"from": 3, "to": 8, **POST}])
    states = [s for s in run(value, TIMES) if s["caption"] and s["text"]]
    assert len(states) > 5
    for s in states:
        assert not hit(s["caption"], s["text"]), s
        assert 0 <= s["caption"][0] and s["caption"][1] <= s["H"]*(.83 if shape == "9x16" else 1)


@pytest.mark.parametrize("look", ["desk", "story", "editorial", "pop"])
def test_captions_use_the_black_bar_under_a_whole_picture(look):
    for s in run(clip(look, "9x16", [{"from": 0, "to": 8, **POST}]), TIMES):
        assert not s["caption"] or s["caption"][0] >= s["picture"][1]


@pytest.mark.parametrize("box", [[.4, .05, .6, .3], [.4, .6, .6, .9], [.35, .45, .65, .6]])
@pytest.mark.parametrize("look", ["desk", "pop"])
def test_captions_clear_words_that_already_fit_the_frame(look, box):
    states = [s for s in run(clip(look, "9x16", [{"from": 0, "to": 8, **POST, "text_box": box}]), TIMES) if s["caption"]]
    assert states and states[0]["picture"][1]-states[0]["picture"][0] >= 1920   # full bleed: there is no bar
    assert all(not hit(s["caption"], s["text"]) for s in states)


def test_captions_come_back_after_the_post():
    home = run(clip("desk", "9x16", [{"from": 0, "to": 8, **FACE}]), TIMES)
    states = run(clip("desk", "9x16", [{"from": 0, "to": 3, **FACE}, {"from": 3, "to": 5, **POST}, {"from": 5, "to": 8, **FACE}]), TIMES)
    assert all(a["caption"] == b["caption"] for a, b in zip(home, states) if not 3 <= a["t"] < 5)


@pytest.mark.parametrize("pack", ["zing", "launch", "swiss"])
def test_default_captions_stay_off_a_post_on_screen(pack):
    value = clip(pack, "9x16", [{"from": 0, "to": 8, **POST}])
    cam = {**value["cams"][0], "cx": .5, "cy": .5, "fh": .1}
    value["cams"] = [cam]
    states = frames(value, times=(.1, 1, 3))
    for s in states:
        top, foot = (s["panel"]["y"]+v*720*s["s"]+s["ty"] for v in (.337, .715))
        assert s["caption"]["y1"] <= top or s["caption"]["y0"] >= foot
        assert s["caption"]["y1"] <= 1441


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("size", [(1920, 1080), (1400, 1400), (1080, 1920)], ids=["wide", "square", "tall"])
@pytest.mark.parametrize("look", ["desk", "story", "editorial", "pop"])
def test_captions_stay_off_a_picture_card_and_its_credit(look, size, shape):
    shots = [{"from": 0, "to": 2, "idx": 0, "layout": "solo"}, {"from": 2, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    value = clip(look, shape, [{"from": 0, "to": 8, **FACE}], shots, hookUntil=5.5, visuals={
        "v1": {"src": "v.jpg", "w": size[0], "h": size[1], "card": True, "credit": "A. Person / Example Archive"}})
    states = [s for s in run(value, TIMES) if s["credit"] and s["caption"]]
    assert len(states) > 8
    for s in states:
        assert s["card"][1] <= s["credit"][0] and s["card"][1]-s["card"][0] >= s["H"]*.15
        assert not hit(s["caption"], s["card"]) and not hit(s["caption"], s["credit"]), s


@pytest.mark.parametrize("look", [*BANDS, "pop"])
def test_a_full_picture_keeps_its_credit_off_the_phones_controls(look):
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    value = clip(look, "9x16", [{"from": 0, "to": 8, **FACE}], shots, visuals={
        "v1": {"src": "v.jpg", "w": 1427, "h": 1919, "credit": "A. Person - Example"}})
    states = [s for s in run(value, TIMES) if s["credit"]]
    assert states and all(s["credit"][1] <= 1600 and not (s["caption"] and hit(s["caption"], s["credit"])) for s in states)
