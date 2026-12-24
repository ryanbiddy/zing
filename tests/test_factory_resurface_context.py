from __future__ import annotations

import socket
import urllib.request

import pytest

from myzing.factory import judge, pipeline, provenance, receipt, render, review
from test_factory_caption_faces import data, scene
from test_factory_looks import scene as look_scene

LABEL = "Lee Sample on Test Show, April 2020"


@pytest.fixture(autouse=True)
def offline(monkeypatch, zing_workspace):
    def refuse(*args, **kwargs):
        raise AssertionError("unmocked external operation")
    monkeypatch.setattr(judge.subprocess, "run", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(urllib.request, "build_opener", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)


@pytest.fixture
def clip(tmp_path):
    project = tmp_path / "project"
    d = project / "clip01"
    pipeline._write(project / "source.json", {"name": "An engine test", "date": "2020-04-03", "tag": "Test Show, April 2020",
                                             "on_screen_context": LABEL, "rights": "public-domain"})
    pipeline._write(project / "factory.json", {"pack": "zing", "rights": "public-domain"})
    pipeline._write(project / "moments.json", {"moments": [{"hook": "An engine test", "start": 20, "end": 24}]})
    pipeline._write(d / "plan.json", {"hook": "An engine test", "shots": [{"from": 0, "layout": "solo"}], "visuals": {}})
    pipeline._write(d / "words.json", {"duration": 4, "words": [{"w": "Engine.", "os": 0, "oe": 4}]})
    pipeline._write(d / "cams.json", {"frames": 120, "size": [1920, 1080], "cams": []})
    return d


def test_context_reaches_render_receipt_and_review(clip):
    value = render.scene_data(clip, "9x16", "zing", parallax=False, front=False, sharpen=False)
    assert value["sourceTag"] == value["onScreenContext"] == LABEL
    added = receipt.added(clip)
    assert added["on_screen_context"] == LABEL and added["original_date"] == "2020-04-03"
    assert added["rights"] == "public-domain"
    assert added["source_context"] == {"from": 0, "to": added["duration"], "text": LABEL}  # the whole rendered clip
    assert added["share"] == 0  # a source label does not inflate the graphic coverage
    (clip / "clip.mp4").write_bytes(b"test")
    page = review.build(clip.parent).read_text(encoding="utf-8")
    assert LABEL in page and "2020-04-03" in page and "public domain" in page

    pipeline._write(clip / "words.json", {"duration": 12, "words": [{"w": "Hook.", "os": 0, "oe": 4.4},
                                                                    {"w": "End.", "os": 11, "oe": 12}]})
    pipeline._write(clip / "plan.json", {"hook": "An engine test", "shots": [
        {"from": 0, "layout": "solo"}, {"from": 4.4, "layout": "graphic",
         "graphic": {"kind": "story", "claim": "An engine test", "facts": []}}]})
    result = render.scene_data(clip, "16x9", "story", parallax=False, front=False, sharpen=False)
    card, = [s for s in result["shots"] if s.get("graphic", {}).get("kind") == "story"]
    archived = receipt.added(clip, pack=result["theme"])
    assert archived["by_kind"]["story"] > 0
    assert archived["source_context"]["hidden_during_story"] == [{"from": card["from"], "to": card["to"]}]


def test_context_extends_an_existing_credit_without_repeating_show_and_date(clip):
    assert provenance.scene(clip.parent)["sourceTag"] == LABEL
    source = pipeline._read(clip.parent / "source.json")
    pipeline._write(clip.parent / "source.json", {**source, "tag": "Episode 12"})
    assert provenance.scene(clip.parent)["sourceTag"] == "Episode 12 · " + LABEL


@pytest.mark.parametrize("shape", ["9x16", "16x9"])
@pytest.mark.parametrize("theme", [{}, {"cap_y": .02, "tag_ink": "transparent", "tag_bg": "transparent"},
                                  {"cap_y": .02, "cap_style": "kinetic"},
                                  {"panel": {"size": .25}}, {"panel": {"size": .25, "brand": False}}])
def test_context_stays_for_every_frame_and_captions_avoid_it(shape, theme):
    value = data(shape=shape, theme=theme, onScreenContext=LABEL, sourceTag=LABEL)
    value["shots"] = [{"from": 0, "to": 1, "layout": "solo"},
                      {"from": 1, "to": 2, "layout": "graphic", "graphic": {"kind": "title", "text": "Engine"}},
                      {"from": 2, "to": 4, "layout": "split", "visual": "v1"}]
    value["words"] = [{"w": "Engine", "os": 0, "oe": 4}]
    states = scene(value, r'''
      const states = [];
      for (let frame=0; frame<120; frame++) {
        await window.seek(frame/30);
        const tag = $('srctag'), cap = $('cap');
        const stroke = TH0.cap_stroke_w ?? (CAP_DEFAULT ? 7 : 0);
        const pop = +cap.style.transform.match(/scale\(([^)]+)\)/)[1];
        const h = (cap.offsetHeight+stroke*2)*Math.max(1,CAP_SCALE)*pop;
        const center = parseFloat(cap.style.top) + (ASPECT === '9x16' || CAP.y != null ? 0 : cap.offsetHeight/2);
        states.push({text:tag.textContent, display:tag.style.display,
          bottom:parseFloat(tag.style.top)+tag.offsetHeight, top:center-h/2, caption:cap.style.opacity,
          creditTop:parseFloat($('credit').style.top)});
      }
      await window.seek(0);
      states.push({text:$('srctag').textContent, display:$('srctag').style.display});
      console.log(JSON.stringify(states));
    ''')
    assert len(states) == 121
    assert all(state["text"] == LABEL and state["display"] != "none" for state in states)
    assert all(state["top"] >= state["bottom"] for state in states[:-1] if state["caption"])
    assert states[90]["creditTop"] > states[90]["bottom"]


@pytest.mark.parametrize("shape", ["9x16", "16x9"])
def test_quote_moments_keep_the_context(shape):
    states = scene(data(shape=shape, onScreenContext=LABEL, sourceTag=LABEL,
                        quotes=[{"from": 0, "to": 2, "a": 0, "b": 2, "marks": []}]), '''
      const states = [];
      for (const t of [0,.5,1,1.9,2.1,3.9]) {
        await window.seek(t);
        const tag = $('srctag'), quote = $('quote');
        states.push({text:tag.textContent, display:tag.style.display, quote:quote.style.display,
          top:parseFloat(quote.style.top)-quote.offsetHeight/2, bottom:parseFloat(tag.style.top)+tag.offsetHeight});
      }
      console.log(JSON.stringify(states));
    ''')
    assert all(state["text"] == LABEL and state["display"] != "none" for state in states)
    assert all(state["top"] >= state["bottom"] for state in states if state["quote"] != "none")


def test_required_label_has_its_own_readable_style():
    css = render.data_path("scene.html").read_text(encoding="utf-8").split("#srctag.required{", 1)[1].split("}", 1)[0]
    assert "color:#fff" in css and "background:rgba(5,12,36,.88)" in css
    assert "32px/1.25" in css and "overflow-wrap:anywhere" in css


@pytest.mark.parametrize("tag,want", [("", LABEL), ("Test Show, April 2020", LABEL),
                                    ("Episode 12", "Episode 12 · " + LABEL)])
def test_scene_keeps_the_context_when_extending_a_source_tag(tag, want):
    state = scene(data(onScreenContext=LABEL, sourceTag=tag), '''
      await window.seek(0);
      console.log(JSON.stringify($('srctag').textContent));
    ''')
    assert state == want


@pytest.mark.parametrize("shape", ["9x16", "16x9"])
@pytest.mark.parametrize("pack", ["desk", "editorial", "newsroom", "pop", "story"])
def test_archive_label_clears_opening_and_returns_after_story(shape, pack):
    value = data(shape=shape, theme=render.theme(pack), onScreenContext=LABEL, sourceTag=LABEL,
                 headlineUntil=4.4, duration=10, shots=[
                     {"layout": "solo", "from": 0, "to": 4.4},
                     {"layout": "graphic", "from": 4.4, "to": 8, "graphic":
                         {"kind": "story", "claim": "Engine test", "facts": []}},
                     {"layout": "solo", "from": 8, "to": 10}])
    values = look_scene(value, """
      const result = [];
      for (const t of [0, 4.39, 4.4, 8, 5, 0]) {
        await window.seek(t);
        const tag = $('srctag');
        result.push({text:tag.textContent, display:tag.style.display, headline:headlineLayout().top,
          bottom:parseFloat(tag.style.top) + tag.offsetHeight, caption:parseFloat($('cap').style.top)});
      }
      console.log(JSON.stringify(result));
    """)
    assert [r["display"] for r in values] == ["", "", "none", "", "none", ""]
    for r in (values[0], values[1], values[3], values[5]):
        assert r["text"] == LABEL
        assert r["bottom"] < r["headline"]
        if pack == "pop":
            assert r["bottom"] < r["caption"]


@pytest.mark.parametrize("shape", ["9x16", "16x9"])
def test_archive_label_and_generated_scene_disclosure_clear_pop(shape):
    value = data(shape=shape, theme=render.theme("reenact"), onScreenContext=LABEL, sourceTag=LABEL,
                 scenes=[{"id": "s1", "attachment": {"kind": "generated", "src": "still.png",
                                                      "width": 720, "height": 1280}}],
                 shots=[{"layout": "scene", "scene": "s1", "from": 0, "to": 4}])
    bottom, top, height, caption, display = look_scene(value, """
      await window.seek(0);
      const tag = $('srctag'), ai = $('sceneTag');
      console.log(JSON.stringify([parseFloat(tag.style.top) + tag.offsetHeight, parseFloat(ai.style.top),
        ai.offsetHeight, parseFloat($('cap').style.top), [tag.style.display, ai.style.display]]));
    """)
    assert display == ["", "block"]
    assert bottom < top < top + height < caption


CLOSE = {"cy": .3, "fh": .45}   # a close-up whose brows reach the label when the speaker fills the frame
LISTS = {"kind": "list", "title": "Parts", "items": [{"text": f"Part {i}"} for i in range(6)]}
FUNNEL = {"kind": "funnel", "title": "Parts", "rows": [{"value": 90 - i, "label": "Part"} for i in range(6)]}
TALL = {"v1": {"src": "page.jpg", "w": 900, "h": 1600, "fit": "contain", "page": True}}


def label_layout(value, times, run=scene):
    """The label and everything drawn near the top of the frame, in frame pixels."""
    return run(value, r"""
      const out = [];
      for (const t of TIMES) {
        await window.seek(t);
        const tag = $('srctag'), px = (el, k) => parseFloat(el.style[k]) || 0;
        const {shot, layout} = captionState(t), G = geometry(layout), cam = camAt(t), items = {};
        if (+$('hook').style.opacity && G.hook === 'header') items.hook = [px($('hook'), 'top'), px($('hook'), 'top')+240];
        if (+$('pill').style.opacity) items.pill = [px($('pill'), 'top')-3, px($('pill'), 'top')+63];
        if (STYLE && +$('hook').style.opacity) items.headline = [headlineLayout().top, headlineLayout().bottom];
        if ($('label').style.display === 'block') items.name = [px($('label'), 'top'), px($('label'), 'top')+60];
        const cap = $('cap');
        if (+cap.style.opacity) items.caption = [px(cap, 'top')-(cap.style.transform.includes('-50%') ? 60 : 0), px(cap, 'top')+60];
        if (G.gfx && !STYLE) {
          const [, y, s] = $('gfxIn').style.transform.match(/-?[\d.]+/g).map(Number);
          const tops = [...$('gfxIn').innerHTML.matchAll(/class="(?:g-title|g-item|g-num|g-lab|row)" style="top:([\d.]+)px/g)].map(m => +m[1]);
          if (shot.graphic.kind === 'counter') tops.push(120);   // the title's place in the stylesheet
          items.graphic = [G.gfx.y+y+s*Math.min(...tops), G.gfx.y+y+s*(Math.max(...tops)+40)];
        }
        const page = visualBox(G, shot, true);
        if (page) { const [, y, s] = $('topImg').style.transform.match(/-?[\d.]+/g).map(Number);
          items.page = [G.top.y+px($('topWin'), 'top')+y, G.top.y+px($('topWin'), 'top')+y+1600*s]; }
        if (G.spk && !G.front && cam.fh) {
          const [, y, s] = $('spkImg').style.transform.match(/-?[\d.]+/g).map(Number), ih = D.srcSize[1];
          items.face = [G.spk.y+y+(cam.cy-.6*cam.fh)*ih*s, G.spk.y+y+(cam.cy+.6*cam.fh)*ih*s];
        }
        out.push({t, top:px(tag, 'top'), bottom:px(tag, 'top')+tag.offsetHeight, display:tag.style.display, items});
      }
      console.log(JSON.stringify(out));
    """.replace("TIMES", str(times)))


@pytest.mark.parametrize("shape,size,top", [("9x16", (1080, 1920), 150), ("9x16", (720, 1280), 100),
    ("9x16", (2160, 3840), 300), ("16x9", (1920, 1080), 18), ("1x1", (1080, 1080), 18)])
def test_the_label_starts_at_the_caption_safe_line_in_9x16_only(shape, size, top):
    value = data(shape=shape, onScreenContext=LABEL, sourceTag=LABEL)
    value["W"], value["H"] = size
    assert label_layout(value, [0, 2])[0]["top"] == top
    value["onScreenContext"] = ""   # an ordinary source credit stays where it was
    assert scene(value, "await window.seek(0); console.log($('srctag').style.top.slice(0, -2));") == (20 if shape == "9x16" else 18)


SOLO = {"layout": "solo", "label": {"name": "Lee Sample", "role": "Engineer"}}
SPLIT = {"layout": "split", "visual": "v1"}


@pytest.mark.parametrize("need,shot,theme,extra", [
    ("hook", SOLO, {}, {}), ("name", SOLO, {"cap_y": .15}, {}), ("caption", SOLO, {"cap_y": .02}, {}),
    ("face", SOLO, {"solo_fill": True}, {}), ("face", SOLO, {"panel": {"size": .2}}, {}),
    ("pill", SPLIT, {"split": "speaker-top"}, {}), ("face", SPLIT, {"split": "speaker-top"}, {}),
    ("page", SPLIT, {}, {"visuals": TALL}), ("page", SPLIT, {"cutaway": "full"}, {"visuals": TALL}),
    ("face", SOLO, {}, {"quotes": [{"from": 0, "to": 3, "a": 0, "b": 2, "marks": []}]}),
    ("graphic", {"layout": "graphic", "graphic": LISTS}, {}, {}),
    ("graphic", {"layout": "graphic", "graphic": FUNNEL}, {}, {}),
    ("graphic", {"layout": "graphic", "graphic": {"kind": "counter", "title": "Parts", "value": 9}}, {}, {}),
])
def test_nothing_else_is_drawn_over_the_9x16_label(need, shot, theme, extra):
    value = data(theme=theme, cam=CLOSE, onScreenContext=LABEL, sourceTag=LABEL, hookUntil=3,
                 shots=[{"from": 0, "to": 4, **shot}], **extra)
    seen = set()
    for state in label_layout(value, [0, .5, 1, 2, 2.9, 3.5]):
        assert state["top"] == 150 and state["display"] != "none"
        for name, (top, bottom) in state["items"].items():
            seen.add(name)
            assert top >= state["bottom"] or bottom <= state["top"], (name, state)
        items = state["items"]
        if "hook" in items and "face" in items:
            assert items["face"][0] >= items["hook"][1]
        if "graphic" in items:
            assert items["graphic"][1] <= 960
    assert need in seen


@pytest.mark.parametrize("pack", ["desk", "editorial", "newsroom", "pop", "story"])
@pytest.mark.parametrize("cam", [CLOSE, {"cy": .5, "fh": .7}])
def test_look_packs_keep_the_9x16_label_off_the_headline_and_face(pack, cam):
    value = data(theme=render.theme(pack), cam=cam, onScreenContext=LABEL, sourceTag=LABEL, headlineUntil=2,
                 shots=[{"from": 0, "to": 4, "layout": "solo", "label": SOLO["label"]}])
    states = label_layout(value, [0, 1, 1.9, 2.5, 3.5], look_scene)
    for state in states:
        assert state["top"] == 150
        for name, (top, bottom) in state["items"].items():
            assert top >= state["bottom"] or bottom <= state["top"], (name, state)
    assert "headline" in states[0]["items"] and "face" in states[0]["items"]


def test_a_face_clear_of_the_label_keeps_the_full_frame():
    boxes = scene(data(theme={"solo_fill": True}, cam={"cy": .5, "fh": .3}, onScreenContext=LABEL, sourceTag=LABEL),
                  "await window.seek(0); console.log(JSON.stringify(geometry('solo').spk));")
    assert boxes == {"x": 0, "y": 0, "w": 1080, "h": 1920}
