"""A clip starts on the first word of the sentence it was picked for and ends on the last one.

The word and line times are a short excerpt of a real run (NASA's public-domain podcast): the lines come from the quick
whole-episode speech pass, the words from the careful pass over the picked stretch, and the two disagree.
"""
import random

import pytest

from myzing.factory import cut, pipeline, scout

LINES = [
    {"s": 3532.16, "e": 3534.9, "text": "Some of us have been doing verification testing with them."},
    {"s": 3667.22, "e": 3672.0, "text": "So I'm constantly nerding out."},
    {"s": 3656.24, "e": 3658.6, "text": "I really love the spacewalk training we do."},
    {"s": 3709.53, "e": 3711.09, "text": "I know I would sign up for the moonwalking."},
    {"s": 3712.016, "e": 3717.76, "text": "And, and Kayla, thank you so much for describing the inside experience."},
    {"s": 3717.98, "e": 3719.26, "text": "This has been really fun."},
    {"s": 3735.9, "e": 3740.36, "text": "The deadline is the March 31st."},
]


def spoken(text):
    return [{"w": w, "s": float(s), "e": float(e)} for w, s, e in (part.split("|") for part in text.split())]


WORDS = spoken(
    "program.|3530.18|3530.62 Some|3531.78|3532.22 of|3532.22|3532.38 us|3532.38|3532.52 have|3532.52|3532.62 "
    "been|3532.62|3532.76 doing|3532.76|3533.24 verification|3533.24|3533.72 testing|3533.72|3534.42 "
    "with|3534.42|3534.82 them.|3534.82|3535.10 "
    "know,|3654.94|3655.10 I|3655.30|3655.54 really|3655.54|3656.78 love|3656.78|3657.18 the|3657.18|3657.38 "
    "spacewalk|3657.38|3657.92 training|3657.92|3658.22 we|3658.22|3658.42 do.|3658.42|3658.72 "
    "XEMU.|3665.86|3666.56 I'm|3668.38|3668.67 constantly|3668.67|3669.27 nerding|3669.27|3669.7 out.|3669.7|3672.0 "
    # the careful pass lost the capitals and full stops for this stretch
    "yeah|3708.75|3709.19 i|3709.19|3709.65 know|3709.65|3709.81 i|3709.81|3709.93 would|3709.93|3710.05 "
    "sign|3710.05|3710.25 up|3710.25|3710.35 for|3710.35|3710.45 the|3710.45|3710.57 moonwalking|3710.57|3711.33 "
    "and|3711.33|3712.33 and|3712.33|3712.67 kayla|3712.67|3712.97 thank|3714.03|3714.29 you|3714.29|3714.41 "
    "so|3714.41|3714.63 much|3714.63|3714.85 for|3714.85|3715.03 describing|3716.43|3716.73 the|3716.73|3716.99 "
    "inside|3716.99|3717.09 experience.|3717.336|3717.776 "
    "This|3717.936|3718.056 has|3718.056|3718.196 been|3718.196|3718.356 really|3718.356|3718.956 fun.|3718.956|3719.296 "
    "The|3736.0|3736.2 deadline|3736.2|3736.8 is|3736.8|3737.0 the|3737.0|3737.2 March|3737.2|3737.6 31|3737.6|3738.4 "
    "Goodbye.|3741.0|3741.5")


def words_in(words, got):
    """The captioned words, after checking that the cut plays each of them from start to finish."""
    inside = cut.moment_words(words, got["start"], got["end"], 0)
    assert got["start"] <= inside[0]["s"] and inside[-1]["e"] <= got["end"]
    return " ".join(w["w"] for w in inside)


def clip(start, end, lines=LINES):
    return words_in(WORDS, scout.snap({"start": start, "end": end}, WORDS, segments=lines)).split()


@pytest.mark.parametrize("start,end,first,last", [
    (3532.16, 3534.9, "Some of us", "with them."),              # the first word began before the line's time
    (3656.24, 3658.6, "I really love", "we do."),               # almost a second before
    (3709.53, 3711.09, "i know i", "the moonwalking"),          # no full stop to find, and it ends after the line's time
    (3667.22, 3672.0, "I'm constantly nerding", "nerding out."),  # "So" was not heard; the word before is another line's
    (3717.98, 3719.26, "This has been", "really fun."),
    (3735.9, 3740.36, "The deadline is", "March 31"),           # "31st" was heard as "31"
])
def test_a_picked_line_keeps_its_first_and_last_word(start, end, first, last):
    got = clip(start, end)
    assert " ".join(got[:3]) == first and " ".join(got[-2:]) == last


def test_the_next_sentence_never_leaks_into_the_captions():
    assert clip(3712.016, 3717.76)[-1] == "experience."         # "This" starts 0.16 s later


@pytest.mark.parametrize("lines", [None, []])
def test_a_hand_picked_time_inside_a_word_keeps_that_word(lines):
    got = clip(3531.9, 3535.0, lines)
    assert got[0] == "Some" and got[-1] == "them."
    assert clip(3532.15, 3535.0, lines)[0] == "of"              # by then "Some" has been said


def test_an_end_just_before_the_last_word_finishes_does_not_add_a_sentence():
    assert clip(3714.0, 3717.6, None)[-1] == "experience."


def test_the_pipeline_passes_the_transcript_to_the_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.source, "transcribe_moments", lambda *a, **k: pytest.fail("words are already there"))
    pipeline._write(tmp_path / "transcript.json", LINES)
    pipeline._write(tmp_path / "words.json", WORDS)
    pipeline._write(tmp_path / "moments.json", {"scouted": True, "moments": [{"hook": "h", "start": 3712.016, "end": 3719.26}]})
    got = pipeline._moments(tmp_path, None, tmp_path / "talk.mp4", {"moments": 1}, lambda m: None)
    words = cut.moment_words(WORDS, got[0]["start"], got[0]["end"], 0)
    assert words[-1]["w"] == "fun." and words[0]["w"] == "kayla"   # leading "and, and" is still dropped


def test_each_part_of_a_film_is_found_by_its_words():
    film = {"spans": [{"start": 3656.24, "end": 3658.6}, {"start": 3709.53, "end": 3711.09}]}
    got = scout.snap(film, WORDS, segments=LINES)
    said = [[w["w"] for w in cut.moment_words(WORDS, a, b, 0)] for a, b in scout.parts(got)]
    assert (said[0][0], said[0][-1], said[1][0], said[1][-1]) == ("I", "do.", "i", "moonwalking")


def said(*rows):
    return [{"text": text, "s": s, "e": e} for text, s, e in rows]


BACK_GONE = said(("I want it all back.", 9.1, 9.95), ("I want it all gone.", 10, 14))
NO_WAY = said(("Is it over?", 5, 9), ("No.", 9.1, 10), ("No way.", 10.1, 10.9))
NO_WAY_WORDS = "Is|5|5.5 it|6|6.3 over?|8|8.8 No.|9|9.25 No|10.1|10.35 way.|10.35|10.9"


@pytest.mark.parametrize("words,lines,pick,expected", [
    pytest.param("I|9.3|9.42 want|9.42|9.56 it|9.56|9.66 all|9.66|9.77 back.|9.77|9.92 "
                 "I|10.9|11.05 want|11.05|11.3 it|11.3|11.45 all|11.45|11.8 gone.|13|14",
                 BACK_GONE, (10, 14), "I want it all gone.", id="two lines open alike"),
    pytest.param(NO_WAY_WORDS, NO_WAY, (5, 10), "Is it over? No.", id="a one-word line ends it"),
    pytest.param(NO_WAY_WORDS, NO_WAY, (10.1, 10.9), "No way.", id="the next line opens with the same word"),
    pytest.param("We|9|9.3 were|9.3|9.6 done|9.6|9.9 I|10.1|10.3 walked|10.3|11 out.|13|14",
                 said(("We were done.", 9, 10), ("So I walked out.", 10, 14)), (10, 14), "I walked out.", id="so was not heard"),
    pytest.param("know|9|9.3 I|9.3|9.5 really|9.5|10.4 do.|13|14",
                 said(("You know, I...", 8.9, 9.8), ("I really do.", 10, 14)), (10, 14), "I really do.", id="one I for two"),
    pytest.param("東京|9.4|10.3 です。|13.1|13.6 終わり。|13.6|14.3",
                 said(("東京 です。", 10, 14), ("終わり。", 14, 15)), (10, 14), "東京 です。", id="full-width stops"),
    pytest.param("a|9.92|10 We|10|11 voted|11|12 no.|13.1|14 I|14|14.08",
                 said(("We voted no.", 10, 14)), (10, 14), "We voted no.", id="short words next door"),
    pytest.param("Old.|10|10 We|10|11 won.|13|14", said(("We won.", 10, 14)), (10, 14), "We won.", id="one before it"),
    pytest.param("Never|4.5|5 agree.|11.9|13.8", said(("No.", 4.5, 5), ("I agree.", 10, 14)), (10, 14), "agree.",
                 id="a word from an earlier line"),
    pytest.param(" ".join(f"Go.|{n}|{n + .7}" for n in range(50)), said(*[("Go.", n, n + 1) for n in range(50)]),
                 (20, 26), "Go. Go. Go. Go. Go. Go.", id="a chorus"),
    pytest.param("We|0|1 are|1|2 done.|3|3.7 This|3.7|4.03 works.|4.1|5",
                 said(("We are done.", 0, 3.7), ("This", 3.7, 4), ("works.", 4, 5)), (0, 4), "We are done. This works.",
                 id="caption pieces run on to a full stop"),
    pytest.param("We|10|11 voted|11|12 no.|13.1|14 Next.|14|14",
                 said(("We voted no.", 10, 14)), (10, 14), "We voted no.", id="a word with no length"),
])
def test_the_picked_line_and_nothing_else(words, lines, pick, expected):
    words = spoken(words)
    assert words_in(words, scout.snap({"start": pick[0], "end": pick[1]}, words, segments=lines)) == expected


@pytest.mark.parametrize("words,lines,picks,expected", [
    (NO_WAY_WORDS, NO_WAY, [(5, 10), (10.1, 10.9)], ["Is it over? No.", "No way."]),
    # one "I" and one "No" that two lines claim, the second film out of order
    ("know|9|9.3 I|9.3|9.5 really|9.5|10.4 do.|13|14", said(("You know, I...", 8.9, 9.8), ("I really do.", 10, 14)),
     [(8.9, 9.8), (10, 14)], ["know", "I really do."]),
    ("No|9.4|9.95 way.|11|14", said(("No.", 9, 9.9), ("No way.", 10, 14)), [(10, 14), (9, 9.9)], ["way.", "No"]),
    ("We|0|1 did|1|2 it.|3|4 Now|4|5 go.|7|8", said(("We did it.", 0, 4), ("Now go.", 4, 8)),
     [(4, 8), (0, 4)], ["Now go.", "We did it."]),
])
def test_a_film_plays_every_word_once_and_whole(words, lines, picks, expected):
    words = spoken(words)
    got = scout.snap({"spans": [{"start": a, "end": b} for a, b in picks]}, words, segments=lines)
    assert [words_in(words, span) for span in got["spans"]] == expected
    spans = sorted(scout.parts(got))
    assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:]))


@pytest.mark.parametrize("words,line,expected", [
    ("We|0|1 did|1|2 it.|3|4.3 finally|4.3|5", "We did it.", "We did it. finally"),
    ("We|0|1 did|1|2 it|3|4.3 finally.|5.1|5.4", "We did it finally.", "We did it finally."),
])
def test_a_whole_take_keeps_its_last_word(words, line, expected):
    words = spoken(words)
    got = scout.snap({"start": 0, "end": 5, "whole": True}, words, segments=said((line, 0, 5)))
    assert words_in(words, got) == expected


@pytest.mark.parametrize("words,lines,pick,brief,expected", [
    ("Start.|10|11 Wait.|188.5|189.3 Go.|190.1|190.5", said(("Start.", 10, 11), ("Wait.", 188.5, 189.3), ("Go.", 189.4, 189.8)),
     (10, 189.8), None, "Start. Wait."),
    # "No" was picked, so its sentence is finished
    ("We|10|11 won.|12.2|12.6 No|12.6|12.9 way!|13.1|13.8", said(("We won. No way!", 10, 14)), (10, 13), None, "We won. No way!"),
    ("We|10.3|11 won.|12.7|13.1", said(("We won.", 10, 13)), (10, 13), None, "We won."),              # more air
    ("We|10.3|11 really|188|189 won.|189.7|190.25", said(("We really won.", 10, 190)), (10, 190), None, "We really won."),
    ("We|10.3|11 won.|15.7|16.1", said(("We won.", 10, 16)), (10, 16), {"min_seconds": 5}, "We won."),
])
def test_length_limits_hold_without_cutting_a_word(words, lines, pick, brief, expected):
    words = spoken(words)
    got = scout.snap({"start": pick[0], "end": pick[1]}, words, brief, segments=lines, bounds=pipeline.HAND)
    assert words_in(words, got) == expected
    assert (brief or {}).get("min_seconds", 2) + 1 <= round(got["end"] - got["start"], 2) <= 180


def test_a_word_without_times_is_left_out():
    words = [{"w": "Hi.", "s": 0, "e": 1}, {"w": "bad", "s": 200}, {"w": "worse", "s": 201, "e": None}]
    assert scout.snap({"start": 0, "end": 1}, words, segments=said(("Hi.", 0, 1)))["end"] == 1.05


def test_a_word_without_times_does_not_stop_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.source, "transcribe_moments", lambda *a, **k: pytest.fail("words are already there"))
    pipeline._write(tmp_path / "transcript.json", said(("Hi there.", 0, 4)))
    pipeline._write(tmp_path / "words.json", [{"w": "bad", "s": 200}, *spoken("Hi|0|1 there.|3|4")])
    pipeline._write(tmp_path / "moments.json", {"scouted": True, "moments": [{"hook": "h", "start": 0, "end": 4}]})
    assert pipeline._moments(tmp_path, None, tmp_path / "talk.mp4", {"moments": 1}, lambda m: None)[0]["end"] == 4.05


def made_up_talk(r):
    """Short lines from a tiny vocabulary, so phrases repeat, with line times up to 0.6 s off and words gone missing."""
    vocabulary, t, words, lines, spoken_by = "no yes we go it and so i want all back gone the big day".split(), r.random(), [], [], []
    for n in range(r.randint(2, 9)):
        row, count = [], r.randint(1, 6)
        for k in range(count):
            length = r.uniform(.08, .6)
            word = r.choice(vocabulary) + ("." if k == count - 1 and r.random() < .9 else "")
            row.append({"w": word, "s": round(t, 3), "e": round(t + length, 3)})
            t += length + (r.uniform(0, .2) if r.random() < .3 else 0)
        floor = lines[-1]["e"] if lines else 0
        s = max(floor, round(row[0]["s"] + r.uniform(-.6, .6), 2))
        lines.append({"s": s, "e": max(s + .05, round(row[-1]["e"] + r.uniform(-.4, .4), 2)),
                      "text": " ".join(w["w"] for w in row)})
        heard = [w for w in row if r.random() > .03]
        words += heard
        spoken_by.append(heard)
        t += r.uniform(0, .8)
    return words, lines, spoken_by


def test_no_word_is_cut_or_played_twice_in_many_made_up_talks():
    right = asked = 0
    for seed in range(400):
        r = random.Random(seed)
        words, lines, spoken_by = made_up_talk(r)
        a, b = r.sample(range(len(lines)), 2)
        if not (spoken_by[a] and spoken_by[b]):              # a line the careful pass never heard plays as picked
            continue
        film = {"spans": [{"start": lines[n]["s"], "end": lines[n]["e"]} for n in (a, b)]}
        played = []
        for start, end in scout.parts(scout.snap(film, words, segments=lines)):
            inside = cut.moment_words(words, start, end, 0)
            assert all(start <= w["s"] and w["e"] <= end for w in inside), seed
            played += [(w["s"], w["e"]) for w in inside]
        assert len(played) == len(set(played)), seed
        if lines[a]["text"].endswith("."):
            got = scout.snap({"start": lines[a]["s"], "end": lines[a]["e"]}, words, segments=lines)
            want = spoken_by[a]
            while len(want) > 1 and want[0]["w"] in scout.FILLER:
                want = want[1:]
            asked += 1
            right += words_in(words, got) == " ".join(w["w"] for w in want)
    assert right / asked > .97                               # the old code got half of these
