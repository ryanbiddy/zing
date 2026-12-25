"""A clip starts on the first word of the sentence it was picked for and ends on the last one.

The word and line times are a short excerpt of a real run (NASA's public-domain podcast): the lines come from the quick
whole-episode speech pass, the words from the careful pass over the picked stretch, and the two disagree.
"""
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


def clip(start, end, lines=LINES):
    got = scout.snap({"start": start, "end": end}, WORDS, segments=lines)
    return [w["w"] for w in cut.moment_words(WORDS, got["start"], got["end"], 0)]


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
