"""A clip says where it is from on screen, with or without a short tag."""
from __future__ import annotations

import html
import json
import re

import pytest

from myzing.factory import pipeline, render
from test_factory_caption_craft import words
from test_factory_caption_faces import data
from test_factory_looks import scene

NAME = "NASA, Houston We Have a Podcast, Ep. 136"


LONG = ("Building a company that lasts: a very long conversation about hiring, money, patience, luck and the "
        "years nobody sees, recorded live in San Francisco with friends")
LONGER = ("The Psychology of Money: How to Build Wealth, Avoid Common Mistakes, and Make Better Financial Decisions "
          "with Morgan Housel, Author of Same as Ever | The Personal Finance Podcast, Episode 487")
FITS = ["Antidisestablishmentarianism explained slowly", "\u6211\u4eec\u5982\u4f55\u5728\u706b\u661f\u4e0a\u5efa\u7acb\u7b2c\u4e00\u5ea7\u57ce\u5e02\u4ee5\u53ca\u4e3a\u4ec0\u4e48\u8fd9\u5f88\u91cd\u8981", LONG, NAME, LONGER]


def glyph(c):
    """About as wide as the bundled bold font draws it, as a share of the type size."""
    return 1.0 if c in "WM\u2026" or ord(c) > 0x2e7f else .3 if c in " il1,.:'" else .72 if c.isupper() else .6


def measured(value, code):
    """The scene with letters that have different widths, so a line that fits by count can still be too wide."""
    return scene(value, """
      const plain = document.createElement;
      const share = c => 'WM\u2026'.includes(c) || c.codePointAt(0) > 0x2e7f ? 1 : " il1,.:'".includes(c) ? .3 : c !== c.toLowerCase() ? .72 : .6;
      document.createElement = name => name === 'canvas' ? {getContext:() => ({font:'', measureText(s) {
        return {width:[...s].reduce((sum, c) => sum+share(c), 0)*parseFloat(this.font.match(/[\\d.]+px/)[0])};}})} : plain(name);
    """ + code)


def drawn(markup):
    """Every line of text drawn: left edge, right edge, baseline, size, words."""
    out = []
    for x, y, size, anchor, text in re.findall(
            r'<text x="([\d.]+)" y="([\d.]+)"[^>]*font-size="([\d.]+)"[^>]*text-anchor="(\w+)"[^>]*>([^<]*)<', markup):
        width = sum(map(glyph, html.unescape(text)))*float(size)
        left = float(x)-(width/2 if anchor == "middle" else 0)
        out.append((left, left+width, float(y), float(size), html.unescape(text)))
    return out


def texts(markup):
    return " ".join(re.findall(r"<text[^>]*>([^<]*)<", markup))


@pytest.mark.parametrize("source,label", [
    ({"media": "/a/ep136.mp4", "name": NAME, "tag": ""}, {"sourceTag": "", "sourceName": NAME}),
    ({"media": "/a/ep136.mp4", "name": NAME, "tag": "@NASA"}, {"sourceTag": "@NASA"}),
    ({"media": "/a/ep136.mp4", "name": "ep136", "tag": ""}, {"sourceTag": ""}),         # only a file name: say nothing
    ({"media": "C:\\a\\ep136.mp4", "name": "ep136"}, {"sourceTag": ""}),
    ({"media": "/a/The Daily.mp4", "name": "The Daily", "tag": "", "named": True}, {"sourceTag": "", "sourceName": "The Daily"}),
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
    assert name in " ".join(texts(got[0]).split()) and "full episode" in texts(got[0]).lower()
    for x, y, size, anchor, text in re.findall(
            r'<text x="([\d.]+)" y="([\d.]+)"[^>]*font-size="([\d.]+)"[^>]*text-anchor="(\w+)"[^>]*>([^<]*)<', got[0]):
        assert float(y) < got[2] * .9 and float(size) >= 12


def test_a_tag_still_wins_and_nothing_is_invented():
    shots = [{"from": 0, "to": 3, "layout": "graphic", "graphic": {"kind": "endcard", "name": "A guest"}}]
    code = "await window.seek(1); console.log(JSON.stringify($('gfxIn').innerHTML));"
    tagged = scene(data(theme=render.theme("desk"), sourceTag="@NASA", shots=shots), code)
    assert "Full episode: @NASA podcast" in texts(tagged)
    assert "Full episode" not in texts(scene(data(theme=render.theme("desk"), shots=shots), code))


@pytest.mark.parametrize("name,line", [("The Daily", "The Daily"), (NAME, NAME)])
def test_packs_with_a_source_line_show_the_name_on_one_line(name, line):
    got = scene(data(theme=render.theme("zing"), sourceName=name),
                "await window.seek(1); console.log(JSON.stringify([$('srctag').textContent, $('srctag').style.display]));")
    assert got == [line, ""]
    got = scene(data(theme=render.theme("editorial"), sourceName=name),
                "await window.seek(1); console.log(JSON.stringify($('kicker').innerHTML));")
    assert line.upper() in texts(got)


@pytest.mark.parametrize("shape", ["9x16", "1x1", "4x5", "16x9"])
@pytest.mark.parametrize("look", ["desk", "pop", "story", "editorial", "newsroom"])
@pytest.mark.parametrize("name", FITS + ["W"*32, "WWWWWWW MMMMMMM WWWWWWW MMMMMMM WWWWWWW", "x"*400, "\u7a7a"*300,
                                         "word "*160, "l"*24 + " " + "L"*24, "1j"*20])
def test_the_whole_name_is_on_the_end_card_and_every_line_stays_inside(look, shape, name):
    cards = [{"from": 0, "to": 2, "layout": "solo"},
             {"from": 2, "to": 4, "layout": "graphic", "graphic": {"kind": "endcard", "name": "A guest"}}]
    line, card, W, H = measured(data(shape=shape, theme=render.theme(look), sourceName=name, shots=cards), """
      await window.seek(1); const line = $('kicker').style.display === 'none' ? '' : $('kicker').innerHTML;
      await window.seek(3); console.log(JSON.stringify([line, $('gfxIn').innerHTML, SW, SH9]));
    """)
    scale = H/1080 if shape == "16x9" else min(W/1080, H/1920)
    for left, right, _, _, text in drawn(line):
        assert left >= 0 and right + 3*scale*len(text) <= W and text.count("\u2026") <= 1
    rows = drawn(card)
    at = next(i for i, row in enumerate(rows) if row[4].lower().startswith("full episode"))
    label, rows = rows[at], [row for row in rows[at+1:] if row[4] != "A guest"]
    foot = H*1440/1920 if shape == "9x16" else H-20*scale
    for left, right, y, size, text in rows:
        assert left >= 0 and right <= W and y + size*.25 <= foot and y - size*.75 >= label[2], (text, y, size)
    assert all(b[2]-a[2] >= a[3] for a, b in zip(rows, rows[1:]))
    shown = "".join(row[4] for row in rows).replace(" ", "")
    if name in FITS or not shown.endswith("\u2026"):
        assert shown == name.replace(" ", "")
        if name == FITS[0]:                  # a long word is drawn smaller, not broken in two
            assert " ".join(row[4] for row in rows) == name
    else:                                    # too long even at its smallest: cut once, at the very end
        assert shown.count("\u2026") == 1 and name.replace(" ", "").startswith(shown[:-1]) and len(shown) > 40


@pytest.mark.parametrize("look", ["zing", "launch"])
@pytest.mark.parametrize("name", FITS)
def test_one_line_places_cut_the_name_once(look, name):
    tag, W = measured(data(theme=render.theme(look), sourceName=name),
                      "await window.seek(1); console.log(JSON.stringify([$('srctag').textContent, SW]));")
    assert tag.count("\u2026") <= 1 and name.startswith(tag.rstrip("\u2026"))
    assert sum(map(glyph, tag))*22 <= W*.55
    if tag.endswith("\u2026") and " " in name[:len(tag)]:      # at a word
        assert re.match(r"\W", name[len(tag)-1:])


@pytest.mark.parametrize("name", FITS)
def test_a_headline_panel_keeps_the_name_between_its_rules(name):
    brand, W = measured(data(theme=render.theme("headline"), sourceName=name),
                        "await window.seek(1); console.log(JSON.stringify([$('panel').querySelector('.brand').textContent, SW]));")
    assert brand.count("…") <= 1 and sum(map(glyph, brand))*28 <= W-264
    assert name.lower().startswith(brand.rstrip("…").lower())


CARD = [{"from": 0, "to": 2, "layout": "solo"},
        {"from": 2, "to": 4, "layout": "graphic", "graphic": {"kind": "endcard", "name": "A guest"}}]


def test_a_tag_and_a_brand_text_are_never_shaped():
    code = "await window.seek(1); console.log(JSON.stringify($('panel').querySelector('.brand').textContent));"
    assert measured(data(theme=render.theme("headline"), sourceTag="W"*50, sourceName=NAME), code) == "W"*50
    own = render.theme("headline")
    own["panel"] = {**own["panel"], "brand_text": "M"*50}
    assert measured(data(theme=own, sourceName=NAME), code) == "M"*50


@pytest.mark.parametrize("name,letter", [
    ("\U0001f469\u200d\U0001f4bb"*400, "\U0001f469\u200d\U0001f4bb"), ("e\u0301"*2000, "e\u0301"),
    ("\U0001f1fa\U0001f1f8"*900, "\U0001f1fa\U0001f1f8"), ("-"*100, "-")],
    ids=["emoji", "accent", "flag", "dashes"])
def test_a_cut_never_splits_a_character_or_leaves_nothing(name, letter):
    tag, brand = (measured(data(theme=render.theme(look), sourceName=name), f"await window.seek(1); console.log(JSON.stringify({where}));")
                  for look, where in (("zing", "$('srctag').textContent"), ("headline", "$('panel').querySelector('.brand').textContent")))
    card = measured(data(theme=render.theme("desk"), sourceName=name, shots=CARD),
                    "await window.seek(3); console.log(JSON.stringify($('gfxIn').innerHTML));")
    rows = [html.unescape(t) for t in re.findall(r"<text[^>]*>([^<]*)<", card)]
    rows = rows[next(i for i, t in enumerate(rows) if t.startswith("Full episode"))+1:]
    for text in [tag, brand, *rows]:
        kept = text.rstrip("\u2026")
        assert kept and kept == letter*(len(kept)//len(letter)), ascii(text[-12:])


@pytest.mark.parametrize("name,want", [("Wait\u2026 " + "W"*50, "Wait\u2026"), ("\u2026 " + "W"*50, "\u2026 W+\u2026"),
                                       ("- " + "W"*50, "- W+\u2026")])
def test_a_name_that_already_has_an_ellipsis_gets_no_second_one(name, want):
    got = measured(data(theme=render.theme("zing"), sourceName=name),
                   "await window.seek(1); console.log(JSON.stringify($('srctag').textContent));")
    assert re.fullmatch(want, got), got


@pytest.mark.parametrize("name", ["W"*10000, "word "*2000, "\u7a7a"*10000], ids=["one word", "words", "chinese"])
def test_a_huge_name_costs_little_to_shape(name):
    read = measured(data(theme=render.theme("editorial"), sourceName=name, shots=CARD), """
      let read = 0; const before = document.createElement;
      document.createElement = name => { const el = before(name); if (name !== 'canvas') return el;
        const ctx = el.getContext(); return {getContext:() => ({set font(v) {ctx.font = v;}, get font() {return ctx.font;},
          measureText(s) {read += s.length; return ctx.measureText(s);}})}; };
      await window.seek(1); await window.seek(3); console.log(JSON.stringify(read));
    """)
    assert read < 1000*len(name), read      # measuring again for every letter dropped costs over 5,000 times the name


@pytest.mark.parametrize("name", ["\u2026", "\u2026\u2026", "\u2026"*80, "...", " . "])
@pytest.mark.parametrize("look", ["zing", "headline", "editorial", "desk", "newsroom"])
def test_a_name_of_only_dots_says_nothing(look, name):
    code = """const seen = []; for (const t of [1, 3]) { await window.seek(t);
      seen.push($('srctag').textContent, $('panel').querySelector('.brand').textContent, $('kicker').innerHTML, $('gfxIn').innerHTML); }
      console.log(JSON.stringify(seen));"""
    assert measured(data(theme=render.theme(look), sourceName=name, shots=CARD), code) == \
        measured(data(theme=render.theme(look), shots=CARD), code)


@pytest.mark.parametrize("name,label", [(None, {"sourceTag": ""}), ("The Daily", {"sourceTag": "", "sourceName": "The Daily"}),
                                        ("Another show", {"sourceTag": "", "sourceName": "Another show"})])
@pytest.mark.parametrize("file", ["The Daily.mp4", " The Daily.mp4"])
def test_a_given_name_shows_even_when_the_file_is_called_the_same(tmp_path, name, label, file):
    media = tmp_path / file
    media.write_bytes(b"x")
    for i, given in enumerate([name, name and f" {name} "]):
        pipeline.init(tmp_path / f"p{i}", media, name=given)
        assert render.source_label(tmp_path / f"p{i}/source.json") == label


@pytest.mark.parametrize("tag,line", [("NASA. " + "W"*50, "NASA.\u2026"), ("@NASA", "@NASA"), ("NASA, " + "W"*50, "NASA\u2026")])
def test_a_long_tag_is_cut_on_the_source_line_as_before(tag, line):
    got = measured(data(theme=render.theme("editorial"), sourceTag=tag, sourceName=NAME),
                   "await window.seek(1); console.log(JSON.stringify($('kicker').innerHTML));")
    assert line in [row[4] for row in drawn(got)]
