"""Word pieces are joined before captions, quotes and transcript matching."""
import json
from types import SimpleNamespace

import pytest

from myzing.factory import source
from myzing.schemas import Word
from myzing.study.transcribe import _collect_words


def segment(*texts, start=0.0):
    return SimpleNamespace(words=[
        SimpleNamespace(word=text, start=start + i * .4, end=start + i * .4 + .3, probability=.9)
        for i, text in enumerate(texts)
    ])


@pytest.mark.parametrize("raw,expected", [
    ([" that", " 20", "%", " were"], ["that", "20%", "were"]),
    ([" using", " salesforce", ".com.", " Another"], ["using", "salesforce.com.", "Another"]),
    ([" my", " co", "-founder", " and"], ["my", "co-founder", "and"]),
    ([" weirdly", " simple", "-minded.", " It's"], ["weirdly", "simple-minded.", "It's"]),
])
@pytest.mark.parametrize("probabilities", [(.8314, .6234), (.6234, .8314)])
def test_collect_words_joins_real_pieces(raw, expected, probabilities):
    seg = segment(*raw)
    seg.words[1].probability, seg.words[2].probability = probabilities
    assert _collect_words(iter([seg])) == [
        Word(expected[0], 0, .3, .9), Word(expected[1], .4, 1.1, .623), Word(expected[2], 1.2, 1.5, .9),
    ]


@pytest.mark.parametrize("raw", [["新", "世界"], ["co", "founder"], ["version", "2"]])
def test_collect_words_keeps_unspaced_letters_and_digits(raw):
    assert _collect_words([segment(*raw)]) == [Word(raw[0], 0, .3, .9), Word(raw[1], .4, .7, .9)]


@pytest.mark.parametrize("piece", [" -", " --", " —", " –", " ...", " …", "\t%", "\u00a0.com."])
def test_collect_words_keeps_spaced_punctuation(piece):
    assert _collect_words([segment(" word", piece, " next")]) == [
        Word("word", 0, .3, .9), Word(piece.strip(), .4, .7, .9), Word("next", .8, 1.1, .9),
    ]


@pytest.mark.parametrize("piece", ["-", "--", "—", "–", "...", "…", "™", "°C", "，"])
def test_collect_words_joins_unspaced_punctuation_and_symbols(piece):
    assert _collect_words([segment(" word", piece)]) == [Word("word" + piece, 0, .7, .9)]


def test_collect_words_keeps_segment_boundaries():
    segments = [segment(" salesforce"), SimpleNamespace(words=None), segment(" ", ".com.", start=2)]
    assert _collect_words(iter(segments)) == [Word("salesforce", 0, .3, .9), Word(".com.", 2.4, 2.7, .9)]


def test_collect_words_joins_multiple_pieces():
    seg = segment(" 18", ",000", "%", " returned")
    seg.words[0].probability = .6
    assert _collect_words([seg]) == [Word("18,000%", 0, 1.1, .6), Word("returned", 1.2, 1.5, .9)]


@pytest.mark.parametrize("shape", ["factory", "zing"])
def test_load_transcript_joins_real_pieces(tmp_path, shape):
    raw = ["that", "20", "%", "were", "using", "salesforce", ".com.", "Another",
           "my", "co", "-founder", "and", "weirdly", "simple", "-minded.", "It's"]
    data = [{"w": text, "s": i, "e": i + .5} for i, text in enumerate(raw)]
    if shape == "zing":
        data = {"words": [{"text": w["w"], "start": w["s"], "end": w["e"]} for w in data]}
    path = tmp_path / "words.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    segments, words = source.load_transcript(path, offset=2)
    assert words == [
        {"w": "that", "s": 2, "e": 2.5}, {"w": "20%", "s": 3, "e": 4.5},
        {"w": "were", "s": 5, "e": 5.5}, {"w": "using", "s": 6, "e": 6.5},
        {"w": "salesforce.com.", "s": 7, "e": 8.5}, {"w": "Another", "s": 9, "e": 9.5},
        {"w": "my", "s": 10, "e": 10.5}, {"w": "co-founder", "s": 11, "e": 12.5},
        {"w": "and", "s": 13, "e": 13.5}, {"w": "weirdly", "s": 14, "e": 14.5},
        {"w": "simple-minded.", "s": 15, "e": 16.5}, {"w": "It's", "s": 17, "e": 17.5},
    ]
    assert segments == [
        {"s": 2, "e": 8.5, "text": "that 20% were using salesforce.com."},
        {"s": 9, "e": 16.5, "text": "Another my co-founder and weirdly simple-minded."},
        {"s": 17, "e": 17.5, "text": "It's"},
    ]


@pytest.mark.parametrize("piece", [".com", ",000", "%", "'s", "’s", "-founder", ":30", ";", "!", "?", ")", "]"])
def test_load_transcript_joins_suffixes(tmp_path, piece):
    path = tmp_path / "words.json"
    path.write_text(json.dumps([{"w": "word", "s": 1, "e": 2}, {"w": piece, "s": 2, "e": 3}]), encoding="utf-8")
    assert source.load_transcript(path)[1] == [{"w": "word" + piece, "s": 1, "e": 3}]


def test_load_transcript_keeps_standalone_marks_and_other_words(tmp_path):
    raw = ["%", "新", "世界", "co", "founder", "2", "-", "--", "—", "–", "...", "…", "°C", "/year", "(word", "[word"]
    data = [{"w": text, "s": i, "e": i + .5} for i, text in enumerate(raw)]
    path = tmp_path / "words.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert source.load_transcript(path)[1] == data


# large-v2 ended a real 27 s clip on this: one word that is only a character that failed to decode.
BROKEN_END = (" they", " remember.", " \ufffd")


def test_collect_words_drops_a_character_that_failed_to_decode():
    got = _collect_words([segment(*BROKEN_END)])
    assert [w.text for w in got] == ["they", "remember."] and got[-1].end == 1.1     # the clip is no shorter
    apart = _collect_words([segment(" one"), segment(" \ufffd", " two", start=5)])
    assert [(w.text, w.end) for w in apart] == [("one", .3), ("two", 5.7)]           # not across a pause
    assert [w.text for w in _collect_words([segment(" caf\ufffd\ufffd", " 20", "\ufffd%", " ok")])] == ["caf", "20%", "ok"]


@pytest.mark.parametrize("name,text", [
    ("t.json", json.dumps([{"w": "remember.", "s": 1, "e": 2}, {"w": "\ufffd", "s": 2, "e": 2.2}])),
    ("t.json", json.dumps([{"s": 1, "e": 2, "text": "remember. \ufffd"}, {"s": 2, "e": 3, "text": "\ufffd"}])),
    ("t.srt", "1\n00:00:01,000 --> 00:00:02,000\nremember. \ufffd\n\n2\n00:00:02,000 --> 00:00:03,000\n\ufffd\n"),
])
def test_imported_transcripts_drop_broken_characters(tmp_path, name, text):
    (tmp_path / name).write_text(text, encoding="utf-8")
    segments, words = source.load_transcript(tmp_path / name)
    assert [s["text"] for s in segments] == ["remember."]
    assert segments[0]["e"] == (2.2 if words else 3)                  # its time was still speech
    assert words is None or words == [{"w": "remember.", "s": 1, "e": 2.2}]


def test_a_clip_cut_with_a_broken_character_renders_without_it(tmp_path):
    from myzing.factory import pipeline, render
    d = tmp_path / "clip01"
    words = [{"w": "they", "os": 0, "oe": .9}, {"w": "remember.", "os": 1, "oe": 1.42}, {"w": "\ufffd", "os": 1.42, "oe": 1.47}]
    pipeline._write(d / "words.json", {"words": words, "duration": 1.5})
    pipeline._write(d / "cams.json", {"size": [1280, 720], "frames": 45, "cams": [
        {"from": 0, "to": 1.5, "mode": "face", "cx": .5, "cy": .4, "fh": .3}]})
    pipeline._write(d / "plan.json", {"hook": "A flight", "shots": [{"from": 0, "layout": "solo"}], "visuals": {}})
    got = render.scene_data(d, "9x16", "desk", parallax=False, front=False, sharpen=False)
    assert "\ufffd" not in json.dumps(got, ensure_ascii=False)
    assert got["words"][-1] == {"w": "remember.", "os": 1, "oe": 1.47}      # nothing else in the clip moves
    assert got["audioUntil"] == 1.47


def test_a_saved_plan_shows_no_broken_character(tmp_path):
    from myzing.factory import pipeline, render
    d = tmp_path / "clip01"
    said = "one two three four five six seven eight nine ten".split()
    pipeline._write(d / "words.json", {"words": [{"w": w, "os": i, "oe": i+.9} for i, w in enumerate(said)], "duration": 10})
    pipeline._write(d / "cams.json", {"size": [1280, 720], "frames": 300, "cams": [
        {"from": 0, "to": 10, "mode": "face", "cx": .5, "cy": .4, "fh": .3}]})
    pipeline._write(d / "plan.json", {"hook": "A \ufffd flight", "visuals": {}, "shots": [
        {"from": 0, "layout": "solo"}, {"from": 4, "layout": "graphic", "graphic": {"kind": "quote", "text": "five \ufffd *six* seven"}}]})
    got = render.scene_data(d, "9x16", "desk", parallax=False, front=False, sharpen=False)
    assert "\ufffd" not in json.dumps(got, ensure_ascii=False)
    assert "five *six* seven" in [s["graphic"].get("text") for s in got["shots"] if s.get("graphic")]


@pytest.mark.parametrize("junk,end", [((1.2, 1.3), 1.5), ((1.5, 1.7), 1.7), ((1.9, 2.2), 2.2), ((3, 3.4), 1.5)])
def test_a_dropped_word_gives_its_time_only_to_the_word_it_follows(junk, end):
    """It may end before that word does, right after it, or after a pause."""
    from myzing.word_joins import readable_words
    words = [{"w": "remember.", "os": 1, "oe": 1.5}, {"w": "\ufffd", "os": junk[0], "oe": junk[1]}, {"w": "Go.", "os": 5, "oe": 6}]
    assert readable_words(words) == [{"w": "remember.", "os": 1, "oe": end}, words[2]]
    assert words[0]["oe"] == 1.5                                      # the saved words are not changed
    assert readable_words(words[:2])[-1]["oe"] == max(1.5, junk[1])   # at the very end the clip keeps its length


def test_imported_cues_keep_the_pause_before_a_broken_character(tmp_path):
    rows = [{"s": 1, "e": 2, "text": "remember."}, {"s": 2, "e": 3, "text": "\ufffd"}, {"s": 6, "e": 7, "text": "\ufffd"}, {"s": 8, "e": 9, "text": "world"}]
    (tmp_path / "t.json").write_text(json.dumps(rows), encoding="utf-8")
    assert source.load_transcript(tmp_path / "t.json")[0] == [{"s": 1, "e": 3, "text": "remember."}, rows[3]]


def test_only_saved_text_is_cleaned_and_only_when_it_has_to_be(tmp_path):
    from myzing.word_joins import load_saved
    broken = {"a": "one \ufffd two", "path": "odd\ufffd.jpg", "source": "/odd\ufffd.mp4"}
    for text in (json.dumps(broken), json.dumps(broken, ensure_ascii=False)):
        assert load_saved(tmp_path / "words.json", text) == {**broken, "a": "one two"}
        assert load_saved(tmp_path / "source.json", text) == broken


def test_a_broken_character_that_opens_a_segment_holds_the_word_before_it():
    def seg(start, *pieces):
        return SimpleNamespace(words=[SimpleNamespace(word=w, start=start+.4*i, end=start+.4*i+.3, probability=.9) for i, w in enumerate(pieces)])
    assert [(w.text, w.end) for w in _collect_words([seg(0, " remember."), seg(.4, " �", " next")])] == [("remember.", .7), ("next", 1.1)]


def test_the_dashboard_transcript_keeps_the_time_of_a_broken_line(tmp_path):
    from myzing.factory import serve
    rows = [{"s": 0, "e": 10, "text": "remember."}, {"s": 10.2, "e": 10.7, "text": "�"}, {"s": 12, "e": 13, "text": "later"}]
    (tmp_path / "transcript.json").write_text(json.dumps(rows), encoding="utf-8")
    got = serve.Studio.transcript(SimpleNamespace(project=tmp_path))
    assert got == {"segments": [{"s": 0, "e": 10.7, "text": "remember."}, rows[2]]}
