"""Captions stay off words already in the picture, and off a photo's credit line."""
from __future__ import annotations

import json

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
    value = clip("desk", "9x16", [{"from": 0, "to": 3, **FACE}, {"from": 3, "to": 5, **POST}, {"from": 5, "to": 8, **FACE}])
    states = run(value, TIMES)
    starts = scene(value, "prepareBand(); console.log(JSON.stringify(groups.map(g => W[g[0]].os)));")
    phrase = [max((s for s in starts if s <= t), default=0) for t in TIMES]   # a phrase that meets the post keeps one row over the cut
    away = {p for p, t in zip(phrase, TIMES) if not 3 <= t < 5} - {p for p, t in zip(phrase, TIMES) if 2.6 <= t < 5}
    assert len(away) >= 2 and max(away) > 5
    assert all(a["caption"] == b["caption"] for p, a, b in zip(phrase, home, states) if p in away)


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


# What the third review found, each as its own case, then a search over random scenes.

ROWS = r"""
  const out = [];
  for (let f=0; f<D.duration*30; f++) { const t = f/30, shot = shotAt(t); if (shot.layout === 'graphic') continue;
    let box, key;
    if (STYLE) { const b = captionBlock(t), pad = 28*lookScale(); if (!b) continue;
      box = [b[0]+pad, b[1]+pad, b[2]-pad, b[3]-pad]; key = POP ? popState(t).page[0].from : bandCue(t).from; }
    else { const now = captionState(t); if (!now.show || !now.visible) continue;
      const cap = $('cap'), {cy, centered} = captionPlace(now.gi, now.G, shot, t), h = cap.offsetHeight, w = cap.firstChild.offsetWidth, mid = cy+(centered ? 0 : h/2);
      box = [(SW-w)/2, mid-h/2, (SW+w)/2, mid+h/2]; key = now.gi; }
    const way = inTheWay(t, shot, geometry(shot.layout));
    out.push({t, key, box, words:way.words, faces:way.faces, solid:[...way.rest, ...(way.card ? [way.card] : [])], cam:D.cams.indexOf(camAt(t)), shot:shot.idx, H:SH9}); }
  console.log(JSON.stringify(out));
"""


def over(a, b, slack=2):
    return a[0] < b[2]-slack and a[2] > b[0]+slack and a[1] < b[3]-slack and a[3] > b[1]+slack


def places(rows):
    """The rows each phrase was drawn at, and the cameras it was drawn over."""
    got = {}
    for r in rows:
        got.setdefault(r["key"], []).append((round(r["box"][1]), r["cam"], r["shot"]))
    return got


@pytest.mark.parametrize("look", ["desk", "pop"])
def test_a_caption_does_not_leave_the_words_for_a_face(look):
    """The words fill the usual row, and the nearest free row below or above them is somebody's face."""
    value = clip(look, "9x16", [{"from": 0, "to": 8, **POST, "text_box": [.36, .5, .64, .84], "faces": 1}])
    value["titleFaces"] = [[[.4, .3, .6, .49]]]*240
    rows = scene(value, ROWS)
    assert rows
    for r in rows:
        assert not any(over(r["box"], b) for b in r["words"]+r["faces"]), r


@pytest.mark.parametrize("look", ["desk", "story", "editorial", "pop"])
def test_a_gap_above_the_words_is_found_when_the_clip_has_a_photo_card(look):
    shots = [{"from": 0, "to": 5, "idx": 0, "layout": "solo"}, {"from": 5, "to": 8, "idx": 1, "layout": "split", "visual": "v1"}]
    value = clip(look, "9x16", [{"from": 0, "to": 8, **POST, "text_box": [.36, .3, .64, .84]}], shots,
                 visuals={"v1": {"src": "v.jpg", "w": 1600, "h": 900, "card": True, "credit": "Screenshot: nasa.gov"}})
    rows = [r for r in scene(value, ROWS) if r["t"] < 4]
    assert rows and not any(over(r["box"], b) for r in rows for b in r["words"])


@pytest.mark.parametrize("look", ["desk", "pop", "zing"])
def test_a_phrase_keeps_one_row_over_a_cut(look):
    cams = [{"from": 0, "to": .6, **FACE}, {"from": .6, "to": 8, **POST, "text_box": [.36, .55, .64, .75]}]
    seen = list(places(scene(clip(look, "9x16", cams), ROWS)).values())
    assert len({cam for _, cam, _ in seen[0]}) == 2                # the first phrase is up over the cut
    for phrase in seen:
        assert len({y for y, _, _ in phrase}) == 1, phrase


def test_a_phrase_moves_only_at_a_cut_and_only_when_no_row_would_do():
    """Words over the lower half, then words over the upper half: no row is clear of both, each half has one."""
    cams = [{"from": 0, "to": 2, **POST, "text_box": [.36, .45, .64, .9]}, {"from": 2, "to": 8, **POST, "text_box": [.36, .05, .64, .52]}]
    rows = scene(clip("desk", "9x16", cams), ROWS)
    assert not any(over(r["box"], b) for r in rows for b in r["words"])
    for seen in places(rows).values():
        for (y, cam, _), (y2, cam2, _) in zip(seen, seen[1:]):
            assert y == y2 or cam != cam2


@pytest.mark.parametrize("look", ["desk", "pop"])
def test_an_older_clip_that_only_knows_there_are_words_is_still_drawn(look):
    old = {k: v for k, v in POST.items() if k != "text_box"}
    rows = scene(clip(look, "9x16", [{"from": 0, "to": 8, **old}]), ROWS)
    assert rows and all(150 <= r["box"][1] and r["box"][3] <= 1600 for r in rows)


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("look", ["desk", "story", "editorial", "pop"])
def test_random_scenes_keep_captions_off_words_when_a_row_is_free(look, shape):
    """No caption on words, a card or a stranger's face while a row clear of all of them exists for the whole phrase."""
    import random
    for seed in range(8):
        rng = random.Random(f"{look}{shape}{seed}")

        def cam(a, b):
            if rng.random() < .3:
                return {"from": a, "to": b, "mode": "face", "cx": rng.uniform(.3, .7), "cy": rng.uniform(.2, .45), "fh": rng.uniform(.1, .25)}
            top, left = rng.uniform(.05, .7), rng.uniform(.02, .5)
            return {"from": a, "to": b, "mode": "wide", "faces": 0, "text": True, "text_box": [left, top, left+rng.uniform(.2, .45), min(.98, top+rng.uniform(.1, .5))]}
        cut, card = rng.uniform(1, 4), rng.random() < .4
        shots = [{"from": 0, "to": 4.5, "idx": 0, "layout": "solo"}, {"from": 4.5, "to": 8, "idx": 1, "layout": "split" if card else "solo", "visual": "v1"}]
        value = clip(look, shape, [cam(0, cut), cam(cut, 8)], shots, visuals={"v1": {"src": "v.jpg", "w": 1600, "h": 900, "card": True, "credit": "Screenshot: nasa.gov"}})
        rows = scene(value, ROWS)
        assert rows
        for key, seen in places(rows).items():
            for (y, c, s), (y2, c2, s2) in zip(seen, seen[1:]):
                assert y == y2 or (c, s) != (c2, s2), (seed, key)
        for key in places(rows):
            mine = [r for r in rows if r["key"] == key]
            hits = [r for r in mine if any(over(r["box"], b) for b in r["words"]+r["solid"])]
            if not hits:
                continue
            H, tall = mine[0]["H"], mine[0]["box"][3]-mine[0]["box"][1]
            low, high = (150, 1575) if shape == "9x16" else (40*H/1920, H-24*H/1920)
            pad = 45*H/1920                               # the room its lines take over the ink, and a little air
            for y in range(int(low+pad), int(high-tall-pad), 5):
                box = [mine[0]["box"][0], y-pad, mine[0]["box"][2], y+tall+pad]
                assert any(over(box, b, 0) for r in mine for b in r["words"]+r["solid"]+r["faces"]), (seed, key, y, hits[0])


LAYOUT_ROWS = """
  const out = [];
  for (let f=0; f<D.frames; f++) { const t = f/30, now = captionState(t); if (!now.visible) continue;
    await window.seek(t); const cap = $('cap'), centered = ASPECT === '9x16' || CAP.y != null, h = cap.offsetHeight, top = parseFloat(cap.style.top)-(centered ? h/2 : 0);
    const way = inTheWay(t, now.shot, now.G), x0 = (SW-cap.firstChild.offsetWidth)/2, x1 = SW-x0;
    out.push({gi:now.gi, t, top, h, layout:now.layout, words:way.words.filter(b => b[2] > x0 && b[0] < x1).map(b => [b[1], b[3]])}); }
  console.log(JSON.stringify(out));
"""


def tops_of(states):
    got = {}
    for s in states:
        got.setdefault(s["gi"], []).append(round(s["top"], 1))
    return got


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("pack", ["zing", "launch", "swiss", "documentary"])
@pytest.mark.parametrize("first,second", [([.15, .62, .85, .96], [.15, .02, .85, .38]), ([.15, .02, .85, .38], [.15, .62, .85, .96]),
                                          ([.2, .4, .8, .6], [.2, .4, .8, .6]), ([.2, .7, .8, .85], None), (None, [.2, .5, .8, .75])])
def test_stepping_off_words_never_adds_a_jump_at_a_layout_change(pack, shape, first, second):
    def made(a, b):
        value = clip(pack, shape, [{"from": 0, "to": 2, **POST, "text_box": a}, {"from": 2, "to": 6, **POST, "text_box": b}],
                     [{"from": 0, "to": 2, "idx": 0, "layout": "solo"}, {"from": 2, "to": 6, "idx": 1, "layout": "split", "visual": "v1"}],
                     visuals={"v1": {"src": "v.jpg", "w": 1600, "h": 900, "credit": "A. Person / National Archive"}})
        value.update(duration=6, frames=180, words=[{"w": w, "os": o, "oe": o+.3} for w, o in (("Hello", 1.0), ("there", 1.5), ("now", 2.0))])
        for cam in value["cams"]:
            if cam["text_box"] is None:
                del cam["text_box"], cam["text"]
        return scene(value, LAYOUT_ROWS)
    plain, states = tops_of(made(None, None)), made(first, second)
    assert states
    for gi, tops in tops_of(states).items():
        usual = plain[gi]
        jumps, before = (sum(abs(a-b) > .5 for a, b in zip(row, row[1:])) for row in (tops, usual))
        assert jumps <= before, (tops, usual)
    for s in states:
        assert all(s["top"]+s["h"] <= top or s["top"] >= foot for top, foot in s["words"]), s
