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
    assert head["bottom"] <= top or head["top"] >= top + height or head["until"] <= 3   # or it has left before the card comes


@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5", "16x9"])
@pytest.mark.parametrize("faces", [[[.02, .1, .4, .5]], [[.08, .18, .31, .28], [.39, .26, .7, .46], [.75, .08, .98, .47]]],
                         ids=["upper-left", "three"])
def test_the_source_line_over_an_editorial_headline_is_placed_with_it(faces, shape):
    case = dict(src=(1080, 1920) if shape == "9x16" else (1080, 1080) if shape != "16x9" else (1920, 1080),
                cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 1}], faces=lambda t: faces)
    value = clip(case, shape, "editorial", title="Moon", sourceTag="Houston We Have a Podcast")
    line, boxes, W = scene(value, r"""
      await window.seek(1);
      const m = $('kicker').innerHTML, n = k => parseFloat(m.match(new RegExp(` ${k}="([-\\d.]+)"`))[1]), size = n('font-size');
      const text = D.sourceTag.toUpperCase(), S = geometry('solo').spk, [tx, ty, s] = $('spkImg').style.transform.match(/-?[\d.]+(?:e-?\d+)?/g).map(Number);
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


# What the third review found, each as its own case, then a search over random scenes.

STRIP = """
  const head = headlineLayout(), out = [];
  for (const t of [0, 2, 5, 5.6, 7.9]) { await window.seek(t);
    out.push([t, +$('hook').style.opacity, $('kicker').style.display !== 'none', /fill="#000000"/.test($('hook').innerHTML)]); }
  console.log(JSON.stringify({strip:!!head.strip, shown:head.shown, until:head.until, out,
    box:[head.x, head.top-head.above, head.x+head.width, head.bottom]}));
"""


def wide_news(faces, **extra):
    value = clip(dict(src=(1920, 1080), cams=NOBODY["cams"], faces=faces), "16x9", "newsroom", title="Moon", **extra)
    value["titleFaces"] = [faces(f/30) for f in range(240)]
    return value


def test_wide_newsroom_headline_keeps_its_strip_when_nobody_is_under_it():
    got = scene(wide_news(lambda t: [[.4, .4, .5, .6]], sourceTag="Houston"), STRIP)
    assert got["strip"] and all(row[1:] == [1, True, True] for row in got["out"])


@pytest.mark.parametrize("since", [0, 7])
def test_wide_newsroom_headline_leaves_its_strip_for_a_face_at_any_time(since):
    """The strip stays up for the whole clip, so a face in the seventh second counts as much as one in the first."""
    face = [.06, .06, .25, .4]
    got = scene(wide_news(lambda t: [face] if t >= since else [], sourceTag="Houston"), STRIP)
    assert not got["strip"] and got["shown"] and got["until"] == 5.5
    if not since:
        assert not hit(got["box"], [face[0]*1920, face[1]*1080, face[2]*1920, face[3]*1080])
    assert [row[1:3] for row in got["out"]] == [[1, True]]*3 + [[0, False]]*2   # the source line goes with it


def test_wide_newsroom_headline_does_not_trust_frames_nobody_looked_at():
    value = wide_news(lambda t: [])
    value["titleFaces"] = value["titleFaces"][:200]
    assert not scene(value, STRIP)["strip"]


def test_a_face_outside_the_picture_does_not_stand_in_for_the_speaker():
    case = dict(cams=[{"from": 0, "to": 8, "mode": "face", "cx": .5, "cy": .16, "fh": .3}], faces=lambda t: [[.05, .12, .13, .3]])
    value = clip(case, title="Moon")
    plate, speaker = scene(value, """
      await window.seek(1);
      const h = headlineLayout(), S = geometry('solo').spk, [tx, ty, s] = $('spkImg').style.transform.match(/-?[\\d.]+(?:e-?\\d+)?/g).map(Number), c = D.cams[0], [iw, ih] = D.srcSize;
      const w = c.fh*.8*ih/iw;
      console.log(JSON.stringify([[h.x, h.top, h.x+h.width, h.bottom],
        [S.x+(c.cx-w/2)*iw*s+tx, S.y+(c.cy-c.fh/2)*ih*s+ty, S.x+(c.cx+w/2)*iw*s+tx, S.y+(c.cy+c.fh/2)*ih*s+ty]]));
    """)
    assert not hit(plate, speaker)


@pytest.mark.parametrize("shape", ["1x1", "4x5", "16x9"])
def test_hook_pill_has_one_place_over_a_cut(shape):
    value = clip(NOBODY, shape, "zing", title="Moon", visuals={"v1": {"src": "visual.jpg", "w": 1920, "h": 1080, "faces": [[[.35, .01, .65, .32]]]}})
    value.update(hookUntil=3, shots=[{"from": 0, "to": 1.5, "idx": 0, "layout": "solo"},
                                     {"from": 1.5, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}])
    up = [s for s in scene(value, SEEN) if s["title"]]
    assert up[-1]["t"] > 2.5 and len({json.dumps(s["title"]) for s in up}) == 1


@pytest.mark.parametrize("shape", ["9x16", "1x1", "16x9"])
@pytest.mark.parametrize("look", ["editorial", "newsroom"])
def test_a_long_source_line_ends_inside_the_picture(look, shape):
    value = clip(NOBODY, shape, look, sourceTag="The National Aeronautics and Space Administration and all of its many friends")
    for x, end, text, W in scene(value, """
      const out = [];
      for (const t of [1, 7]) { await window.seek(t); if ($('kicker').style.display === 'none') continue;
        const m = $('kicker').innerHTML, n = k => parseFloat(m.match(new RegExp(` ${k}="([-\\\\d.]+)"`))[1]), text = m.match(/>([^<]+)<\\/text>/)[1];
        out.push([n('x'), n('x')+textWidth(text, n('font-size'), 'ZingCaption', 700)+n('letter-spacing')*text.length, text, SW]); }
      console.log(JSON.stringify(out));
    """):
        assert 0 <= x and end <= W-72*W/1080+1
        assert text.count("…") <= 1 and text.rstrip("…") in value["sourceTag"].upper()


def test_title_takes_the_middle_when_only_the_middle_is_free():
    columns = [[x, y, x+.2, y+.25] for x in (.02, .78) for y in (.05, .38, .7)]
    case = dict(src=(1080, 1920), cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 6}], faces=lambda t: columns)
    assert len(check(scene(clip(case, title="Moon"), SEEN))) == 165


def test_title_fits_a_gap_narrower_than_the_search_grid():
    """Two walls leave a gap one pixel wider than the plate, at a place no 8 pixel step lands on."""
    case = dict(src=(1080, 1920), cams=NOBODY["cams"], faces=lambda t: [])
    value = clip(case, title="Moon")
    w = scene(value, "console.log(JSON.stringify(headlineShape(.7).width));")
    frames = [{"hard": [[0, 0, 403.3, 1920], [403.3+w+1, 0, 1080, 1920]], "soft": []}]*165
    got = scene(value, f"""
      const shape = headlineShape(.7), got = findPlace({json.dumps(frames)}, [{{w:shape.width, h:shape.height, cost:0, xs:[72, 1008-shape.width, (1080-shape.width)/2]}}], 300, 150, 1440, 1);
      console.log(JSON.stringify(got && [got.x, got.n]));
    """)
    assert got and 403.3 <= got[0] <= 404.3 and got[1] == 165


@pytest.mark.parametrize("look", LOOKS)
@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5", "16x9"])
def test_title_card_credit_and_caption_all_have_their_own_place(look, shape):
    value = clip(WIDE_THEN_CLOSE, shape, look, title="Moon", sourceTag="Houston",
                 visuals={"v1": {"src": "visual.jpg", "w": 1600, "h": 900, "card": True, "credit": "Screenshot: nasa.gov"}})
    value["shots"] = [{"from": 0, "to": 3.5, "idx": 0, "layout": "solo"}, {"from": 3.5, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    for title, card, caption, shown in scene(value, """
      const out = [];
      for (let t=3.5; t<headlineLayout().until; t+=.1) { await window.seek(t);
        const h = headlineLayout(), T = $('top').style, x = parseFloat(T.left), y = parseFloat(T.top);
        out.push([[h.x, h.top-h.above, h.x+h.width, h.bottom], [x, y, x+parseFloat(T.width), parseFloat($('credit').style.top)+36*lookScale()], captionBlock(t), +$('hook').style.opacity]); }
      console.log(JSON.stringify(out));
    """):
        assert shown
        assert not hit(title, card)
        assert not caption or not hit(title, caption)


def test_title_stays_off_the_paid_post_notice():
    value = clip(NOBODY, "1x1", title="Moon", disclosure={"text": "Paid post", "from": 0, "to": 8})
    assert min(s["title"][1] for s in check(scene(value, SEEN))) >= 80+60


@pytest.mark.parametrize("look", ["desk", "zing"])
def test_frames_can_be_drawn_in_any_order(look):
    """Workers each draw their own share of a clip, so no frame may lean on the one before it."""
    value = clip(WIDE_THEN_CLOSE, "1x1", look, title="Moon", sourceTag="Houston", visuals={"v1": {"src": "visual.jpg", "w": 1920, "h": 1080}})
    value["shots"] = [{"from": 0, "to": 2, "idx": 0, "layout": "solo", "label": {"name": "A guest", "role": "Astronaut"}},
                      {"from": 2, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    code = """
      const out = {};
      for (const f of ORDER) { await window.seek(f/30);
        out[f] = ['hook', 'kicker', 'pill', 'cap', 'label', 'credit'].map(id => $(id).style.display === 'none' || $(id).style.opacity === 0 || id === 'credit' && !$(id).textContent ? null
          : [$(id).style.opacity, $(id).style.top, $(id).style.left, $(id).innerHTML, $(id).textContent]); }
      console.log(JSON.stringify(out));
    """
    frames = list(range(0, 200, 7))
    assert scene(value, code.replace("ORDER", json.dumps(frames))) == scene(value, code.replace("ORDER", json.dumps(frames[::-1])))


@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5", "16x9"])
@pytest.mark.parametrize("look", [*LOOKS, "newsroom", "zing", "swiss"])
def test_random_scenes_keep_every_title_off_every_face(look, shape):
    """The title is never on a face, never moves, and is only left out where no place would have held it."""
    import random
    for seed in range(6):
        rng = random.Random(f"{look}{shape}{seed}")
        people = [(rng.uniform(.02, .75), rng.uniform(.02, .7), rng.uniform(.08, .3), rng.uniform(-.02, .02)) for _ in range(rng.randint(1, 5))]
        cut = rng.uniform(1, 5)

        def faces(t):
            seen = people if t < cut else people[:1]
            return [[min(.9, max(0, x+dx*t)), y, min(1, max(.02, x+dx*t+h*.6)), min(1, y+h)] for x, y, h, dx in seen]
        W, H = render.SHAPES[shape]
        case = dict(src=(W, H), cams=[{"from": 0, "to": 8, "mode": "wide", "faces": 3}], faces=faces)
        value = clip(case, shape, look, title=rng.choice(["Moon", "How astronauts train for the <b>moon</b>"]))
        value["titleFaces"] = [faces(f/30) for f in range(240)]
        if look in ("zing", "swiss"):
            value["hookUntil"] = 3
        states = scene(value, SEEN)
        strip = look == "newsroom"
        if strip and shape != "16x9":
            continue                                     # its strip is over the picture, not on it
        up = [s for s in states if s["title"]]
        for s in up:
            for face in s["faces"]:
                assert not hit(s["title"], face), (seed, s["t"], s["title"], face)
        assert len({json.dumps(s["title"]) for s in up}) <= 1, seed
        planned, window = scene(value, "console.log(JSON.stringify(STYLE ? [headlineLayout().strip ? 9 : headlineLayout().until, HEADLINE_UNTIL] : [pillPlace().until, D.hookUntil]));")
        if planned >= window:
            continue
        low, high, w, h, left, hold, blocks = scene(value, """
          const S = STYLE ? headlineShape(.7) : null, tall = ASPECT === '9x16', k = SH9/1920;
          const w = S ? S.width : 900, h = S ? S.height+S.above : 60;
          const all = STYLE ? [] : pillFrames(h).frames.map(at => at && at.hard);
          for (let f=0; STYLE && f<Math.min(HEADLINE_UNTIL, D.duration)*30-1e-6; f++) { const t = f/30, shot = shotAt(t);
            all.push(forTitle(inTheWay(t, shot, geometry(shot.layout)), captionBlock(t)).hard); }
          console.log(JSON.stringify([tall ? 150 : 40*lookScale(), tall ? 1440 : SH9-40*lookScale(), w, h, STYLE ? 72*SW/1080 : 90, readTime(headlineText()), all]));
        """)
        if not any(blocks):
            continue
        need = blocks[:max(round(planned*30)+1, math.ceil(hold*30))]      # what a longer stay would have had to clear
        for y in range(math.ceil(low), int(high-h), 6):
            for x in range(math.ceil(left), int(W-left-w), 6):
                r = [x, y, x+w, y+h]
                assert any(hit(r, b) for frame in need for b in frame or []), (seed, "a title fits at", r)


def test_newsroom_looks_past_the_title_only_until_its_strip_cannot_stay(tmp_path, monkeypatch):
    looked = []

    def detect(files):
        looked.extend(files)
        return [[[.4, .02 if int(p.stem) == 400 else .5, .5, .7]] for p in files]

    monkeypatch.setattr(render, "detect_faces", detect)
    shots = [{"from": 0, "to": 60, "layout": "solo"}]
    stop = render.under_strip([1920, 1080], shots)
    got = render.title_faces(tmp_path, 5.5, 1800, 60, stop)
    assert 400 <= len(got) == len(looked) < 600
    assert len(render.title_faces(tmp_path, 5.5, 1800, 60, render.under_strip([1920, 1080], [{**shots[0], "layout": "split"}]))) == 1800
    assert len(render.title_faces(tmp_path, 5.5, 1800)) == 165


def test_title_stays_as_long_as_a_narrow_gap_allows():
    """The gap is too narrow for the grid and closes at four seconds. The grid alone gives up at two."""
    case = dict(src=(1080, 1080), cams=NOBODY["cams"], faces=lambda t: [] if t < 2 else
                [[0, 0, .3211, 1], [.5012, 0, 1, 1]] if t < 4 else [[0, 0, 1, 1]])
    up = check(scene(clip(case, "1x1", title="Moon"), SEEN))
    assert len(up) == 120


@pytest.mark.parametrize("shape", ["1x1", "4x5"])
def test_hook_pill_stays_off_a_page_shown_whole(shape):
    value = clip(NOBODY, shape, "zing", title="Moon", visuals={"v1": {"src": "v.jpg", "w": 1080, "h": 900, "fit": "contain", "page": True, "credit": "NASA"}})
    value.update(hookUntil=3, shots=[{"from": 0, "to": 8, "idx": 0, "layout": "split", "visual": "v1"}])
    page = scene(value, "const s = shotAt(1), b = visualBox(geometry(s.layout), s, true); console.log(JSON.stringify([b.y0, b.y1]));")
    y, end = scene(value, "const at = pillPlace(); console.log(JSON.stringify([[at.y, at.y+$('pill').offsetHeight*at.shrink], at.until]));")
    assert end in (0, 3) and (not end or y[1] <= page[0] or y[0] >= page[1])


def test_hook_pill_stays_off_the_credit_of_a_picture_behind_the_speaker():
    value = clip(NOBODY, "1x1", "zing", title="Moon", mattesDir="matte", visuals={
        "v1": {"src": "v.jpg", "w": 1080, "h": 900, "credit": "Photo by the National Aeronautics and Space Administration, Johnson Space Center"}})
    value.update(hookUntil=3, shots=[{"from": 0, "to": 8, "idx": 0, "layout": "front", "visual": "v1"}])
    title, credit, end = scene(value, """
      await window.seek(1);
      const p = $('pill'), w = p.firstChild.offsetWidth, x = SW/2+(parseFloat(p.style.left) || 0), y = parseFloat($('credit').style.top), at = pillPlace();
      console.log(JSON.stringify([[x-w/2, parseFloat(p.style.top), x+w/2, parseFloat(p.style.top)+p.offsetHeight],
        [SW-18-textWidth(D.visuals.v1.credit, 18, 'Inter', 600)-24, y, SW-18, y+32], at.until]));
    """)
    assert end == 3 and not hit(title, credit)
