"""The title never covers a face: one place for its whole time on screen, checked against every face in every frame."""
from __future__ import annotations

import json
import math

import pytest

from myzing.factory import render
from test_factory_caption_craft import words
from test_factory_caption_faces import data
from test_factory_looks import scene

LOOKS = ["desk", "pop", "story", "editorial"]

# Real numbers from a 1280x720 podcast: a wide shot, then a hard cut to a close-up at 1.467 s.
WIDE_THEN_CLOSE = dict(
    src=(1280, 720),
    cams=[{"from": 0, "to": 1.467, "mode": "face", "wide": True, "cx": .1383, "cy": .2097, "fh": .1111},
          {"from": 1.467, "to": 8, "mode": "face", "cx": .3652, "cy": .3194, "fh": .2944, "moving": True}],
    faces=lambda t: [[.1139, .1532, .1626, .2649], [.4788, .1468, .5198, .2476], [.794, .1512, .8408, .2674]] if t < 1.46
    else [[.3035, .1768, .4277, .4752]] if t < 3.3 else [[.3305, .182, .4519, .4743]])
# The same show's host, small in the middle of a wide desk shot. The frame holds one person; the source holds three.
HOST = dict(
    src=(1280, 720),
    cams=[{"from": 0, "to": 8, "mode": "face", "wide": True, "cx": .5008, "cy": .1875, "fh": .1}],
    faces=lambda t: [[.1125, .154, .1608, .2729], [.4787, .1384, .5227, .2417]] if t < 3.3
    else [[.1161, .1533, .1642, .271], [.4823, .148, .5233, .2419], [.7855, .1641, .8271, .2812]])
TOP = dict(cams=[{"from": 0, "to": 8, "mode": "face", "cx": .5, "cy": .16, "fh": .3}],
           faces=lambda t: [[.42, .01, .58, .31]])
MOVES = dict(cams=[{"from": 0, "to": 8, "mode": "face", "cx": .5, "cy": .3, "fh": .2}],
             faces=lambda t: [[.38+.03*t, .2, .5+.03*t, .4]])
TWO = dict(cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 2}],
           faces=lambda t: [[.2, .2, .32, .42], [.68, .22, .8, .44]])
NOBODY = dict(cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 0}], faces=lambda t: [])


def clip(case, shape="9x16", look="desk", title="How astronauts train for the <b>moon</b>", **extra):
    value = data(shape=shape, src=case.get("src", (1280, 720)), theme=render.theme(look), duration=8, frames=240,
                 hookHtml=title, hookUntil=5.5, words=words("We train at the base and fly into space. We can fly far."),
                 shots=[{"from": 0, "to": 8, "idx": 0, "layout": "solo"}], cams=case["cams"], **extra)
    value["titleFaces"] = [case["faces"](f/30) for f in range(165)]
    return value


SEEN = r"""
  const out = [];
  const bounds = (id, on) => {   // the ink of the title, read back from what was drawn
    if (!on) return null;
    const svg = $(id).innerHTML, n = (s, k) => parseFloat(s.match(new RegExp(` ${k}="([-\\d.]+)"`))[1]);
    const rects = [...svg.matchAll(/<rect[^>]*>/g)].map(m => [n(m[0],'x'), n(m[0],'y'), n(m[0],'x')+n(m[0],'width'), n(m[0],'y')+n(m[0],'height')]);
    const lines = [...svg.matchAll(/<text[^>]*>([^<]*)</g)].map(m => { const s = n(m[0],'font-size');
      return [n(m[0],'x'), n(m[0],'y')-s*.74, n(m[0],'x')+textWidth(m[1],s), n(m[0],'y')+s*.2]; });
    return [...rects, ...lines].reduce((a, b) => [Math.min(a[0],b[0]), Math.min(a[1],b[1]), Math.max(a[2],b[2]), Math.max(a[3],b[3])]);
  };
  for (let f=0; f<200; f++) {
    const t = f/30;
    await window.seek(t);
    const S = geometry(shotAt(t).layout).spk, [tx, ty, s] = $('spkImg').style.transform.match(/-?[\d.]+(?:e-?\d+)?/g).map(Number);
    const drawn = +$('spkImg').dataset.src.match(/(\d+)\.jpg/)[1];   // the footage that was really put up
    const faces = (D.titleFaces[drawn-1] || []).map(b => [S.x+b[0]*D.srcSize[0]*s+tx, S.y+b[1]*D.srcSize[1]*s+ty,
      S.x+b[2]*D.srcSize[0]*s+tx, S.y+b[3]*D.srcSize[1]*s+ty]);
    out.push({t, faces, title:STYLE ? bounds('hook', +$('hook').style.opacity > 0)
      : +$('pill').style.opacity > 0 ? (() => { const p = $('pill'), w = p.firstChild.offsetWidth, x = SW/2+(parseFloat(p.style.left) || 0)-(parseFloat(p.style.left) ? 90*(ASPECT === '9x16') : 0);
        return [x-w/2, parseFloat(p.style.top), x+w/2, parseFloat(p.style.top)+p.offsetHeight]; })() : null,
      band:STYLE && !POP ? captionBand(t) : null, W:SW, H:SH9});
  }
  console.log(JSON.stringify(out));
"""


def hit(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def check(states):
    """No title on any face in any frame. Returns the frames the title is up in."""
    up = [s for s in states if s["title"]]
    for s in up:
        for face in s["faces"]:
            assert not hit(s["title"], face), (s["t"], s["title"], face)
        assert 0 <= s["title"][0] and s["title"][2] <= s["W"] and 0 <= s["title"][1] and s["title"][3] <= s["H"]
    return up


@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5"])
@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("case", [WIDE_THEN_CLOSE, HOST, TOP, MOVES, TWO],
                         ids=["wide-then-close", "host", "face-at-the-top", "moving", "two-speakers"])
def test_title_never_covers_a_face(case, look, shape):
    up = check(scene(clip(case, shape, look), SEEN))
    assert len(up) == 165                                # up from the first frame for its whole time
    assert len({json.dumps(s["title"]) for s in up}) == 1   # and it does not jump at the cut
    if shape == "9x16":
        assert all(150 <= s["title"][1] and s["title"][3] <= 1440 for s in up)   # off the phone's own controls


@pytest.mark.parametrize("look", LOOKS)
def test_title_keeps_its_usual_place_when_no_face_is_found(look):
    states = check(scene(clip(NOBODY, look=look), SEEN))
    top = 360 if look == "editorial" else 300
    assert len(states) == 165 and all(top-10 <= s["title"][1] <= top+20 for s in states)


def test_title_and_captions_do_not_share_a_place():
    for s in check(scene(clip(WIDE_THEN_CLOSE), SEEN)):
        assert s["title"][1] >= s["band"] or s["title"][3] <= s["band"]-74*1.3


def test_title_is_smaller_when_only_a_small_gap_is_free():
    case = dict(cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 1}],
                faces=lambda t: [[0, 0, 1, .02], [0, .115, 1, 1]])   # leaves a strip about 45 pixels high
    value = clip(case, "1x1", title="Moon")
    full = scene(clip(NOBODY, "1x1", title="Moon"), SEEN)[0]["title"]
    up = check(scene(value, SEEN))
    assert len(up) == 165 and up[0]["title"][3]-up[0]["title"][1] < full[3]-full[1]


def test_title_leaves_early_when_a_face_later_fills_the_frame():
    case = dict(cams=TOP["cams"], faces=lambda t: [] if t < 3.5 else [[0, 0, 1, 1]])
    case["cams"] = [{"from": 0, "to": 8, "mode": "wide", "faces": 1}]
    up = check(scene(clip(case), SEEN))
    assert 3 <= up[-1]["t"] < 3.5


@pytest.mark.parametrize("free", [0, 1])
def test_title_is_dropped_when_it_could_not_be_read(free):
    case = dict(cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 1}],
                faces=lambda t: [] if t < free else [[0, 0, 1, 1]])
    assert check(scene(clip(case), SEEN)) == []


def test_camera_face_stands_in_when_a_frame_has_no_detection():
    value = clip(WIDE_THEN_CLOSE)
    seen, value["titleFaces"] = value["titleFaces"], []
    states = scene(value, SEEN)
    del value["titleFaces"]
    assert scene({**value, "titleFaces": seen}, SEEN)[0]["title"][1] == pytest.approx(states[0]["title"][1], abs=40)


@pytest.mark.parametrize("pack,shape", [("zing", "1x1"), ("launch", "9x16"), ("launch", "1x1"), ("swiss", "1x1"),
                                        ("documentary", "9x16")])
@pytest.mark.parametrize("case", [WIDE_THEN_CLOSE, HOST, TOP, TWO], ids=["wide-then-close", "host", "top", "two"])
def test_hook_pill_never_covers_a_face(case, pack, shape):
    value = clip(case, shape, pack, title="Train for the <b>moon</b>")
    value["hookUntil"] = 3
    up = check(scene(value, SEEN))
    assert up and up[-1]["t"] > 2


def test_picture_card_and_title_stay_apart_wherever_the_title_goes():
    value = clip(WIDE_THEN_CLOSE, visuals={"v1": {"src": "visual.jpg", "w": 1600, "h": 900, "card": True}})
    value["shots"] = [{"from": 0, "to": 3.5, "idx": 0, "layout": "solo"},
                      {"from": 3.5, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    got = scene(value, """
      await window.seek(4);
      const {top, bottom, until} = headlineLayout(), card = parseFloat($('top').style.top);
      console.log(JSON.stringify({top, bottom, until, card, end:card+parseFloat($('top').style.height)}));
    """)
    assert got["until"] == 5.5
    assert got["bottom"] < got["card"] or got["top"] > got["end"]


def test_title_stays_off_a_face_in_the_picture_shown_with_it():
    face = [.1, .1, .9, .55]
    value = clip(NOBODY, visuals={"v1": {"src": "visual.jpg", "w": 1080, "h": 1920, "faces": [[face]]}})
    value["shots"] = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"},
                      {"from": 3, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    got = scene(value, "await window.seek(4); const h = headlineLayout(); console.log(JSON.stringify([h.top, h.bottom, h.until]));")
    assert got[2] == 5.5 and (got[1] <= face[1]*1920 or got[0] >= face[3]*1920)


def test_title_waits_out_only_the_frames_of_a_clip_that_show_a_face():
    """A face late in a cutaway says nothing about its earlier frames."""
    everywhere = [[0, 0, 1, 1]]
    value = clip(NOBODY, visuals={"v1": {"dir": "vis/v1", "frames": 90, "w": 1080, "h": 1920,
                                         "faces": [[]]*60 + [everywhere]*30}})
    value["shots"] = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"},
                      {"from": 3, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    assert scene(value, "console.log(JSON.stringify(headlineLayout().until));") == pytest.approx(5, abs=.05)


def test_a_card_moves_down_only_for_the_title_that_was_placed_above_it():
    """Editorial's source line rides above its headline, so the pair can start higher than the headline does."""
    case = dict(cams=TOP["cams"], faces=lambda t: [[.42, .025, .58, .23]])
    value = clip(case, look="editorial", sourceTag="Show", visuals={
        "v1": {"src": "visual.jpg", "w": 900, "h": 800, "card": True, "faces": [[[.12, .3, .56, .58]]]}})
    value["shots"] = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"},
                      {"from": 3, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    head, top, height = scene(value, """
      await window.seek(4);
      console.log(JSON.stringify([headlineLayout(), parseFloat($('top').style.top), parseFloat($('top').style.height)]));
    """)
    assert head["bottom"] <= top or head["top"] >= top + height


@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5", "16x9"])
@pytest.mark.parametrize("faces", [[[.02, .1, .4, .5]], [[.08, .18, .31, .28], [.39, .26, .7, .46], [.75, .08, .98, .47]]],
                         ids=["upper-left", "three"])
def test_the_source_line_over_an_editorial_headline_is_placed_with_it(faces, shape):
    case = dict(src=(1080, 1920) if shape == "9x16" else (1080, 1080) if shape != "16x9" else (1920, 1080),
                cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 1}], faces=lambda t: faces)
    value = clip(case, shape, "editorial", title="Moon", sourceTag="Houston We Have a Podcast")
    line, boxes, W = scene(value, """
      await window.seek(1);
      const m = $('kicker').innerHTML, n = k => parseFloat(m.match(new RegExp(` ${k}="([-\\d.]+)"`))[1]), size = n('font-size');
      const text = D.sourceTag.toUpperCase(), S = geometry('solo').spk, [tx, ty, s] = $('spkImg').style.transform.match(/-?[\\d.]+(?:e-?\\d+)?/g).map(Number);
      console.log(JSON.stringify([[n('x'), n('y')-size*.74, n('x')+textWidth(text, size, 'ZingCaption', 700)+n('letter-spacing')*text.length, n('y')+size*.2],
        headlineLayout().shown ? D.titleFaces[30].map(b => [S.x+b[0]*D.srcSize[0]*s+tx, S.y+b[1]*D.srcSize[1]*s+ty, S.x+b[2]*D.srcSize[0]*s+tx, S.y+b[3]*D.srcSize[1]*s+ty]) : [], SW]));
    """)
    assert 0 <= line[0] and line[2] <= W+1
    assert not any(hit(line, face) for face in boxes)


@pytest.mark.parametrize("shape", ["9x16", "1x1"])
def test_faces_are_read_from_the_frame_that_is_drawn(shape):
    """123/30*30 is a hair under 123, so the footage holds one frame longer than the arithmetic says."""
    case = dict(cams=NOBODY["cams"], faces=lambda t: [[.38, .12, .51, .3]] if 90 <= round(t*30) <= 122 else [])
    value = clip(case, shape, visuals={"v1": {"src": "visual.jpg", "w": 1080, "h": 1920}})
    value["shots"] = [{"from": 0, "to": 3, "idx": 0, "layout": "solo"}, {"from": 3, "to": 4.1, "idx": 1, "layout": "split", "visual": "v1"},
                      {"from": 4.1, "to": 8, "idx": 2, "layout": "solo"}]
    states = scene(value, SEEN)
    check([s for s in states if not 3 <= s["t"] < 4.1])


def test_scene_data_reads_the_faces_of_every_title_frame(tmp_path, monkeypatch):
    from types import SimpleNamespace
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    from myzing.layout import detector
    (tmp_path / "frames").mkdir()
    for n in range(1, 101):
        cv2.imwrite(str(tmp_path / "frames" / f"{n:05d}.jpg"), np.full((90, 160, 3), n, dtype=np.uint8))
    monkeypatch.setattr(detector, "verified_model", lambda path: True)

    class Fake:
        def __init__(self, **kwargs):
            assert kwargs == {"download": False}

        def detect(self, img):
            at = float(img.mean())
            box = SimpleNamespace(x=.1, y=.2, right=.3, bottom=.2+(.2 if at < 50 else .01), height=.2 if at < 50 else .01)
            return [SimpleNamespace(box=box)]

    monkeypatch.setattr(detector, "YuNetDetector", Fake)
    got = render.title_faces(tmp_path, 2.0, 100)
    assert len(got) == math.ceil(2.0*30)
    assert got[0] == [[.1, .2, .3, .4]] and got[-1] == []    # a speck in the background is not a face to work around
    assert len(render.title_faces(tmp_path, 9, 100)) == 100
    monkeypatch.setattr(detector, "verified_model", lambda path: False)
    assert render.title_faces(tmp_path, 2.0, 100) is None
