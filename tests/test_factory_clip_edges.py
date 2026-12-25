"""A cut plays the picked words, whole, and no others. When that cannot be confirmed, the clip stops.

Three kinds of evidence: labelled cases (the words that must play, or HOLD when the clip must stop), a real talk heard by
two speech passes that disagree, and made-up talks where the truth is known.
"""
import json
import random
from collections import Counter
from pathlib import Path

import pytest

from myzing.factory import cut, pipeline, scout
from myzing.factory.lineup import FILLER, tokens

HOLD = None
HAND = pipeline.HAND


def snap(moment, words, lines=None, bounds=None, brief=None):
    return scout.snap(moment, words, brief, lines=lines, bounds=bounds)


def heard(text):
    """"Hi.|0|1 there|1.2|2" as timed words; _ is a space inside one timed word."""
    return [{"w": w.replace("_", " "), "s": float(s), "e": float(e)} for w, s, e in (p.split("|") for p in text.split())]


def said(*rows):
    return [{"text": text, "s": float(s), "e": float(e)} for text, s, e in rows]


def pick(*spans, **more):
    moment = {"start": spans[0][0], "end": spans[-1][1], "hook": "h", **more}
    return {**moment, "spans": [{"start": a, "end": b} for a, b in spans]} if len(spans) > 1 else moment


def played(words, got):
    """The words of each part, after checking against the sound itself: picked words whole, no part of another word."""
    out = []
    for a, b in scout.parts(got):
        inside = cut.moment_words(words, a, b, 0)
        for w in words if not any(w["w"][0] == "," for w in words) else ():      # captions join "18" and ",000"
            overlap = min(b, w["e"]) - max(a, w["s"])
            assert overlap < 1e-9 or (w in inside and a <= w["s"] + 1e-9 and w["e"] <= b + 1e-9), f"{w} is cut through"
        out.append(" ".join(w["w"] for w in inside))
    return out


def outcome(words, lines, spans, bounds=None, brief=None, **more):
    try:
        got = snap(pick(*spans, **more), words, lines, bounds, brief)
    except scout.Unsure as exc:
        assert len(str(exc)) > 30                       # a sentence for the user
        return HOLD
    out = played(words, got)
    return out if len(out) > 1 else out[0]


# ---------------------------------------------------------------- labelled cases
GO = "We|1|1.4 go.|1.4|2 "
END = " Then|15|15.4 home.|15.4|16"
THEN = ("Then home.", 15, 16)
WE_GO = ("We go.", 1, 2)

LINE = [    # id, heard, transcript around it, picked line, what plays
    # the times are off, the words are not
    ("late line", GO + "I|9.1|9.3 did|9.3|9.8 not.|13|13.5" + END, "I did not.", (10, 13.2), "I did not."),
    ("early line", GO + "I|10.9|11.1 did|11.1|11.8 not.|13|14.1" + END, "I did not.", (10, 13), "I did not."),
    ("next line close behind", GO + "We|10|11 won.|12|13 Then|13.02|13.4 home.|13.4|14", "We won.", (10, 13.9), "We won."),
    # words said twice
    ("ends on a repeat", GO + "No|10|10.3 no|10.4|10.8 no.|11|11.4" + END, "No no no.", (10, 11.4), "No no no."),
    ("one repeat missed", GO + "no|10.4|10.8 no.|11|11.4" + END, "No no no.", (10, 11.4), HOLD),
    ("one repeat too many", GO + "No|10|10.3 no|10.4|10.8 no|11|11.4 no.|11.5|12" + END, "No no no.", (10, 12), HOLD),
    # numbers
    ("31st heard as 31", GO + "By|10|10.4 March|10.4|11 31|11|12" + END, "By March 31st.", (10, 12), "By March 31"),
    ("18,000 in two pieces", GO + "It|10|10.4 cost|10.4|11 18|11|11.3 ,000.|11.3|12" + END, "It cost 18,000.", (10, 12),
     "It cost 18,000."),
    ("another number", GO + "By|10|10.4 March|10.4|11 30.|11|12" + END, "By March 31st.", (10, 12), HOLD),
    ("a number in words", GO + "By|10|10.4 page|10.4|11 forty.|11|12" + END, "By page 40.", (10, 12), HOLD),
    # punctuation, capitals, apostrophes
    ("no punctuation", "we|1|1.4 go|1.4|2 it|10|10.4 is|10.4|11 over|11|12 then|15|15.4 home|15.4|16", "It is over.", (10, 12),
     "it is over"),
    ("quotes and dashes", GO + "“It|10|10.4 is—|10.4|11 over.”|11|12" + END, '"It is - over."', (10, 12), "“It is— over.”"),
    ("curly apostrophe", GO + "We’re|10|10.4 here.|10.4|11" + END, "We're here.", (10, 11), "We’re here."),
    ("we'll is not well", GO + "We'll|10|10.4 see.|10.4|11" + END, "Well see.", (10, 11), HOLD),
    ("contraction written out", GO + "It|10|10.2 is|10.2|10.4 fine.|10.4|11" + END, "It's fine.", (10, 11), HOLD),
    ("ok and okay", GO + "It|10|10.2 is|10.2|10.4 ok.|10.4|11" + END, "It is okay.", (10, 11), "It is ok."),
    # a "not" only one pass has
    ("not heard", GO + "I|10|10.3 did|10.3|11 say|12|12.5 that.|12.5|13" + END, "I did not say that.", (10, 13), HOLD),
    ("not in the transcript", GO + "I|10|10.3 did|10.3|11 not|11|12 say|12|12.5 that.|12.5|13" + END, "I did say that.", (10, 13), HOLD),
    ("can and can't", GO + "I|10|10.3 can't|10.3|11 say|12|12.5 that.|12.5|13" + END, "I can say that.", (10, 13), HOLD),
    ("can't and cannot", GO + "I|10|10.3 cannot|10.3|11 say|12|12.5 that.|12.5|13" + END, "I can't say that.", (10, 13), "I cannot say that."),
    ("never twice, only heard", GO + "I|10|10.3 never|10.3|10.7 never|10.7|11 go.|11|12" + END, "I never go.", (10, 12), HOLD),
    ("never first", GO + "Never|9.3|9.9 do|10|10.3 it.|10.3|11" + END, "Do it.", (10, 11), HOLD),
    ("not last", GO + "I|10|10.3 did.|10.3|11" + END, "I did not.", (10, 12), HOLD),
    ("not last, only heard", GO + "I|10|10.3 did|10.3|11 not|11|12" + END, "I did", (10, 11), HOLD),
    # the edge word itself differs
    ("first word differs", GO + "Harano|10|10.6 flew|10.6|11 home.|11|12" + END, "Arano flew home.", (10, 12), "Harano flew home."),
    ("first word is another", GO + "They|10|10.6 flew|10.6|11 home.|11|12" + END, "Arano flew home.", (10, 12), HOLD),
    ("last word differs", GO + "best|10|10.6 for|10.6|11 humanity.|11|12" + END, "Best for human.", (10, 12), "best for humanity."),
    ("last two differ", GO + "I|10|10.2 sat|10.2|10.4 with|10.4|10.6 Brunel|10.6|11 Bub.|11|12" + END, "I sat with Burnell Bubb.", (10, 12),
     "I sat with Brunel Bub."),
    ("one word for two", GO + "the|10|10.6 moonwalking.|10.6|12" + END, "The moon walking.", (10, 12), "the moonwalking."),
    ("two words for one", GO + "Jupyter|10|10.6 Book|10.6|11 runs.|11|12" + END, "JupyterBook runs.", (10, 12), "Jupyter Book runs."),
    ("one more at the edge", GO + "the|10|10.3 the|10.4|10.8 problem|10.8|11.2 is.|11.3|12" + END, "The problem is.", (10, 12),
     "the the problem is."),
    ("a word only heard, inside our sentence", GO + "But|10|10.3 one|10.4|10.8 night|10.8|11.2 fell.|11.3|12" + END,
     "One night fell.", (10, 12), "But one night fell."),
    ("nothing heard", GO + END, "It was missing.", (10, 13), HOLD),
    ("half of it heard", GO + "The|10|10.2 end.|13.6|14" + END, "The rocket flew over all of the houses to the end.", (10, 14), HOLD),
    # leading fillers
    ("so and yeah", GO + "So|10|10.3 yeah|10.3|10.7 we|10.8|11 won.|11|12" + END, "So yeah we won.", (10, 12), "we won."),
    ("filler heard once", GO + "we|10.8|11 won.|11|12" + END, "So we won.", (10, 12), "we won."),
    ("only a filler", GO + "Yeah.|10|10.6" + END, "Yeah.", (10, 10.6), "Yeah."),
    # broken or crossing times
    ("word with no length", GO + "We|10|11 won.|12|12" + END, "We won.", (10, 12), HOLD),
    ("two voices at the end", GO + "We|10|11 won.|11|12.6 Then|12.2|13 home.|13|14", "We won.", (10, 12), HOLD),
    ("two voices at the start", "We|1|1.4 go.|1.4|10.4 We|10|11 won.|11|12" + END, "We won.", (10, 12), HOLD),
    ("same word twice on top of itself", GO + "We|10|11 won.|11|12 won.|11.5|12.2" + END, "We won.", (10, 12), "We won."),
    ("two lines in one timed word", GO + "We|10|11 won.Then|11|15.4 home.|15.4|16", "We won.", (10, 12), HOLD),
]


@pytest.mark.parametrize("words,line,at,want", [pytest.param(*row[1:], id=row[0]) for row in LINE])
def test_a_picked_line(words, line, at, want):
    lines = said(WE_GO, (line, *at), THEN)
    words = scout.timed(heard(words))
    got = outcome(words, lines, [at], HAND if at[1] - at[0] >= 3 else None)
    assert got == want


NO_WAY = said(("Is it over?", 5, 9), ("No.", 9.1, 10), ("No way.", 10.1, 10.9))
NO_WAY_WORDS = "Is|5|5.5 it|6|6.3 over?|8|8.8 No.|9|9.25 No|10.1|10.35 way.|10.35|10.9"
ALIKE = said(("I want it all back.", 9.1, 9.95), ("I want it all gone.", 10, 14))
ALIKE_WORDS = "I|9.3|9.42 want|9.42|9.56 it|9.56|9.66 all|9.66|9.77 back.|9.77|9.92 " \
              "I|10.9|11.05 want|11.05|11.3 it|11.3|11.45 all|11.45|11.8 gone.|13|14"
ABC = said(("First one here.", 0, 4), ("Second one there.", 4, 8), ("Third one everywhere.", 8, 12))
ABC_WORDS = "First|0|1 one|1|2 here.|3|3.9 Second|4|5 one|5|6 there.|7|7.9 Third|8|9 one|9|10 everywhere.|11|11.9"
MISSED = said(("It was missing.", 10, 13), ("Next sentence.", 13, 16))
YOU_KNOW = said(("You know, I...", 8.9, 9.8), ("I really do.", 10, 14))


@pytest.mark.parametrize("words,lines,spans,want", [
    pytest.param(NO_WAY_WORDS, NO_WAY, [(5, 10)], "Is it over? No.", id="ends on a one-word line"),
    pytest.param(NO_WAY_WORDS, NO_WAY, [(10.1, 10.9)], "No way.", id="the line before is the same word"),
    pytest.param(NO_WAY_WORDS, NO_WAY, [(5, 10), (10.1, 10.9)], ["Is it over? No.", "No way."], id="a film of both"),
    pytest.param("Is|5|5.5 it|6|6.3 over?|8|8.8 No|10.1|10.35 way.|10.35|10.9", NO_WAY, [(9.1, 10)], HOLD, id="one No for two lines"),
    pytest.param(ALIKE_WORDS, ALIKE, [(10, 14)], "I want it all gone.", id="two lines open alike"),
    pytest.param(ALIKE_WORDS, ALIKE, [(9.1, 9.95)], "I want it all back.", id="the first of them"),
    pytest.param(ALIKE_WORDS.split(" I|")[1].join(("I|", "")), ALIKE, [(9.1, 9.95)], HOLD, id="only the second was heard"),
    pytest.param(ABC_WORDS, ABC, [(8, 12), (0, 4), (4, 8)],
                 ["Third one everywhere.", "First one here.", "Second one there."], id="three parts out of order"),
    pytest.param(ABC_WORDS, ABC, [(0, 4), (3.9, 8)], ["First one here.", "Second one there."], id="parts that touch"),
    pytest.param(ABC_WORDS, ABC, [(0, 8), (4, 12)], HOLD, id="parts that share a line"),
    pytest.param("Next|13.1|14 sentence.|15|15.7", MISSED, [(10, 13)], HOLD, id="the line was missed, the next was not"),
    pytest.param("Next|13.1|14 sentence.|15|15.7", MISSED, [(10, 13), (13, 16)], HOLD, id="and in a film"),
    pytest.param("You|8.6|8.9 know|9|9.3 I|9.3|9.5 really|9.5|10.4 do.|13|14", YOU_KNOW, [(10, 14)], "I really do.",
                 id="one I for two, joined to ours"),
    pytest.param("You|8.6|8.9 know|9|9.1 I|9.1|9.3 really|9.9|10.4 do.|13|14", YOU_KNOW, [(10, 14)], HOLD,
                 id="one I for two, joined to theirs"),
    pytest.param("I|0|0.2 said|0.2|0.4 no.|0.4|1 way.|1|4", said(("I said no.", 0, 1), ("No way.", 1, 4)), [(1, 4)], HOLD,
                 id="one no for two, and it ended their line"),
    pytest.param("We|0|1 left.|1|3 Go.Go|4|8 home.|8|10", said(("We left.", 0, 3), ("Go.", 4, 7), ("Go home.", 7, 10)),
                 [(0, 3), (4, 7)], HOLD, id="two lines share one timed Go"),
    pytest.param("We|0|1 decided|1|4 we|4|5 should|5|6 go.|7|8", said(("We decided", 0, 4), ("we should not go.", 4, 8)), [(0, 4)],
                 "We decided", id="the passes differ on a not in the rest of the sentence"),
    pytest.param("We|10|11 voted|11|12 no.|13.1|14 I|14|14.08 see.|14.1|15", said(("We voted no.", 10, 14), ("I see.", 14, 15)),
                 [(10, 14)], "We voted no.", id="a short word right behind"),
    pytest.param("We|0|1 are|1|2 done.|3|3.7 This|3.7|4.03 works.|4.1|5", said(("We are done.", 0, 3.7), ("This", 3.7, 4),
                 ("works.", 4, 5)), [(0, 4)], "We are done. This works.", id="caption pieces run on to the full stop"),
    pytest.param("We|0|1 are|1|2 done|3|3.7 here|3.8|4.4 now|30|31", said(("We are done", 0, 3.7), ("here", 3.8, 4.4), ("now", 30, 31)),
                 [(0, 3.7)], "We are done", id="no full stop in reach"),
    pytest.param("We|0|1 are|1|2 done|3|3.7 with|3.8|4.2 it.|4.2|5", said(("We are done", 0, 3.7), ("with that.", 3.8, 5)),
                 [(0, 3.7)], "We are done", id="the rest of the sentence was heard differently"),
    # times that are not on a line mean the words heard there
    pytest.param("We|10|11 are|11|12 done.|12|13 Go|14|15 home.|15|16", said(("We are done. Go home.", 10, 16)), [(10.9, 13.2)],
                 "are done.", id="picked by time inside a line"),
    pytest.param("We|10|11 are|11|12 done.|12|13 Go|14|15 home.|15|16", said(("We are done. Go home.", 10, 16)), [(10.3, 13.2)],
                 "We are done.", id="by time, just after a word began"),
    pytest.param("We|10|11 are|11|12 gone.|12|13 Go|14|15 home.|15|16", said(("We are done. Go home.", 10, 16)), [(10.9, 13.2)],
                 "are gone.", id="by time, on a word spelled differently"),
    pytest.param("We|10|11 are|11|12 off.|12|13 Go|14|15 home.|15|16", said(("We are done. Go home.", 10, 16)), [(10.9, 13.2)],
                 HOLD, id="by time, on a word the transcript lacks"),
    # the cases of the second review
    pytest.param("We|0|1 decided|1|4 to|4.3|4.8 wait._Go|4.8|7 home.|7.1|9", said(("We decided", 0, 4), ("to wait.", 4.3, 6),
                 ("Go home.", 6.1, 9)), [(0, 4)], "We decided", id="the full stop is inside a timed word"),
    pytest.param("They|20|20.4 left.|20.4|21 I|21.5|22 did|22|23 not|23|24 approve|24|25 this|25.2|26 plan|26|27 today.|27|30",
                 said(("They left.", 20, 21), ("I did not approve this plan today.", 21.5, 30)), [(20, 25)],
                 "They left. I did not approve this plan today.", id="by time, never back to an earlier full stop"),
    pytest.param("They|20|20.4 left.|20.4|21 I|21.5|22 did|22|23 not|23|24 approve|24|25", said(("They left.", 20, 21),
                 ("I did not approve this plan today", 21.5, 30)), [(20, 25)], HOLD,
                 id="by time, and the line goes on with words that were not heard"),
    pytest.param("They|20|20.4 left.|20.4|21", said(("They left.", 20, 21), ("I did not approve this plan today", 21.5, 30)),
                 [(20, 25)], HOLD, id="by time, and the rest was not heard"),
    pytest.param("It|0|1 cost|1|2 18,000.|2|4 We|5|6 left.|7|8", said(("It cost 18,000. We left.", 0, 8)), [(0, 4)],
                 "It cost 18,000.", id="by time, ending on a number"),
    pytest.param("I|0|1 did|1|3 not|3|4.1 go.|5|6", said(("I did not go.", 0, 6)), [(0, 4)], "I did not go.",
                 id="by time, most of the way through not"),
    # scripts without spaces
    pytest.param("東京|9.1|10.1 です。|13|13.2 次|13.92|14.06 です。|14.1|15", said(("東京です。", 10, 14), ("次です。", 14, 15)),
                 [(10, 14)], "東京 です。", id="Japanese"),
    pytest.param("今天|9.1|10.1 下雨。|13|13.2 明天|13.9|14.06 下雨。|14.1|15", said(("今天下雨。", 10, 14), ("明天下雨。", 14, 15)),
                 [(10, 14)], "今天 下雨。", id="Chinese"),
    pytest.param("今天下|9.1|10.1 雨明天|13|14 下雪。|14.1|15", said(("今天下雨", 10, 13.5), ("明天下雪。", 13.5, 15)),
                 [(10, 13.5), (13.5, 15)], HOLD, id="Chinese, the edge is inside a timed word"),
    pytest.param("ฝน|9.1|10.1 ตก|11|12 แดด|14|14.5 ออก|14.5|15", said(("ฝนตก", 10, 12), ("แดดออก", 14, 15)), [(14, 15)],
                 "แดด ออก", id="Thai"),
    pytest.param("안녕|9.1|10.1 하세요.|11|12 다음|14|14.5 문장.|14.5|15", said(("안녕 하세요.", 10, 12), ("다음 문장.", 14, 15)),
                 [(10, 12)], "안녕 하세요.", id="Korean has spaces"),
    pytest.param("Да|9.1|10.1 нет.|11|12 Ещё|14|14.5 раз.|14.5|15", said(("Да, нет.", 10, 12), ("Ещё раз.", 14, 15)), [(10, 12)],
                 "Да нет.", id="Russian"),
])
def test_neighbours_films_and_scripts(words, lines, spans, want):
    assert outcome(heard(words), lines, spans) == want


@pytest.mark.parametrize("last", ["No.", "Go.", "Yes."])
@pytest.mark.parametrize("n", [0, 7, 20, 44])
def test_a_chorus(n, last):
    """The same line fifty times: only the count says which is which, so it must match exactly."""
    lines = said(*[(last, k, k + 1) for k in range(50)])
    words = heard(" ".join(f"{last}|{k}|{k + .7}" for k in range(50)))
    want = " ".join([last] * 6)
    assert outcome(words, lines, [(n, n + 6)]) in (want, HOLD)
    assert outcome([w for w in words if w["s"] != n + 2], lines, [(n, n + 6)]) is HOLD


def test_the_reviews_grids():
    """3,500 cases the design review of the last attempt used; every one had the wrong words on it."""
    tally = Counter()
    for a in range(10):
        for b in range(10):
            for c in range(10):
                end = round(13 + a * .01, 3)
                words = heard(f"I|{10.45 + b * .03:.3f}|10.85 did|11|12.8 not.|{end + .04:.3f}|{end + .2 + c * .04:.3f}")
                tally["not", outcome(words, said(("I did not.", 10, end)), [(10, end)], HAND)] += 1
    for a in range(25):
        for b in range(20):
            words = heard(f"Next|{13.1 + a * .01:.3f}|14 sentence.|15|{15.7 + b * .01:.3f}")
            for spans in ([(10, 13), (13, 16)], [(13, 16), (10, 13)], [(10, 13)]):
                tally["missing", outcome(words, MISSED, spans)] += 1
            for one, two, three in (("東京", "です。", "次"), ("今天", "下雨。", "明天")):
                words = heard(f"{one}|{9.1 + a * .02:.3f}|10.1 {two}|13|{13.2 + b * .01:.3f} {three}|13.92|14.06 {two}|14.1|15")
                got = outcome(words, said((one + two, 10, 14), (three + two, 14, 15)), [(10, 14)], HAND)
                tally["unspaced", got == f"{one} {two}"] += 1
    assert tally == {("not", "I did not."): 1000, ("missing", HOLD): 1500, ("unspaced", True): 1000}


# ---------------------------------------------------------------- room, length, whole takes
def test_room_stops_at_the_neighbours_and_grows_only_into_known_quiet():
    lines = said(("Old one.", 8, 9.9), ("We won.", 10, 12), ("Next one.", 12, 14))
    words = heard("Old|8|9 one.|9|9.97 We|10|11 won.|11|12 Next|12.2|13 one.|13|14")
    got = snap(pick((10, 12)), words, lines)
    assert (got["start"], got["end"]) == (9.97, 12.05)
    long = said(("Old one.", 8, 9.9), ("We won.", 10, 12.6), ("Next one.", 12.7, 14))
    assert outcome(words, long, [(10, 12.6)], (2.2, 180)) == "We won."
    assert outcome(words, long, [(10, 12.6)], (2.5, 180)) is HOLD                       # 2.23 s is all there is
    alone = snap(pick((10, 14)), words[2:4], said(("We won.", 10, 14)), (4, 180))
    assert alone["end"] - alone["start"] == pytest.approx(4) and alone["start"] <= 10 and alone["end"] >= 12
    # the transcript has speech that was not heard, so nobody knows how far the quiet goes
    got = snap(pick((10, 12)), words[:4], lines)
    assert got["end"] == 12


@pytest.mark.parametrize("a,b,bounds,length", [
    (.2, 3.1, HAND, 3), (.3, 2.95, HAND, 3), (0, 3, HAND, 3.05), (.05, 180.02, HAND, 180), (.05, 180.05, HAND, 180),
    (.05, 180.054, HAND, HOLD), (.3, 180.2, HAND, 180), (.5, 180.2, HAND, 179.8), (1, 1.9, None, 1),
])
def test_exact_lengths(a, b, bounds, length):
    words = [{"w": "Hi", "s": a, "e": a + .2}, {"w": "there.", "s": b - .2, "e": b}]
    lines = said(("Hi there.", 0, 180 if b > 100 else max(3, b)))
    if length is HOLD:
        assert outcome(words, lines, [(0, lines[0]["e"])], bounds) is HOLD
        return
    got = snap(pick((0, lines[0]["e"])), words, lines, bounds)
    assert played(words, got) == ["Hi there."]
    assert round(got["end"] - got["start"], 6) == length


def test_a_sentence_that_does_not_fit_ends_where_it_was_picked():
    words = heard("Start.|10|11 Wait,|188.5|189.3 go.|190.1|190.5")
    lines = said(("Start.", 10, 11), ("Wait,", 188.5, 189.3), ("go.", 190.1, 190.5))
    assert outcome(words, lines, [(10, 189.3)], HAND) == "Start. Wait,"
    assert outcome(words, lines, [(10, 189.3)], brief={"max_seconds": 181}) == "Start. Wait,"
    assert outcome(words, lines, [(10, 189.3)]) == "Start. Wait, go."


@pytest.mark.parametrize("words,line,end,want", [
    ("We|0.2|1 did|1|2 it.|3|4.3 finally|4.3|5", "We did it.", 5, "We did it. finally"),    # said after the last full stop
    ("We|0.2|1 did|1|2 it.|3|4.3", "We did it.", 5, "We did it."),
    ("So|0.2|0.4 we|0.5|1 did|1|2 it.|3|4.3", "So we did it.", 5, "we did it."),
])
def test_a_whole_take_plays_everything_in_it(words, line, end, want):
    words, lines = heard(words), said((line, 0, end))
    got = snap(pick((0, end), whole=True), words, lines)
    assert played(words, got) == [want] and got["end"] >= end
    assert outcome(words[1:] if words[0]["w"] == "We" else words[2:], lines, [(0, end)], whole=True) is HOLD    # opening missed
    assert got["end"] <= end + .05                          # and stops with the recording
    assert outcome([], lines, [(0, end)], whole=True) is HOLD
    assert outcome(heard("won.|179|180.5"), said(("We won.", 0, 180)), [(0, 180)], HAND, whole=True) is HOLD


def test_words_without_usable_times_are_left_out():
    words = heard("Hi.|0|1") + [{"w": "bad", "s": 200}, {"w": "worse", "s": 201, "e": None}, {"w": "back", "s": 9, "e": 8},
                                {"w": "nan", "s": float("nan"), "e": 3}, None, {"s": 1, "e": 2}]
    assert scout.timed(words) == words[:1]
    assert snap(pick((0, 1)), words, said(("Hi.", 0, 1)))["end"] == 1.05


# ---------------------------------------------------------------- a real talk
REAL = json.loads((Path(__file__).parent / "fixtures" / "factory-clip-edges.json").read_text(encoding="utf-8"))
REAL_LINES = [{"s": s, "e": e, "text": text} for s, e, text in REAL["lines"]]
REAL_WORDS = [{"w": w, "s": s, "e": e} for w, s, e in REAL["words"]]


@pytest.mark.parametrize("start,end,first,last", [
    (3656.24, 3666.58, "I really love", "or XEMU."),              # the first word is almost a second before the line
    (3656.24, 3697.66, "I really love", "that stuff"),            # no full stop was heard
    (3709.53, 3711.09, "i know i", "the moonwalking"),
    (3712.016, 3717.76, "kayla this has", "inside experience."),  # the next sentence starts 0.16 s later
    (3712.02, 3747.35, "kayla this has", "for listening."),
    (3717.98, 3719.26, "This has been", "really fun,"),
    (3735.9, 3740.36, "Again, the astronaut", "March 31st,"),
])
def test_a_real_line_keeps_its_first_and_last_word(start, end, first, last):
    got = outcome(REAL_WORDS, REAL_LINES, [(start, end)]).split()
    assert " ".join(got[:3]) == first and " ".join(got[-2:]) == last


def content(text):
    words = tokens(text)
    while len(words) > 1 and words[0] in FILLER:
        words = words[1:]
    return words


def test_every_line_of_a_real_talk_is_right_or_held():
    tally = Counter()
    for line in REAL_LINES:
        if line["s"] < REAL_WORDS[0]["s"] + 1 or not line["text"].endswith((".", "?", "!")):
            continue
        got = outcome(REAL_WORDS, REAL_LINES, [(line["s"], line["e"])])
        if got is not HOLD:
            a, b = content(got), content(line["text"])
            if line["s"] == 3632.27:                # the transcript lost "Lots of", which the word pass has
                assert a[:2] == ["lots", "of"]
                a = a[2:]
            assert (a[0], a[-1]) == (b[0], b[-1]), (line, got)
        tally[got is HOLD] += 1
    assert tally == {False: 28, True: 5}


# ---------------------------------------------------------------- made-up talks, where the truth is known
VOCABULARY = {"few": "no yes we go it and so i not want all back gone the big day".split(),
              "many": "moon suit launch crew engine water pilot rocks orbit lander team year school ocean first second people "
                      "answer never not control light window door radio star night work play food run turn push and so the a we "
                      "i you they it is was".split(),
              "unspaced": list("今天下雨明日東京山川学校先生友達電車水火木金土花鳥風月")}


def made_up_talk(r, vocabulary, dropped):
    """True words, a transcript with line times up to 0.6 s off, and a word pass that misses some."""
    true, lines, t = [], [], 20 + 2 * r.random()
    for n in range(r.randint(4, 12)):
        row = []
        for _ in range(r.randint(1, 9)):
            length = r.uniform(.08, .6)
            row.append({"w": r.choice(vocabulary), "s": round(t, 3), "e": round(t + length, 3), "line": n})
            t += length + (r.uniform(0, .3) if r.random() < .35 else 0)
        floor = lines[-1]["e"] if lines else 0
        s = max(floor, round(row[0]["s"] + r.uniform(-.6, .6), 2))
        lines.append({"s": s, "e": max(s + .05, round(row[-1]["e"] + r.uniform(-.4, .4), 2)),
                      "text": ("" if len(vocabulary[2]) == 1 and "今" in vocabulary else " ").join(w["w"] for w in row) + "."})
        true += row
        t += r.uniform(0, .9)
    words = [w for w in true if r.random() >= dropped]
    return true, lines, [{**w, "w": w["w"] + ("." if w is words[-1] or words[k + 1]["line"] != w["line"] else "")}
                         for k, w in enumerate(words)]


@pytest.mark.parametrize("vocabulary", VOCABULARY)
@pytest.mark.parametrize("dropped,confirmed", [(0, 1), (.03, .75)])
def test_made_up_talks_never_play_the_wrong_words(vocabulary, dropped, confirmed):
    right = held = 0
    for seed in range(150):
        r = random.Random(seed)
        true, lines, words = made_up_talk(r, VOCABULARY[vocabulary], dropped)
        picked = r.sample(range(len(lines)), 2)
        try:
            got = snap(pick(*[(lines[n]["s"], lines[n]["e"]) for n in picked]), words, lines)
        except scout.Unsure:
            held += 1
            continue
        for n, (a, b) in zip(picked, scout.parts(got)):
            want = [w for w in true if w["line"] == n]
            while len(want) > 1 and want[0]["w"] in FILLER:
                want = want[1:]
            sound = [w for w in true if min(b, w["e"]) - max(a, w["s"]) > .001]
            assert [w for w in sound if w["w"] not in FILLER or w in want] == want, (seed, n)
            assert a <= want[0]["s"] and want[-1]["e"] <= b, (seed, n)
        right += 1
    assert right / (right + held) >= confirmed


# ---------------------------------------------------------------- the run, and the cut itself
@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.source, "transcribe_moments", lambda *a, **k: pytest.fail("the words are already there"))
    pipeline._write(tmp_path / "transcript.json", REAL_LINES)
    pipeline._write(tmp_path / "words.json", REAL_WORDS)
    return tmp_path


def moments(root, *picks, **cfg):
    pipeline._write(root / "moments.json", {"scouted": True, "moments": list(picks)})
    return pipeline._moments(root, None, root / "talk.mp4", {"moments": 1, **cfg}, lambda m: None)


def test_one_clip_stops_and_the_others_go_on(root):
    bad, good = {"hook": "a", "start": 3701.26, "end": 3704.39}, {"hook": "b", "start": 3717.98, "end": 3719.26}
    held, cut_ = moments(root, bad, good)                       # "on the first." was heard as "on the earth"
    assert held["start"] == bad["start"] and held["end"] == bad["end"] and "scout_start" not in held      # kept as picked
    assert held["timing_error"].startswith("Could not confirm where the clip ends (61:4") and "earth" in held["timing_error"]
    assert "timing_error" not in cut_ and played(REAL_WORDS, cut_) == ["This has been really, really fun,"]
    assert pipeline._moments(root, None, root / "talk.mp4", {"moments": 1}, lambda m: None) == [held, cut_]    # and stays so


@pytest.mark.parametrize("sync", [None, {"status": "skipped", "method": "disabled"}, {"status": "skipped", "method": "offset"}])
def test_no_setting_skips_the_check(root, sync):
    got, = moments(root, {"hook": "a", "start": 3698.82, "end": 3700.88}, **({"transcript_sync": sync} if sync else {}))
    assert got["timing_error"]


def test_hand_limits_are_only_for_hand_picks(root):
    line = {"hook": "a", "start": 3717.98, "end": 3719.26}
    assert "timing_error" not in moments(root, line)[0]
    hand, = moments(root, {"hook": "a", "start": 3712.016, "end": 3719.26, "by": "hand"})
    assert 3 <= hand["end"] - hand["start"] <= 180


def test_a_project_from_an_older_version_gets_its_edges_checked(root):
    """Saved by the old code: a late start, and an end one sentence on. The pick itself was kept beside them."""
    old = {"hook": "a", "scout_start": 3656.24, "scout_end": 3697.66, "start": 3656.73, "end": 3696.34, "snapped": True}
    got, = moments(root, old)
    text, = played(REAL_WORDS, got)
    assert text.startswith("I really love") and text.endswith("about that stuff")
    film = {"hook": "b", "start": 3717.98, "end": 3711.09, "spans": [{"start": 3717.98, "end": 3719.26}, {"start": 3709.53, "end": 3711.09}]}
    first, = moments(root, film)
    assert first["scout_spans"] == film["spans"] and first["spans"] != film["spans"]
    assert moments(root, first) == [first]                      # from the pick again, not from the last result


def test_new_word_times_reach_an_old_clip_that_is_not_cut_yet_and_no_other(root):
    first, = moments(root, {"hook": "a", "start": 3717.98, "end": 3719.26})
    pipeline._write(root / "words.json", [{**w, "s": 3717.85} if 3717.8 < w["s"] < 3718 else w for w in REAL_WORDS])
    assert moments(root, first) == [first]                      # settled: it keeps its own words
    older = {k: v for k, v in first.items() if k != "heard"}    # saved by a version that did not keep them
    again, = moments(root, older)
    assert again["start"] < 3717.85 < first["start"]
    pipeline._write(root / "clip01" / "cams.json", {})          # cut already: finished work is left alone
    assert moments(root, older) == [older]


def test_no_transcript_no_cut(root):
    pipeline._write(root / "transcript.json", [])
    assert "no transcript" in moments(root, {"hook": "a", "start": 3717.98, "end": 3719.26})[0]["timing_error"]


def test_a_pause_beside_a_pick_is_not_missing_word_timing(root):
    pipeline._write(root / "transcript.json", said(("Wait here.", 0, 4), ("We won.", 4, 8)))
    pipeline._write(root / "words.json", heard("Wait|0|1 here.|3.7|4 We|4|5 won.|7|8"))
    assert moments(root, {"hook": "a", "start": 4, "end": 8})[0]["end"] == 8.05          # the fixture fails if it transcribes


def test_a_trimmed_clip_keeps_the_hand_limits(root, monkeypatch):
    monkeypatch.setattr(pipeline.source, "transcribe_moments", lambda *a, **k: heard("We|0|1 wait.|179|180.5"))
    pipeline._write(root / "transcript.json", said(("We wait.", 0, 180)))
    pipeline._write(root / "moments.json", {"scouted": True, "moments": [{"hook": "a", "start": 0, "end": 4, "snapped": True}]})
    pipeline.trim(root, "clip01", 0, 180)
    got, = pipeline._moments(root, None, root / "talk.mp4", {"moments": 1}, lambda m: None)
    assert "the limit is 180 s" in got["timing_error"]


def test_words_are_heard_again_when_a_picks_neighbours_were_not(root, monkeypatch):
    asked = []
    monkeypatch.setattr(pipeline.source, "transcribe_moments", lambda media, pieces, **k: asked.append(pieces) or REAL_WORDS)
    pipeline._write(root / "words.json", [w for w in REAL_WORDS if 3717.8 <= w["s"] <= 3719.3])
    got, = moments(root, {"hook": "a", "start": 3717.98, "end": 3719.26})
    assert len(asked) == 1 and played(REAL_WORDS, got) == ["This has been really, really fun,"]


def test_a_quiet_word_is_not_a_pause():
    assert cut.pauses([(1, 4)], []) == [(1, 4)]
    assert cut.pauses([(1, 4)], heard("not|2|2.5")) == [(1, 2), (2.5, 4)]
    assert cut.pauses([(1, 4)], heard("not|1.1|1.4 now|1.5|3.8")) == []
    assert cut.pauses([(1, 4)], heard("not|.9|2")) == [(2, 4)]               # hardly any of it was loud enough to count
    assert cut.pauses([(1, 4)], heard("loud|0.5|1.9")) == [(1.5, 4)]        # silence the word timing ran into, past a second
    assert cut.pauses([(1, 4)], heard("train|0.5|1.4")) == [(1.4, 4)]       # its end was too soft to count as sound
    assert cut.pauses([(1, 2)], heard("one|0.5|1.2 two|1.8|2.5")) == [(1.2, 1.8)]
    assert cut.keep_ranges([], 0, .04) == [[0, .04]]                         # a one-word part of a film


def test_captions_list_the_words_that_are_heard():
    words = heard("one|0|1 two|1|2 three|2|3 four|3.3|3.6")
    assert [w["w"] for w in cut.moment_words(words, 1, 3, 1)] == ["two", "three"]
    assert [w["w"] for w in cut.moment_words(words, .95, 3.05, 0)] == ["two", "three"]


def test_fades_leave_the_first_and_last_word_alone():
    assert cut.fades(heard("hi|1|2"), .95, 2.05) == (.02, .02)
    assert cut.fades(heard("hi|1|2"), .995, 2) == (pytest.approx(.005), .002)
    assert cut.fades([], 0, 1) == (.02, .02)


# ---------------------------------------------------------------- what an older project or another tool left behind
FILM = [{"start": 3656.24, "end": 3666.58, "role": "hook"}, {"start": 3717.98, "end": 3719.26, "role": "end"}]
MOVED = [{**s, "start": s["start"] + 1, "end": s["end"] + 1} for s in FILM]


def old_film(root, *answers):
    pipeline._write(root / "answers" / "scout.json", {"moments": list(answers)})
    return moments(root, {"hook": "a", "start": MOVED[0]["start"], "end": MOVED[-1]["end"], "spans": MOVED, "snapped": True})[0]


def test_an_older_film_goes_back_to_the_parts_that_were_picked(root):
    got = old_film(root, {"hook": "b", "spans": MOVED}, {"hook": "a", "spans": [{k: s[k] for k in ("start", "end")} for s in FILM]})
    parts = played(REAL_WORDS, got)
    assert parts[0].startswith("I really love") and parts[1] == "This has been really, really fun,"
    assert got["scout_spans"] == FILM


@pytest.mark.parametrize("answers", [(), ({"hook": "a", "spans": FILM[:1]},), ({"hook": "a", "spans": FILM},) * 2])
def test_an_older_film_whose_parts_are_unknown_stops(root, answers):
    got = old_film(root, *answers)
    assert "Redo the scout" in got["timing_error"] and got["spans"] == MOVED


def test_a_trimmed_whole_take_plays_the_trim(root):
    pipeline._write(root / "transcript.json", said(("Hey.", 0, .9), ("We won today.", 1, 5), ("Next.", 6, 7)))
    pipeline._write(root / "words.json", heard("Hey.|0.1|.8 We|1|2 won|2|3 today.|3|4.9 Next.|6|6.9"))
    pipeline._write(root / "moments.json", {"scouted": True, "moments": [{"hook": "a", "start": 0, "end": 7, "whole": True}]})
    pipeline.trim(root, "clip01", 1, 5)
    got, = pipeline._moments(root, None, root / "talk.mp4", {"moments": 1}, lambda m: None)
    assert [w["w"] for w in got["heard"]] == ["We", "won", "today."] and "whole" not in got
    words, lines = heard("Hey.|0|.7 We|11|12 won.|14|15 Next.|17|18"), said(("We won.", 11, 15))
    older = snap(pick((11, 15), whole=True, trimmed=True), words, lines)
    assert [w["w"] for w in older["heard"]] == ["We", "won."]           # trimmed by a version that left "whole" on it


def test_word_times_that_came_with_the_transcript_are_enough(root):
    """The fixture fails if it transcribes again."""
    words = heard("Hello.|0|1 We|20|21 won.|21|22 Bye.|40|41")
    pipeline._write(root / "words.json", words)
    pipeline._write(root / "transcript.json", said(("Hello.", 0, 14), ("We won.", 20, 22), ("Bye.", 26, 41)))
    assert played(words, moments(root, {"hook": "a", "start": 20, "end": 22})[0]) == ["We won."]


def test_an_empty_transcript_row_stops_nothing(root):
    pipeline._write(root / "transcript.json", [{"s": 1, "e": 2, "text": None}, *REAL_LINES, {"s": 5000, "e": 5001, "text": " "}, None])
    assert played(REAL_WORDS, moments(root, {"hook": "a", "start": 3717.98, "end": 3719.26})[0]) == ["This has been really, really fun,"]


@pytest.mark.parametrize("rows,want", [
    ([{"s": 0, "e": 1, "text": None}, {"s": 1, "e": 2, "text": "Hi."}, {"s": 2, "e": 3, "text": " "}], ["Hi."]),
    ([{"w": "Hi.", "s": 0, "e": 1}, {"w": None, "s": 1, "e": 2}, {"w": "Bye.", "s": 2, "e": 3}], ["Hi.", "Bye."]),
    ([{"start": 0, "end": 1, "text": None}, {"start": 1, "end": 2, "text": "Hi."}], ["Hi."]),
])
def test_empty_rows_are_dropped_when_a_transcript_is_loaded(tmp_path, rows, want):
    path = tmp_path / "talk.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    assert [line["text"] for line in pipeline.source.load_transcript(path)[0]] == want


@pytest.mark.parametrize("rows", [[{"s": 0, "e": 1, "text": None}], [{"s": 0, "e": float("nan"), "text": "Hi."}]])
def test_a_transcript_with_nothing_usable_is_refused(tmp_path, rows):
    path = tmp_path / "talk.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(ValueError, match="not a transcript Zing can read"):
        pipeline.source.load_transcript(path)


def test_the_render_fades_after_the_last_word():
    from myzing.factory import render
    assert render.audio_filter({"audioUntil": 18.0, "duration": 20}) == "atrim=end=18.150,afade=t=out:st=18.000:d=0.15,apad"


def test_a_cut_that_would_lose_part_of_a_word_stops(tmp_path, monkeypatch):
    monkeypatch.setattr("myzing.layout.detector.require_model", lambda: None)
    for name, value in (("run", None), ("ffmpeg", "ffmpeg"), ("silences", []), ("pauses", [(1.2, 1.9)])):
        monkeypatch.setattr(cut, name, lambda *a, value=value, **k: value)
    with pytest.raises(cut.FactoryError, match="cut through"):
        cut.cut(tmp_path, tmp_path / "talk.mp4", heard("We|0|1 won.|1|2"), 0, 2)


def test_a_pause_is_kept_where_only_the_transcript_has_a_word():
    words = heard("We|0|1 won.|4|5")
    got = snap(pick((0, 5)), words, said(("We really won.", 0, 5)))
    assert [w.get("more") for w in got["heard"]] == [True, None]
    assert cut.pauses([(1, 4)], got["heard"]) == [] and cut.pauses([(1, 4)], words) == [(1, 4)]
