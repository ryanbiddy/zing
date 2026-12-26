"""Captions stay off words already in the picture, and off a photo's credit line."""
from __future__ import annotations

import json
import time

import pytest

from myzing.factory import render
from test_factory_caption_craft import words
from test_factory_caption_faces import data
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


@pytest.mark.parametrize("box", [[.36, .12, .64, .72], [.36, .3, .64, .8], [.38, .125, .62, .8]])
@pytest.mark.parametrize("look", ["desk", "pop"])
def test_a_single_line_still_finds_the_room_two_would_not_fit(look, box):
    value = clip(look, "9x16", [{"from": 0, "to": 8, **POST, "text_box": box}])
    value["words"] = words("Yes")
    states = [s for s in run(value, [.1, .2]) if s["caption"]]
    assert states and all(not hit(s["caption"], s["text"]) for s in states)


def test_captions_keep_their_place_when_the_words_are_far_from_it():
    cams = [{"from": 0, "to": 2, **FACE}, {"from": 2, "to": 4, **POST, "text_box": [.1, .1, .9, .2]}, {"from": 4, "to": 8, **FACE}]
    home = run(clip("desk", "9x16", [{"from": 0, "to": 8, **FACE}]), TIMES)
    assert [s["caption"] for s in run(clip("desk", "9x16", cams), TIMES)] == [s["caption"] for s in home]


@pytest.mark.parametrize("shape", ["9x16", "1x1"])
def test_captions_ignore_words_beside_them(shape):
    src = {"src": (1080, 1920) if shape == "9x16" else (1080, 1080)}
    with_words = clip("desk", shape, [{"from": 0, "to": 8, **POST, "text_box": [.02, .45, .18, .65]}])
    without = clip("desk", shape, [{"from": 0, "to": 8, "mode": "wide", "faces": 0}])
    for value in (with_words, without):
        value.update(srcSize=src["src"])
    assert [s["caption"] for s in run(with_words, TIMES)] == [s["caption"] for s in run(without, TIMES)]


@pytest.mark.parametrize("look", ["desk", "pop"])
def test_words_still_showing_under_a_picture_card_count(look):
    """The card dims the frame behind it. It does not hide what is written there."""
    shots = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"}, {"from": 3, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    value = clip(look, "9x16", [{"from": 0, "to": 8, **POST, "text_box": [.38, .55, .62, .68]}], shots, visuals={
        "v1": {"src": "v.jpg", "w": 1600, "h": 900, "card": True, "credit": "A. Person"}})
    states = [s for s in run(value, TIMES) if s["caption"]]
    assert states and all(not hit(s["caption"], s["text"]) for s in states)
    assert all(not hit(s["caption"], s["credit"]) for s in states if s["credit"])


PLAIN = r"""
  const out = [];
  for (const t of [.1, 1, 3]) {
    await window.seek(t);
    const cap = $('cap'), S = geometry(shotAt(t).layout).spk, [, ty, s] = $('spkImg').style.transform.match(/-?[\d.]+(?:e-?\d+)?/g).map(Number);
    const top = parseFloat(cap.style.top), h = cap.offsetHeight, mid = ASPECT === '9x16' || CAP.y != null ? top : top+h/2, b = camAt(t).text_box;
    out.push({t, caption:[mid-h/2, mid+h/2], text:[S.y+b[1]*D.srcSize[1]*s+ty, S.y+b[3]*D.srcSize[1]*s+ty], H:SH9});
  }
  console.log(JSON.stringify(out));
"""


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("box", [POST["text_box"], [.38, .65, .62, .92], [.4, .65, .6, .8], [.4, .1, .6, .5]])
@pytest.mark.parametrize("pack", ["zing", "launch", "swiss", "documentary"])
def test_default_captions_stay_off_words_in_the_picture(pack, box, shape):
    for s in scene(clip(pack, shape, [{"from": 0, "to": 8, **POST, "text_box": box}]), PLAIN):
        assert not hit(s["caption"], s["text"]), s
        assert 0 <= s["caption"][0] and s["caption"][1] <= (1441 if shape == "9x16" else s["H"])


def test_a_default_caption_across_a_cut_clears_the_face_and_the_words():
    value = clip("launch", "9x16", [{"from": 0, "to": .6, "mode": "face", "cx": .5, "cy": .55, "fh": .25},
                                    {"from": .6, "to": 8, **POST, "text_box": [.38, .63, .62, .86]}])
    value["words"] = words("We train")
    states = scene(value, """
      const out = [];
      for (const t of [.1, .2, .7]) { await window.seek(t);
        const cap = $('cap'), mid = parseFloat(cap.style.top), h = cap.offsetHeight, cam = camAt(t), S = geometry('solo').spk, r = speakerCrop(cam, S, t);
        const [a, b] = cam.text_box ? [cam.text_box[1], cam.text_box[3]] : [cam.cy-cam.fh/2, cam.cy+cam.fh/2];
        out.push([[mid-h/2, mid+h/2], [S.y+a*D.srcSize[1]*r.s+r.ty, S.y+b*D.srcSize[1]*r.s+r.ty]]); }
      console.log(JSON.stringify(out));
    """)
    assert all(not hit(*pair) for pair in states) and len({json.dumps(p[0]) for p in states}) == 1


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


@pytest.mark.parametrize("look", ["desk", "pop"])
def test_a_frame_looks_the_same_whichever_frame_was_drawn_before_it(look):
    """Frames are shared out between browsers, so none may depend on an earlier one."""
    shots = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"}, {"from": 3, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    value = clip(look, "9x16", [{"from": 0, "to": 8, **FACE}], shots, visuals={
        "v1": {"src": "v.jpg", "w": 1427, "h": 1919, "credit": "A. Person - Example"}})
    assert run(value, [4]) == run(value, [0, 4])[1:] == run(value, [4, 4])[1:]


@pytest.mark.parametrize("card", [True, False])
@pytest.mark.parametrize("shape", SHAPES)
def test_a_long_credit_stays_on_one_line(shape, card):
    credit = "The Long Name of a Photographer / National Archive of Example Pictures · CC BY 4.0"
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    value = clip("desk", shape, [{"from": 0, "to": 8, **FACE}], shots, visuals={
        "v1": {"src": "v.jpg", "w": 1400, "h": 1400, "card": card, "credit": credit}})
    wide, size, wrap, room = scene(value, """
      await window.seek(4);
      const c = $('credit'), size = parseFloat(c.style.fontSize);
      console.log(JSON.stringify([textWidth(c.textContent, size), size, c.style.whiteSpace, SW]));
    """)
    assert wrap == "nowrap" and wide <= room*.95 and size >= 12


LONG = "\u201cRainwater\u201d by A. Person, CC BY-SA 4.0, via Example Archive"
AS_WRITTEN = [
    LONG, "A. Person / Example Archive", "A.Person/Agency", "J.Smith", "upscaled", "", "rain.jpg", "rain.jpg/Smith", "rain.jpg/CC0",
    "rain.jpg by J.R. Smith, U.S. Navy, St. Louis, CC BY 4.0", "Rain by A. Person, via example.org", "photo by A, http://ww, CC BY 4.0",
    "https://example.org/a,CC BY 4.0", "https://example.org/a,Smith", "https://example.org/a\u00a9Smith", "https://example.org/a|CC0", "https://example.org/a\u2014Smith",
    "https://example.org/a\u00b7CC0", "https://example.org/a;CC0", "www.example.org/a\u00b7CC0", "example.org/a", "https://example.org/a,www.other.net/b",
    "https://example.org/a https://other.net/b", "Photo (https://example.org/a), CC BY 4.0", "Jos\u00e9 \u674e \u00b7 upscaled"]
CREDITS = [(credit, "", "", credit) for credit in AS_WRITTEN] + [    # the credit, the picture's address, the site, the line as printed
    ("example.org", "", "example.org", "example.org"),
    ("https://www.example.org/news/story-1.html", "", "example.org", "example.org"),
    ("https://example.org/Rain_(cropped).jpg?a=1&b=2#c \u00b7 upscaled", "", "example.org", "example.org \u00b7 upscaled"),
    ("https://example.org?photo=42", "", "example.org", "example.org"),
    ("https://example.org:8080/a", "", "example.org", "example.org"),
    ("https://m\u00fcnchen.de/bild", "", "m\u00fcnchen.de", "m\u00fcnchen.de"),
    ("https://\u4f8b\u5b50.\u4e2d\u56fd/\u7167\u7247", "", "\u4f8b\u5b50.\u4e2d\u56fd", "\u4f8b\u5b50.\u4e2d\u56fd"),
    ("https://example.xn--p1ai/a", "", "example.xn--p1ai", "example.xn--p1ai"),
    # the site the picture came from goes first, unless the credit names it
    (LONG, "https://www.example.com/a", "example.com", f"example.com \u00b7 {LONG}"),
    ("By Ada, notexample.com", "https://example.com/a", "example.com", "example.com \u00b7 By Ada, notexample.com"),
    ("By Ada, example.com.au", "https://example.com/a", "example.com", "example.com \u00b7 By Ada, example.com.au"),
    ("By Ada, Example.com.", "https://example.com/a", "example.com", "By Ada, Example.com."),
    ("", "example.com/a", "example.com", "example.com"), (None, "https://example.com:80/a", "example.com", "example.com"),
    (None, None, "", ""), ("By Ada", "photo 12", "", "By Ada"),
]


@pytest.mark.parametrize("credit,address,site,printed", CREDITS)
def test_a_credit_is_printed_as_written(credit, address, site, printed):
    assert render.credit_line(credit, address) == (site, printed)


def test_nothing_next_to_an_address_is_ever_lost():
    """Any mark between an address and a name keeps the credit whole, unless it can only be part of the address."""
    for mark in [chr(n) for n in range(32, 0x2100) if chr(n).isprintable() and not chr(n).isalnum() and chr(n) not in "_.~%/?#=&+:@!$'()*-"]:
        credit = f"https://example.org/a{mark}Smith"
        assert render.credit_line(credit) == ("", credit), mark


def test_a_huge_credit_is_quick():
    for part in (")", "a.", "-", "/a", "a"):
        started = time.perf_counter()
        render.credit_line("https://example.org/a" + part * 50_000)
        render.credit_line(part * 50_000, "https://" + part * 50_000)
        assert time.perf_counter() - started < 2, part


@pytest.mark.parametrize("card", [True, False])
@pytest.mark.parametrize("credit,address", [(LONG, ""), (LONG, "https://example.com/a"), ("Rain by A. Person, example.com, CC BY 4.0", "https://example.com/a")])
def test_the_scene_prints_the_credit_line(credit, address, card):
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    site, line = render.credit_line(credit, address)
    value = clip("desk", "9x16", [{"from": 0, "to": 8, **FACE}], shots, visuals={
        "v1": {"src": "v.jpg", "w": 1400, "h": 1400, "card": card, "credit": credit, "domain": site, "creditLine": line}})
    got = scene(value, "await window.seek(4); console.log(JSON.stringify($('credit').textContent));")
    assert got == ("Source: " if card and site else "") + line


def test_a_logo_under_the_captions_sits_below_the_credit():
    shots = [{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}]
    value = clip("pop", "9x16", [{"from": 0, "to": 8, **FACE}], shots,
                 visuals={"v1": {"src": "v.jpg", "w": 1427, "h": 1919, "credit": "A. Person - Example"}})
    credit, logo = scene(value, """
      D.logo = {src:'l.png', h:72, pos:'under-captions'};
      Object.assign($('logo'), {naturalWidth:400, naturalHeight:100});
      await window.seek(4);
      console.log(JSON.stringify([parseFloat($('credit').style.top)+29*1.2, parseFloat($('logo').style.top)]));
    """)
    assert logo >= credit
