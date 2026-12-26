"""Does a finished clip play the words that were picked, and does a project keep what a person made?

The cases are in clip_yardstick.py, which also scores any other checkout from the command line. Here they run on this one.

KNOWN_SOUND and KNOWN are the cases Zing gets wrong today, each with the reason. A case in them must still fail in the way
written down: when a fix lands, its case fails here with "now right", and its line comes out. If it fails in another way, such as
a crash, that is reported too. Nothing is skipped, because the
FFmpeg jobs treat a skip or an xfail as a failure.
"""
from __future__ import annotations

import re
import subprocess

import clip_sound as sound
import clip_yardstick as yard
import pytest

CASES = yard.sound_cases()

NEXT = "thank you so much for coming on the podcast today and describing the inside experience."       # the line after the pick
# case -> everything that is wrong with it today (see yard.gist), and why
KNOWN_SOUND = {
    "touching": ({"stray Before., a sliver", "stray After., a sliver"}, "the 50 ms kept on each side of a clip plays the neighbours"),
    "short-after": ({"caption text: We went home. No."}, "a word that ends within 0.35 s after the clip is captioned, though it is not heard"),
    "14-pauses": ({"caption time: early by less than 0.25 s"}, "each join in a cut adds up to one frame, and captions do not know"),
    "29-pauses": ({"caption time: early by less than 0.25 s"}, "each join in a cut adds up to one frame, and captions do not know"),
    "late-line": ({"missing I", "cut short really, less than half left", "caption text: love it."}, "a line's written start is trusted over the word times"),
    "long-line": ({"stray Thanks", "stray all.", "caption text: We won today Thanks all."}, "a line's written end is trusted over the word times"),
    "ghost-word": ({"caption text: We like that stuff That's."}, "a word only the careful pass wrote is captioned over silence"),
    "both-misheard": ({"missing Anne", "cut short and, less than half left", "caption text: Kayla, this was fun."}, "a repeated \"and\" is dropped as filler; here it is a name"),
    "real-opening": ({"missing Anne", "cut short and, less than half left", *(f"stray {w}" for w in NEXT.split()),
                      f"caption text: kayla this has been so fun {NEXT} This"}, "the same with a real talk, and the clip runs on into the next line"),
    "quiet-tail": ({"cut short disagree., less than half left"}, "0.3 s below -32 dB is taken out as a pause, even inside a word"),
    "film-touching": ({"stray One., a sliver", "stray Two., a sliver", "stray Three., a sliver", "stray Four., a sliver"}, "the time kept around each part of a film plays the neighbours"),
    "render-look": ({"cut short w2., more than half left"}, "packs with an end card start the fade 150 ms before the last word ends"),
}

HOLDS = [f"hold {a} {b}" for x, y in yard.HOLD for a, b in ((x, y), (y, x))]
PLAYS = [f"play {a} {b}" for x, y in yard.PLAY for a, b in ((x, y), (y, x))]
CHECKS = [
    *HOLDS, "hold No. only in the transcript", "hold No. only in the careful pass", *PLAYS,
    "a caption fix is saved", "a second run changes nothing", "the torn clip is cut again",
    *(f"a re-cut keeps the {k}" for k in yard.MINE), "a re-cut leaves the other clip alone", "running clip 2 leaves clip 1's work alone",
    *(f"a new hook keeps the {k}" for k in ("caption", "copy", "rating")), "a trim by eye plays the whole words",
    "a trim makes the new clip", "a trim keeps the old version whole",
    "an interrupted trim still ends in the new clip", "an interrupted trim keeps the old version whole",
    "an older trim of a whole take still plays the trim, first run", "an older trim of a whole take still plays the trim, second run",
    "an older film whose picks are gone stops, first run", "an older film whose picks are gone stops, second run",
    "an older film with its saved answer plays the picks", "a new scout does not inherit an old rating",
    *(f"nothing fails on the way: {story.__name__}" for story in yard.STORIES),
]
MOVED = "the moved cut points were saved over the picked ones, and they are trusted without asking for the picks again"
APART = "the two passes are compared only for a supplied transcript, and only for how many words they share"
LOST = "lost: caption, copy, rating, plan answer, copy answer"
SNAPPED = re.escape("plays love the spacewalk training we do, and I've been helping out a little bit with the next generation space suit "
                    "that we'll wear on the next moonwalk, the Exploration EMU or XEMU. kayla this has been so fun " + NEXT + " This")
KNOWN = {                                       # check -> (all that happens instead, as a pattern; why)
    **{f"hold {a} {b}": (re.escape(f"plays {b!r}"), APART) for x, y in yard.HOLD for a, b in ((x, y), (y, x))},
    "hold No. only in the transcript": ("plays 'We won.'", APART),
    "a re-cut keeps the caption": ("plays We win.", "a new cut deletes word-fixes.json"),
    "a new hook keeps the copy": ("post: It was a big Wynn.", "caption fixes are made again in the post, over what the person wrote there afterward"),
    "a trim keeps the old version whole": (LOST, "a trim deletes the clip's folder, answers and rating"),
    "an interrupted trim keeps the old version whole": (rf"(\d+) of \1 steps: {{'{LOST}': \1}}", "a trim deletes the clip's folder, answers and rating"),
    "nothing fails on the way: trimmed": (r"TypeError\(\"'NoneType' object is not subscriptable\"\)",
                                          "a trim cut off after it deleted words.json leaves cams.json, and the clip crashes on every later run"),
    "an older film whose picks are gone stops, first run": (SNAPPED, MOVED),
    "an older film whose picks are gone stops, second run": (SNAPPED, MOVED),
    "an older film with its saved answer plays the picks": (SNAPPED, MOVED),
    "a new scout does not inherit an old rating": ("rating: post my favorite", "ratings are kept by clip number, and the numbers are used again"),
}


@pytest.fixture(scope="session")
def listened(tmp_path_factory):
    named = {c.name: c for c in CASES}
    jobs = [(c.name, c, None) for c in CASES] + [(f"broken-{k}", named[v[0]], k) for k, v in yard.BREAKS.items()]
    return yard.try_all(jobs, tmp_path_factory.mktemp("listened"))


@pytest.fixture(scope="session")
def lived(tmp_path_factory):
    folder = tmp_path_factory.mktemp("lived")
    (folder / "talks").mkdir()
    with yard.zing(folder / "home", ffmpeg=False):
        return {**yard.disagreements(folder / "talks"), **yard.histories(folder / "lives")}


@pytest.mark.ffmpeg
def test_a_clean_file_measures_right(tmp_path):
    """The ruler itself: a file FFmpeg only encoded, with no cut in it, must measure as written."""
    truth = next(c for c in CASES if c.name == "quiet-tail").truth
    sound.write_talk(tmp_path / "talk.mkv", truth, 6)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "talk.mkv"), "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k",
                    str(tmp_path / "talk.mp4")], check=True)
    heard, other = sound.listen(sound.decode(tmp_path / "talk.mp4")[0], truth)
    assert [h.word for h in heard] == list(range(len(truth)))
    for h, w in zip(heard, truth):
        assert abs(h.s - w.s) < sound.EDGE_S and abs(h.e - w.e) < sound.EDGE_S and h.level > .8, (w, h)
    assert other < sound.LOUD * .3


@pytest.mark.ffmpeg
@pytest.mark.parametrize("name", [c.name for c in CASES])
def test_the_file_plays_the_picked_words(listened, name):
    verdict, why = listened[name]
    if name not in KNOWN_SOUND:
        assert verdict != "wrong", why
        return
    known, reason = KNOWN_SOUND[name]
    assert verdict == "wrong", f"{name} is now {verdict}: take it out of KNOWN_SOUND ({reason})"
    assert yard.gist(why) == known, f"{name} is wrong in a new way: {why}"


@pytest.mark.ffmpeg
@pytest.mark.parametrize("name", yard.BREAKS)
def test_a_broken_cut_is_caught(listened, name):
    """The control: without these, a yardstick that hears nothing would pass everything."""
    _, kind, about = yard.BREAKS[name]
    verdict, why = listened[f"broken-{name}"]
    assert verdict == "wrong" and kind in {k for k, _ in why}, f"{about}: {verdict}, {why}"


def test_every_check_is_listed(lived):
    assert sorted(lived) == sorted(CHECKS), lived
    assert set(KNOWN) <= set(CHECKS) and set(KNOWN_SOUND) <= {c.name for c in CASES}


@pytest.mark.parametrize("name", CHECKS)
def test_a_project_keeps_its_words_and_work(lived, name):
    right, why = lived[name]
    if name in KNOWN:
        instead, reason = KNOWN[name]
        assert not right, f"now right: take it out of KNOWN ({reason})"
        assert re.fullmatch(instead, why), f"wrong in a new way: {why!r}, not {instead!r}"
    else:
        assert right, why
