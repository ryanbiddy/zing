"""Does a finished clip play the words that were picked, and does a project keep what a person made?

The cases are in clip_yardstick.py, which also scores any other checkout from the command line. Here they run on this one.

KNOWN_SOUND and KNOWN are the cases Zing gets wrong today, each with the reason. A case in them must still fail in the way
written down: when a fix lands, its case fails here with "now right", and its line comes out. Nothing is skipped, because the
FFmpeg jobs treat a skip or an xfail as a failure.
"""
from __future__ import annotations

import subprocess

import clip_sound as sound
import clip_yardstick as yard
import pytest

CASES = yard.sound_cases()

# case -> what is wrong with it today, and why
KNOWN_SOUND = {
    "touching": ({"stray"}, "the 50 ms kept on each side of a clip plays the neighbours"),
    "short-after": ({"caption text"}, "a word that ends within 0.35 s after the clip is captioned, though it is not heard"),
    "14-pauses": ({"caption time"}, "each join in a cut adds up to one frame, and captions do not know"),
    "29-pauses": ({"caption time"}, "each join in a cut adds up to one frame, and captions do not know"),
    "late-line": ({"missing", "cut short", "caption text"}, "a line's written start is trusted over the word times"),
    "long-line": ({"stray", "caption text"}, "a line's written end is trusted over the word times"),
    "ghost-word": ({"caption text"}, "a word only the careful pass wrote is captioned over silence"),
    "both-misheard": ({"missing", "cut short", "caption text"}, "a repeated \"and\" is dropped as filler; here it is a name"),
    "real-opening": ({"missing", "cut short", "stray", "caption text"}, "the same with a real talk, and the clip runs on into the next line"),
    "quiet-tail": ({"cut short"}, "0.3 s below -32 dB is taken out as a pause, even inside a word"),
    "film-touching": ({"stray"}, "the time kept around each part of a film plays the neighbours"),
    "render-look": ({"cut short"}, "packs with an end card start the fade 150 ms before the last word ends"),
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
]
MOVED = "the moved cut points were saved over the picked ones, and they are trusted without asking for the picks again"
APART = "the two passes are compared only for a supplied transcript, and only for how many words they share"
KNOWN = {
    **dict.fromkeys(HOLDS, APART),
    "hold No. only in the transcript": APART,
    "a re-cut keeps the caption": "a new cut deletes word-fixes.json",
    "a new hook keeps the copy": "caption fixes are made again in the post, over what the person wrote there afterward",
    "a trim keeps the old version whole": "a trim deletes the clip's folder, answers and rating",
    "an interrupted trim keeps the old version whole": "a trim deletes the clip's folder, answers and rating",
    "an older film whose picks are gone stops, first run": MOVED,
    "an older film whose picks are gone stops, second run": MOVED,
    "an older film with its saved answer plays the picks": MOVED,
    "a new scout does not inherit an old rating": "ratings are kept by clip number, and the numbers are used again",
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
    kinds, reason = KNOWN_SOUND[name]
    assert verdict == "wrong", f"{name} is now {verdict}: take it out of KNOWN_SOUND ({reason})"
    assert {kind for kind, _ in why} == kinds, f"{name} is wrong in a new way: {why}"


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
        assert not right, f"now right: take it out of KNOWN ({KNOWN[name]})"
    else:
        assert right, why
