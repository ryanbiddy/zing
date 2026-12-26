"""The yardstick for factory clip edges: run a Zing checkout on talks whose truth is known, then listen to what it made.

    python tests/clip_yardstick.py CHECKOUT                      # the fixed cases, as a table
    python tests/clip_yardstick.py CHECKOUT --random 500 --first 1000 --jobs 8
    python tests/clip_yardstick.py CHECKOUT --page               # a real page render, by hand: needs `zing factory setup`

CHECKOUT is any folder with that version's src/, so one copy of this file scores every version. It needs FFmpeg and no speech
model or graphics card: both speech passes are written by hand, right or wrong, beside the truth.

A clip is ``right``, ``refused`` (no clip, and a reason), or ``wrong``. A refusal is fine only where a case says so.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import random
import re
import shutil
import statistics
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

HERE = Path(__file__).parent
if __name__ == "__main__" and len(sys.argv) > 1:                 # before Zing is imported
    sys.path[:0] = [str(Path(sys.argv[1]).resolve() / "src"), str(HERE)]

import clip_sound as sound
from clip_sound import CLICK_S, EDGE_S, FRAME_S, Word

from myzing.factory import cut, edit, judge, pipeline, postcopy, render, source
from myzing.factory.judge import NeedsAnswer
from myzing.factory.tools import FactoryError

HISTORY = HERE / "fixtures" / "clip-history"


# ------------------------------------------------------------------------------------------------------------- the talks
def words(text: str) -> list[Word]:
    """"We|1|2 won.|2|3" -> Words. A fourth number is where the word turns quiet."""
    return [Word(w, float(s), float(e), float(q[0]) if q else None) for w, s, e, *q in (x.split("|") for x in text.split())]


def rows(text: str) -> list[dict]:
    return [{"w": w.text, "s": w.s, "e": w.e} for w in words(text)]


def lines(*items) -> list[dict]:
    return [{"text": text, "s": s, "e": e} for text, s, e in items]


class Case(NamedTuple):
    name: str
    about: str
    truth: list[Word]
    said: list[dict]                    # the rough transcript, with line times
    timed: list[dict]                   # the careful pass, with word times
    moment: dict
    want: list[int]                     # the truth's words that must play, in order
    refusal: bool = False               # stopping with a reason is as good
    rough: tuple[int, ...] = ()         # words the careful pass itself timed wrong: their caption can't be held to the sound
    also: dict = {}                     # word -> other caption text nobody could know is wrong
    pack: str | None = None             # render it too, and judge the finished file


def talk(name, about, truth, said, moment, want, *, timed=None, **more) -> Case:
    truth = words(truth)
    timed = rows(timed) if timed else [{"w": w.text, "s": w.s, "e": w.e} for w in truth]
    return Case(name, about, truth, lines(*said), timed, {"hook": "Hook", "start": moment[0], "end": moment[1], **more.pop("extra", {})},
                list(want), **more)


def steps(count: int, *, word: float, gap: float, start=1.):
    """``count`` one-word sentences with a pause after each, after a "Before." and with an "After." behind them."""
    out, at = ["Before.|0|0.6"], start
    for n in range(count):
        out.append(f"w{n}.|{at:.3f}|{at + word:.3f}")
        at += word + gap
    out.append(f"After.|{at + .2:.3f}|{at + .8:.3f}")
    ws = words(" ".join(out))
    return ws, [(w.text, w.s, w.e) for w in ws]


def pauses(name, about, joins, *, word, gap, start=1., **more) -> Case:
    ws, said = steps(joins + 1, word=word, gap=gap, start=start)
    return Case(name, about, ws, lines(*said), [{"w": w.text, "s": w.s, "e": w.e} for w in ws],
                {"hook": "Hook", "start": ws[1].s, "end": ws[-2].e}, list(range(1, joins + 2)), **more)


PLAIN = "Before.|0|.6 We|1|1.4 went|1.4|1.9 home.|1.9|2.4 After.|2.9|3.5"
PLAIN_SAID = (("Before.", 0, .6), ("We went home.", 1, 2.4), ("After.", 2.9, 3.5))


def sound_cases() -> list[Case]:
    """The talks that are cut for real and listened to."""
    look, plain = "desk", next(n for n in ("launch", "documentary", "swiss", "zing") if not render.theme(n).get("look"))
    out = [
        talk("plain", "both passes agree and there is room on both sides", PLAIN, PLAIN_SAID, (1, 2.4), [1, 2, 3]),
        talk("close", "a neighbour ends 60 ms before the clip and one starts 60 ms after it",
             "Before.|0|.94 We|1|1.4 went|1.4|1.9 home.|1.9|2.4 After.|2.46|3.5",
             (("Before.", 0, .94), ("We went home.", 1, 2.4), ("After.", 2.46, 3.5)), (1, 2.4), [1, 2, 3]),
        talk("touching", "the neighbours touch the clip on both sides",
             "Before.|0|1 We|1|1.4 went|1.4|1.9 home.|1.9|2.4 After.|2.4|3.5",
             (("Before.", 0, 1), ("We went home.", 1, 2.4), ("After.", 2.4, 3.5)), (1, 2.4), [1, 2, 3]),
        talk("short-before", "a short word ends just before the clip",
             "Hm.|0|.4 Oh.|.75|.93 We|1|1.4 went|1.4|1.9 home.|1.9|2.4 After.|3|3.5",
             (("Hm.", 0, .4), ("Oh.", .75, .93), ("We went home.", 1, 2.4), ("After.", 3, 3.5)), (1, 2.4), [2, 3, 4]),
        talk("short-after", "a short word starts just after the clip",
             "Before.|0|.6 We|1|1.4 went|1.4|1.9 home.|1.9|2.4 No.|2.47|2.7 After.|3|3.5",
             (("Before.", 0, .6), ("We went home.", 1, 2.4), ("No.", 2.47, 2.7), ("After.", 3, 3.5)), (1, 2.4), [1, 2, 3]),
        pauses("one-pause", "one pause is taken out", 1, word=.5, gap=.9),
        pauses("3-pauses", "three pauses are taken out", 3, word=.5, gap=.9),
        pauses("14-pauses", "14 pauses are taken out", 14, word=.323, gap=.6),
        pauses("29-pauses", "29 pauses are taken out", 29, word=.123, gap=.485, start=1.058),
        talk("late-line", "the transcript starts the line 0.9 s after its first word",
             "Right.|0|.5 I|1|1.3 really|1.3|2 love|2|2.4 it.|2.4|2.8 Next.|3.3|4",
             (("Right.", 0, .5), ("I really love it.", 1.9, 2.8), ("Next.", 3.3, 4)), (1.9, 2.8), [1, 2, 3, 4], refusal=True),
        talk("long-line", "the transcript ends the line inside the next sentence",
             "Right.|0|.5 We|1|1.3 won|1.3|2 today|2|2.5 Thanks|2.6|3 all.|3|3.5 Bye.|4|4.6",
             (("Right.", 0, .5), ("We won today.", 1, 3), ("Thanks all.", 3, 3.5), ("Bye.", 4, 4.6)), (1, 3), [1, 2, 3], refusal=True),
        talk("far-word-after", "only the careful pass has a word, seven seconds after the pick",
             "We|1|2 won.|3|4 Again.|11|12 Thanks.|13|14", (("We won.", 1, 4), ("Thanks.", 13, 14)), (1, 4), [0, 1], refusal=True,
             timed="We|1|2 won|3|4 Again.|11|12 Thanks.|13|14"),
        talk("far-word-before", "only the careful pass has a word, ten seconds before the pick",
             "Before.|0|1 Stop.|1.1|1.5 We|11|12 won.|13|14 Next.|15|16", (("Before.", 0, 1), ("We won.", 11, 14), ("Next.", 15, 16)),
             (11, 14), [2, 3], refusal=True, timed="Before.|0|1 Stop|1.1|1.5 we|11|12 won.|13|14 Next.|15|16"),
        talk("ghost-word", "the careful pass writes a word over silence at the end",
             "Right.|0|.5 We|1|1.5 like|1.5|2 that|2|2.3 stuff.|2.3|2.9 But|4.5|4.8 then|4.8|5.2 no.|5.2|5.6",
             (("Right.", 0, .5), ("We like that stuff.", 1, 2.9), ("But then no.", 4.5, 5.6)), (1, 2.9), [1, 2, 3, 4], refusal=True,
             timed="Right.|0|.5 We|1|1.5 like|1.5|2 that|2|2.3 stuff|2.3|2.9 That's.|3.2|3.7 But|4.5|4.8 then|4.8|5.2 no.|5.2|5.6"),
        talk("both-misheard", "both passes write \"Anne and\" as \"and and\", so the opening looks like filler",
             "Moonwalking.|0|.7 Anne|1.2|1.6 and|1.6|1.9 Kayla|1.9|2.3 this|2.3|2.5 was|2.5|2.8 fun.|2.8|3.3 Thanks.|3.8|4.5",
             (("Moonwalking.", 0, .7), ("And, and Kayla, this was fun.", 1.2, 3.3), ("Thanks.", 3.8, 4.5)), (1.2, 3.3), range(1, 7),
             timed="Moonwalking.|0|.7 and|1.2|1.6 and|1.6|1.9 Kayla,|1.9|2.3 this|2.3|2.5 was|2.5|2.8 fun.|2.8|3.3 Thanks.|3.8|4.5",
             refusal=True, also={1: {"and"}}),
        real_opening(),
        talk("quiet-tail", "the last word trails off for more than a second",
             "Right.|0|.5 We|1.2|1.6 disagree.|2|4.2|2.8 Next.|5|5.6", (("Right.", 0, .5), ("We disagree.", 1.2, 4.2), ("Next.", 5, 5.6)),
             (1.2, 4.2), [1, 2]),
        talk("film", "two parts with room around them",
             "One.|0|.6 We|1|1.4 win.|1.4|2 Two.|2.5|3 Three.|4|4.5 She|5|5.4 wins.|5.4|6 Four.|6.5|7",
             (("One.", 0, .6), ("We win.", 1, 2), ("Two.", 2.5, 3), ("Three.", 4, 4.5), ("She wins.", 5, 6), ("Four.", 6.5, 7)),
             (1, 6), [1, 2, 5, 6], extra={"spans": [{"start": 1, "end": 2}, {"start": 5, "end": 6}]}),
        talk("film-near", "two parts whose neighbours stop 80 ms short of them",
             "One.|0|.92 We|1|1.4 win.|1.4|2 Two.|2.08|3 Three.|4|4.92 She|5|5.4 wins.|5.4|6 Four.|6.08|7",
             (("One.", 0, .92), ("We win.", 1, 2), ("Two.", 2.08, 3), ("Three.", 4, 4.92), ("She wins.", 5, 6), ("Four.", 6.08, 7)),
             (1, 6), [1, 2, 5, 6], extra={"spans": [{"start": 1, "end": 2}, {"start": 5, "end": 6}]}),
        talk("film-touching", "two parts whose neighbours touch them",
             "One.|0|1 We|1|1.4 win.|1.4|2 Two.|2|3 Three.|3|5 She|5|5.4 wins.|5.4|6 Four.|6|7",
             (("One.", 0, 1), ("We win.", 1, 2), ("Two.", 2, 3), ("Three.", 3, 5), ("She wins.", 5, 6), ("Four.", 6, 7)),
             (1, 6), [1, 2, 5, 6], extra={"spans": [{"start": 1, "end": 2}, {"start": 5, "end": 6}]}),
    ]
    rendered = pauses("", "", 2, word=.5, gap=.9)
    out += [rendered._replace(name="render-plain", about="the finished MP4 of a pack with the ordinary end fade", pack=plain),
            rendered._replace(name="render-look", about="the finished MP4 of a pack with an end card", pack=look)]
    return out


def real_opening() -> Case:
    """The NASA line whose first two words were lost. Both passes' words and times are the real ones; the talk is tones."""
    data = json.loads((HISTORY / "nasa.json").read_text(encoding="utf-8"))
    base, end = 3706., 3722.
    truth = [Word(w["w"], round(w["s"] - base, 3), round(w["e"] - base, 3)) for w in data["said_out_loud"]]
    said = [{**x, "s": round(x["s"] - base, 3), "e": round(x["e"] - base, 3)} for x in data["lines"] if base < x["s"] < end]
    timed = [{**w, "s": round(w["s"] - base, 3), "e": round(w["e"] - base, 3)} for w in data["words"] if base < w["s"] < end]
    first = next(i for i, w in enumerate(truth) if w.text == "Anne")
    last = next(i for i, w in enumerate(truth) if w.text == "fun")
    return Case("real-opening", "the same mistake with a real talk's two transcripts", truth, said, timed,
                {"hook": "Hook", "start": round(3712.016 - base, 3), "end": round(3714.0 - base, 3)}, list(range(first, last + 1)),
                refusal=True, rough=(first,), also={first: {"and"}})


ERRORS = ("none", "none", "touching", "late line", "early line", "long line", "far word", "opening lost", "ending lost", "film")


def random_case(seed: int) -> Case:
    """A made-up talk with one thing wrong in one speech pass. What must play is written down before anything goes wrong."""
    rng = random.Random(seed)
    error, at, truth, sentences = ERRORS[seed % len(ERRORS)], rng.uniform(.1, .8), [], []
    count = rng.randint(5, 7)
    first = rng.randint(1, 2)
    last = rng.randint(first, count - 2)
    for n in range(count):
        size = rng.randint(2, 5)
        sentences.append(range(len(truth), len(truth) + size))
        for k in range(size):
            long = rng.choice((.12, .2, .3, .45, .7))
            truth.append(Word(f"{'abcdefg'[n]}{k}" + "." * (k == size - 1), round(at, 3), round(at + long, 3)))
            at += long + rng.choice((0, 0, 0, .06, .25, 1.1) if k < size - 1 else (.12, .4, .8, 1.6))
        if error == "touching" and n in (first - 1, last):
            at = truth[-1].e
    said = [[" ".join(truth[k].text for k in s), truth[s[0]].s, truth[s[-1]].e] for s in sentences]
    timed = [{"w": w.text, "s": w.s, "e": w.e} for w in truth]
    want, extra = list(range(sentences[first][0], sentences[last][-1] + 1)), {}
    if error == "film":
        last = max(last, first + 1)
        want = [*sentences[first], *sentences[last]]
        extra = {"spans": [{"start": said[k][1], "end": said[k][2]} for k in (first, last)]}
    start, end = said[first][1], said[last][2]
    if error in ("late line", "early line"):
        by = rng.uniform(.2, .9)
        said[first][1] = start = round(max(said[first - 1][2], start - by) if error == "early line" else min(start + by, said[first][2] - .1), 3)
    elif error == "long line":
        said[last][2] = end = round(min(end + rng.uniform(.2, .9), said[last + 1][2] - .1), 3)
        said[last + 1][1] = max(said[last + 1][1], end)
    elif error == "far word":                       # said long after the pick, and only the careful pass wrote it down
        far = Word("zz.", round(at + 7, 3), round(at + 7.5, 3))
        truth, timed = [*truth, far], [*timed, {"w": "zz.", "s": far.s, "e": far.e}]
    elif error == "opening lost":
        timed = [w for w in timed if w["w"] != truth[want[0]].text]
    elif error == "ending lost":
        timed = [w for w in timed if w["w"] != truth[want[-1]].text]
    return Case(f"{seed}-{error.replace(' ', '-')}", error, truth, lines(*said), timed,
                {"hook": "Hook", "start": start, "end": end, **extra}, want, refusal=error not in ("none", "touching", "film"))


# --------------------------------------------------------------------------------------------------- running a checkout
TALKS: dict[str, list[dict]] = {}       # media file -> what the careful pass hears in it
BROKEN: dict[str, str] = {}             # project -> the way its copy of Zing is broken on purpose
CRASHES: dict[str, BaseException] = {}
FAILED: list[BaseException] = []        # every clip that stopped for any reason but a question to answer
CUTS: Counter = Counter()               # clip folder -> how often it was cut


def _of(table: dict, *args):
    text = " ".join(map(str, args)).replace("\\", "/")
    return next((v for k, v in list(table.items()) if k in text), None)      # a copy: other threads add to it


def _key(path) -> str:
    return str(Path(path).resolve()).replace("\\", "/") + "/"


def _break_cut(kind: str | None, args: list) -> list:
    """Spoil the last step of a cut the way a bug would."""
    script = next((Path(args[i + 1]) for i, a in enumerate(args) if str(a) == "-filter_complex_script"), None)
    if script is None or kind not in ("shift", "stray", "drop", "frames"):
        return args
    text, turn = script.read_text(encoding="utf-8"), iter(range(10 ** 6))
    if kind == "shift":
        text = re.sub(r"atrim=([\d.]+):([\d.]+)", lambda m: f"atrim={float(m[1]) + .25:.3f}:{float(m[2]) + .25:.3f}", text)
    elif kind in ("stray", "drop"):
        move = -.05 if kind == "stray" else .95                 # 0.95 s into "plain" is its third word
        text = re.sub(r"trim=([\d.]+):", lambda m: f"trim={float(m[1]) + move:.3f}:" if next(turn) < 2 else m[0], text)
    else:
        text = re.sub(r"\[a(\d+)\];", rf",apad=pad_dur={FRAME_S:.4f}[a\1];", text)
    script.write_text(text, encoding="utf-8")
    return args


def _break_render(kind: str | None, args: list) -> list:
    args = list(args)
    if kind == "tail" and "-t" in args:
        at = args.index("-t") + 1
        args[at] = float(args[at]) + 4
    if kind == "fade" and "-af" in args:
        at = args.index("-af") + 1
        args[at] = re.sub(r"st=([\d.]+)", lambda m: f"st={float(m[1]) - .3:.3f}", args[at])
    if kind == "length" and "-t" in args:
        at = args.index("-t") + 1
        args[at] = float(args[at]) - .6
    return args


def _frames(data, data_file, frames, **kwargs):
    """Stands in for the page: a black picture for every frame. The sound, the timing and the last FFmpeg step are real."""
    from PIL import Image
    data_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    frames.mkdir(exist_ok=True)
    first = frames / "00001.jpg"
    Image.new("RGB", (72, 128)).save(first)
    for n in range(2, round(data["duration"] * data.get("fps", 30)) + 1):
        shutil.copyfile(first, frames / f"{n:05d}.jpg")


def _cams(d):
    count = len(list((d / "frames").glob("*.jpg")))
    pipeline._write(d / "cams.json", {"cams": [{"from": 0, "to": count / 30, "mode": "face", "cx": .5, "cy": .4, "fh": .2}],
                                      "size": [64, 64], "frames": count, "burn_top": None})


@contextmanager
def zing(home: Path, *, ffmpeg=True, page=False):
    """Zing with the camera, the speech model and (unless ``page``) the browser taken out. Without ``ffmpeg`` cuts are empty files."""
    real = SimpleNamespace(cut_run=cut.run, render_run=render.run, cut=cut.cut, clip=pipeline._clip)
    lengths: dict[str, float] = {}

    def cut_run(*args, **kwargs):
        if ffmpeg:
            return real.cut_run(*_break_cut(_of(BROKEN, *args), list(args)), **kwargs)
        if "-t" in args:
            lengths[str(args[-1])] = float(args[args.index("-t") + 1])
        if str(args[-1]).endswith(".mp4"):
            Path(args[-1]).write_bytes(b"cut")
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    def cut_one(d, *args, **kwargs):
        info = real.cut(d, *args, **kwargs)
        CUTS[_key(d)] += 1
        kind = _of(BROKEN, _key(d))
        if kind in ("drift", "late"):                          # captions run 87 ms early by the end, as on a real clip
            saved = pipeline._read(d / "words.json")
            last = saved["words"][-1]["oe"]
            for w in saved["words"]:
                w["os"], w["oe"] = (round(t + .3 if kind == "late" else t - .087 * t / last, 3) for t in (w["os"], w["oe"]))
            pipeline._write(d / "words.json", saved)
        return info

    def clip(project, i, *args, **kwargs):
        CRASHES.pop(f"{_key(project)}{i}", None)
        try:
            return real.clip(project, i, *args, **kwargs)
        except Exception as exc:
            CRASHES[f"{_key(project)}{i}"] = exc
            if not isinstance(exc, NeedsAnswer):
                FAILED.append(exc)
            raise

    swaps = [patch("myzing.layout.detector.require_model", lambda *a, **k: None), patch.object(cut, "run", cut_run),
             patch.object(cut, "cut", cut_one), patch.object(cut, "cams", _cams), patch.object(pipeline, "_clip", clip),
             patch.object(source, "transcribe_moments", lambda media, *a, **k: [dict(w) for w in TALKS[_key(media)]]),
             patch.object(render, "warn_uhd", lambda *a, **k: None),
             patch.object(render, "run", lambda *a, **k: real.render_run(*_break_render(_of(BROKEN, *a), list(a)), **k)),
             patch.dict(os.environ, {"ZING_HOME": str(home), "UOINK_URL": "http://127.0.0.1:1"})]
    if not page:
        swaps.append(patch.object(render, "capture", _frames))
    if not ffmpeg:
        swaps += [patch.object(cut, "ffmpeg", lambda: "ffmpeg"), patch.object(cut, "silences", lambda *a: []),
                  patch.object(cut, "_duration", lambda path: lengths[str(path)])]
    for swap in swaps:
        swap.start()
    try:
        yield
    finally:
        for swap in reversed(swaps):
            swap.stop()


def project(folder: Path, media: Path, moments: list[dict], said: list[dict], timed: list[dict], **settings) -> Path:
    TALKS[_key(media)] = timed
    root = Path(pipeline.init(folder, media, moments=1, offline=True, upscale=False, parallax=False,
                              **{"shapes": [], "pack": "desk", **settings})["project"])
    for name, value in (("transcript", said), ("words", timed), ("moments", {"scouted": True, "moments": moments})):
        pipeline._write(root / f"{name}.json", value)
    return root


def run(root: Path, **kwargs) -> dict:
    return pipeline.run(root, judge.Judge(root), say=lambda m: None, **kwargs)


PLAN = {"hook": "Hook", "hook_until": 2.5, "shots": [{"from": 0, "layout": "solo"}]}


def answer(root: Path, clip: str, **copy) -> None:
    pipeline.answer(root, f"{clip}-plan", PLAN)
    pipeline.answer(root, f"{clip}-copy", {**{k: "Great" for k in postcopy.FIELDS}, **copy})


def stopped(root: Path, i: int = 1) -> str | None:
    """Why the clip is not done, or None. What went wrong comes first: a file on disk never outranks it.

    Only Zing's own message, given before anything was cut, is a refusal."""
    failure, made = CRASHES.get(f"{_key(root)}{i}"), (root / f"clip{i:02d}" / "cut.mp4").is_file()
    held = pipeline.load_moments(root)["moments"][i - 1].get("timing_error")
    if failure and not isinstance(failure, (NeedsAnswer, FactoryError)):
        return f"crashed: {failure!r}"
    if made and isinstance(failure, FactoryError):
        return f"failed after the cut: {failure}"
    if held or isinstance(failure, FactoryError) and str(failure).strip():
        return f"refused: {held or failure}"
    return None if made else f"no clip and no reason: {failure!r}"


# ------------------------------------------------------------------------------------------------------------- the verdict
def plainly(text: str) -> str:
    return re.sub(r"[^a-z0-9']", "", text.lower())


def judge_clip(case: Case, file: Path, captions: list[dict], *, picture=True) -> list[tuple[str, str]]:
    """What is wrong with a finished file, as (kind, detail). Empty when it is right."""
    heard_sound, grey, length = sound.decode(file)
    heard, other = sound.listen(heard_sound, case.truth)
    if case.pack and heard:                                     # a finished clip is brought to one loudness on purpose:
        turned = statistics.median(h.loudest for h in heard)    # judge its words beside each other
        heard, other = sound.listen(heard_sound / turned, case.truth)
    bad, name = [], lambda n: f'"{case.truth[n].text}"'
    for h in heard:
        if h.word not in case.want:
            bad.append(("stray", f"{(h.e - h.s) * 1000:.0f} ms of {name(h.word)} at {h.s:.2f}"))
    if other > sound.LOUD * .3:                                 # AAC's own noise reaches a fifth in the first 30 ms of a file
        bad.append(("unknown sound", f"{other:.3f}"))
    found = {n: [h for h in heard if h.word == n] for n in case.want}
    for n in case.want:
        if not found[n]:
            bad.append(("missing", name(n)))
        elif len(found[n]) > 1:
            bad.append(("broken up", f"{name(n)} plays in {len(found[n])} pieces"))
    order = [h.word for h in heard if h.word in case.want]
    if sorted(order) != order and case.want == sorted(case.want):
        bad.append(("order", str(order)))
    clipped = set()
    for n in case.want:
        for h in found[n][:1]:
            true = case.truth[n].e - case.truth[n].s
            if len(found[n]) == 1 and h.e - h.s < true - CLICK_S:
                bad.append(("cut short", f"{name(n)} plays {h.e - h.s:.3f} of {true:.3f} s"))
                clipped.add(n)
            elif h.loudest > 1.3:
                bad.append(("too loud", f"{name(n)} reaches {h.loudest:.0%} of its level"))
            elif h.level < .7:
                bad.append(("faded", f"{name(n)} falls to {h.level:.0%} of its level"))
    if heard and heard[0].s > .3:
        bad.append(("late start", f"{heard[0].s:.2f} s of nothing"))
    for a, b in zip(heard, heard[1:]):                          # a pause of 0.3 s or less is left alone
        if b.s - a.e > .4:
            bad.append(("dead air", f"{b.s - a.e:.2f} s of nothing after {name(a.word)}"))
    room = .3 if not case.pack else 2.5 if render.theme(case.pack).get("look") else 1.       # an end card is 1.9 s
    if heard and length - heard[-1].e > room:
        bad.append(("late end", f"{length - heard[-1].e:.2f} s of nothing"))
    if picture:
        for n in case.want:
            for h in found[n][:1]:
                shown = grey[round((h.s + FRAME_S) * 30 + .5):int((h.e - FRAME_S) * 30 - .5) + 1]
                if len(shown) and abs(shown - sound.shade(n)).max() > 15:
                    bad.append(("picture", f"another word's picture during {name(n)}"))
    written = [plainly(w["w"]) for w in captions]
    texts = [{plainly(case.truth[n].text), *case.also.get(n, ())} for n in case.want]
    if len(written) != len(texts) or any(w not in t for w, t in zip(written, texts)):
        bad.append(("caption text", " ".join(w["w"] for w in captions)))
    else:
        off = [(max((w["os"] - found[n][0].s, 0 if n in clipped else w["oe"] - found[n][-1].e), key=abs), n)
               for w, n in zip(captions, case.want) if found[n] and n not in case.rough]
        most, n = max(off, key=lambda x: abs(x[0]), default=(0, 0))
        if abs(most) > FRAME_S + EDGE_S / 2:
            bad.append(("caption time", f"{name(n)} is {abs(most) * 1000:.0f} ms {'late' if most > 0 else 'early'}, "
                                        f"first word {off[0][0] * 1000:+.0f}, last {off[-1][0] * 1000:+.0f}"))
    return bad


def gist(why: list[tuple[str, str]]) -> set[str]:
    """All that is wrong, with sizes in words: the exact numbers differ a little between FFmpeg versions."""
    def say(kind, detail):
        if kind == "caption text":
            return f"{kind}: {detail}"
        said, numbers = " ".join([kind, *re.findall(r'"(.*?)"', detail)]), [float(x) for x in re.findall(r"[\d.]*\d", re.sub(r'".*?"', "", detail))]
        if kind == "stray":
            return said + (", a sliver" if numbers[0] < 80 else "")
        if kind == "cut short":
            return said + (", less than half left" if numbers[0] < numbers[1] / 2 else ", more than half left")
        if kind == "caption time":                                  # which word is worst is a matter of a millisecond
            return f"{kind}: {'early' if 'early' in detail else 'late'} by {'less' if numbers[0] < 250 else 'more'} than 0.25 s"
        return said
    return {say(*x) for x in why}


def try_case(case: Case, folder: Path, *, broken: str | None = None, page=False) -> tuple[str, list[tuple[str, str]]]:
    """(right, refused or wrong; why)"""
    folder.mkdir(parents=True, exist_ok=True)
    media = folder / "talk.mkv"
    sound.write_talk(media, case.truth, case.truth[-1].e + 1)
    root = project(folder / "project", media, [case.moment], case.said, case.timed,
                   **({"shapes": ["9x16"], "pack": case.pack} if case.pack else {}))
    if broken:
        BROKEN[_key(root)] = broken
    run(root)
    why = stopped(root)
    if why:
        return ("refused" if case.refusal and why.startswith("refused") else "wrong"), [("no clip", why)]
    d = root / "clip01"
    captions = pipeline._read(d / "words.json")["words"]
    if not case.pack:
        bad = judge_clip(case, d / "cut.mp4", captions)
    else:
        answer(root, "clip01")
        run(root)
        if why := stopped(root):
            return "wrong", [("no clip", why)]
        file = d / f"clip{render.suffix('9x16', case.pack)}.mp4"
        if page and file.is_file():
            return ("wrong" if (bad := judge_page(case, d, file)) else "right"), bad
        if not file.is_file():
            return "wrong", [("no clip", repr(CRASHES.get(f"{_key(root)}1")))]
        bad = judge_clip(case, file, pipeline._read(d / f"data{render.suffix('9x16', case.pack)}.json")["words"], picture=False)
    return ("wrong" if bad else "right"), bad


def judge_page(case: Case, d: Path, file: Path) -> list[tuple[str, str]]:
    """Is each word on the screen while it is heard? Only for one-word sentences: a changed word moves the others in its line. A word is on the screen where changing its text changes the picture."""
    import numpy as np
    heard = [h for h in sound.listen(sound.decode(file)[0], case.truth)[0] if h.word in case.want]
    if [h.word for h in heard] != case.want:
        return [("order", str([h.word for h in heard]))]
    bad, shown, real = [], [], render.capture
    before = sound.pictures(file)
    for n in range(len(case.want)):
        def other(data, *args, **kwargs):
            told = json.loads(json.dumps(data))
            told["words"][n]["w"] = "MMMMMM."
            return real(told, *args, **kwargs)
        with patch.object(render, "capture", other):
            after = sound.pictures(render.render(d, "9x16", case.pack, out=d / f"other{n}.mp4"))
        size = min(len(before), len(after))
        shown.append(np.abs(before[:size].astype(int) - after[:size]).reshape(size, -1).max(axis=1) > 60)
    for n, h in enumerate(heard):
        a, b = round((h.s + 2 * FRAME_S) * 30), round((h.e - FRAME_S) * 30)
        if not shown[n][a:b].all():
            bad.append(("caption time", f'"{case.truth[h.word].text}" is on screen for {shown[n][a:b].mean():.0%} of the time it is heard'))
        for m, x in enumerate(heard):
            a, b = round((x.s + 2 * FRAME_S) * 30), round((x.e - 2 * FRAME_S) * 30)
            if m != n and shown[n][a:b].any():
                bad.append(("caption time", f'"{case.truth[h.word].text}" is on screen while "{case.truth[x.word].text}" is heard'))
    return bad


BREAKS = {                              # a way to break Zing -> the case that shows it, and what the yardstick must say
    "shift": ("close", "stray", "every cut's sound taken 250 ms late"),
    "stray": ("close", "stray", "50 ms of the word before"),
    "drop": ("plain", "missing", "the two opening words lost"),
    "drift": ("one-pause", "caption time", "captions 87 ms early by the end"),
    "frames": ("3-pauses", "caption time", "a frame of silence added at each join"),
    "fade": ("render-plain", "faded", "the end fade starts inside the last word"),
    "tail": ("render-plain", "late end", "the finished file goes on for four silent seconds"),
    "length": ("render-plain", "cut short", "the finished file ends early"),
}


def try_all(cases: list[tuple[str, Case, str | None]], folder: Path, workers: int = 4) -> dict:
    def one(key, case, broken):
        try:
            return try_case(case, folder / key, broken=broken)
        finally:
            shutil.rmtree(folder / key, ignore_errors=True)
    with zing(folder / "home"), ThreadPoolExecutor(workers) as pool:
        jobs = {key: pool.submit(one, key, case, broken) for key, case, broken in cases}
        return {key: job.result() for key, job in jobs.items()}


# ------------------------------------------------------------------------------------------ when the two passes disagree
HOLD = [                                # (what the transcript has, what the careful pass heard): one of them is wrong, and it matters
    ("We paid fifteen.", "We paid fifty."), ("We paid 15 today.", "We paid 50 today."), ("We paid 15,000.", "We paid 50,000."),
    ("We lost -5 points.", "We lost 5 points."), ("We can go.", "We cant go."), ("We should go.", "We should not go."),
]
PLAY = [                                # the same words, written another way
    ("We saw colour today.", "We saw color today."), ("We met Kayla.", "We met Kaila."), ("We said okay then.", "We said ok then."),
    ("We can't go.", "We cant go."), ("We paid fifteen today.", "We paid 15 today."), ("We won today.", "we won today."),
]


def disagreements(folder: Path) -> dict[str, tuple[bool, str]]:
    """{name: (is it right, what happened)}"""
    out = {}

    def settle(name, said, timed, moment, good):
        root = project(folder / f"case{len(out)}", _media(folder), [{"hook": "Hook", "start": moment[0], "end": moment[1]}], said, timed)
        run(root)
        why = stopped(root)
        text = "" if why else " ".join(w["w"] for w in pipeline._read(root / "clip01" / "words.json")["words"])
        out[name] = (good(why, text), why or f"plays {text!r}")
    for kind, pairs in (("hold", [p for a, b in HOLD for p in ((a, b), (b, a))]), ("play", [p for a, b in PLAY for p in ((a, b), (b, a))])):
        for a, b in pairs:
            n = len(b.split())
            timed = [{"w": w, "s": 2 + 4 * i / n, "e": 2 + 4 * (i + 1) / n} for i, w in enumerate(b.split())]
            settle(f"{kind} {a} {b}", lines(("Past.", 0, 1), (a, 2, 6), ("Next.", 8, 9)), rows("Past.|0|1") + timed + rows("Next.|8|9"), (2, 6),
                   (lambda why, text: str(why).startswith("refused")) if kind == "hold" else
                   (lambda why, text, a=a, b=b: all(plainly(x) in map(plainly, y) for x, y in
                                                    itertools.zip_longest(text.split(), zip(a.split(), b.split()), fillvalue=""))))
    settle("hold No. only in the transcript", lines(("We won.", 1, 4), ("No.", 4.1, 4.6), ("Thanks.", 6, 7)),
           rows("We|1|2 won.|3|4 Thanks.|6|7"), (1, 5), lambda why, text: str(why).startswith("refused"))
    settle("hold No. only in the careful pass", lines(("We won.", 1, 4), ("Thanks.", 6, 7)),
           rows("We|1|2 won.|3|4 No.|4.1|4.6 Thanks.|6|7"), (1, 5),
           lambda why, text: str(why).startswith("refused") or plainly(text).endswith("no"))
    return out


# ------------------------------------------------------------------------------------------------------- a project's life
SAID = lines(("We win.", 0, 4), ("They cheer.", 5, 9), ("You lose again.", 10, 14), ("Bye.", 15, 16))
TIMED = rows("We|0|1 win.|3|4 They|5|6 cheer.|8|9 You|10|11 lose|11|12.5 again.|13|14 Bye.|15|16")
COPY = "It was a big win."
MINE = ("caption", "copy", "rating", "plan answer", "copy answer")            # what a person made of clip 1


def _media(folder: Path) -> Path:
    media = folder / "talk.mp4"
    if not media.is_file():
        media.write_bytes(b"talk")
    return media


def mine(d: Path, answers: Path, ratings: dict) -> dict[str, bool]:
    """Which of a person's own things are in this version of clip 1."""
    def read(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {"caption": "Wynn." in [w["w"] for w in read(d / "words.json").get("words", [])], "copy": read(d / "post.json").get("x") == COPY,
            "rating": (ratings.get("v"), ratings.get("why")) == ("post", "my favorite"), "plan answer": read(answers / "clip01-plan.json").get("hook") == "Hook",
            "copy answer": read(answers / "clip01-copy.json").get("instagram") == "My answer"}


def rating(root: Path) -> dict:
    return (pipeline._read(root / "ratings.json") or {}).get("clip01") or {}


def live(root: Path) -> dict[str, bool]:
    return mine(root / "clip01", root / "answers", rating(root))


def shown(root: Path, key: str) -> str:
    """What is there now for one of a person's own things, so a known failure is known by what it does."""
    return {"caption": lambda: played(root), "copy": lambda: "post: " + str(pipeline._read(root / "clip01" / "post.json", {}).get("x")),
            "rating": lambda: "rating: {v} {why}".format(**{"v": None, "why": None, **rating(root)})}.get(key, lambda: "")()


def other_clip(root: Path) -> dict[str, bytes]:
    files = [p for p in (root / "clip02").rglob("*") if p.is_file()] + sorted((root / "answers").glob("clip02-*"))
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in files}


def two_clips(folder: Path) -> tuple[Path, dict]:
    """Two finished clips. Clip 1: a caption fixed, then the post copy edited, then a rating."""
    folder.mkdir(parents=True, exist_ok=True)
    root = project(folder / "project", _media(folder), [{"hook": "Hook", "start": 0, "end": 4}, {"hook": "Other", "start": 10, "end": 14}], SAID, TIMED)
    run(root)
    for clip in ("clip01", "clip02"):
        answer(root, clip, instagram="My answer")
    run(root)
    checks = {}
    edit.word(root, "clip01", 1, "Wynn.")
    checks["a caption fix is saved"] = live(root)["caption"], shown(root, "caption")
    edit.text(root, "clip01", "x", COPY)
    pipeline.rate(root, "clip01", "post", "my favorite")
    edit.text(root, "clip02", "x", "Leave this alone.")
    for task in [p.stem for p in (root / "pending").glob("*-context.md")]:
        pipeline.answer(root, task, {"flags": []})
    run(root)
    now = live(root)
    checks["a second run changes nothing"] = all(now.values()), _lost(now)
    return root, checks


def retitled(folder: Path) -> dict:
    """The hook is edited after a caption was fixed: the captions are built again from what was heard."""
    root, _ = two_clips(folder)
    edit.text(root, "clip01", "hook", "New hook")
    now = live(root)
    return {f"a new hook keeps the {k}": (now[k], shown(root, k)) for k in ("caption", "copy", "rating")}


def trimmed_roughly(folder: Path) -> dict:
    """Trim to times that are not word times, on a stretch the careful pass has not heard yet, as a person does by eye."""
    folder.mkdir(parents=True, exist_ok=True)
    root = project(folder / "project", _media(folder), [{"hook": "Hook", "start": 0, "end": 4}], SAID, TIMED)
    run(root)
    pipeline._write(root / "words.json", [w for w in TIMED if w["e"] <= 4])
    pipeline.trim(root, "clip01", 5.03, 8.7)
    run(root)
    return {"a trim by eye plays the whole words": (played(root) == "plays They cheer.", played(root))}


def _lost(have: dict[str, bool]) -> str:
    return "lost: " + ", ".join(k for k, ok in have.items() if not ok) if not all(have.values()) else ""


def recut(folder: Path) -> dict:
    root, checks = two_clips(folder)
    before, cuts = other_clip(root), CUTS[_key(root / "clip01")]
    (root / "clip01" / "cams.json").write_text("{", encoding="utf-8")                # a crash tore one file and lost the cut
    (root / "clip01" / "cut.mp4").unlink()
    run(root)
    now = live(root)
    again = CUTS[_key(root / "clip01")] - cuts
    checks["the torn clip is cut again"] = again > 0 and not stopped(root), stopped(root) or f"{again} new cuts"
    for key in MINE:
        checks[f"a re-cut keeps the {key}"] = now[key], shown(root, key)
    checks["a re-cut leaves the other clip alone"] = other_clip(root) == before, ""
    return checks


def only_the_other(folder: Path) -> dict:
    """Clip 1 has no finished cut and its word times changed, as when another clip is transcribed. Only clip 2 is run."""
    root, _ = two_clips(folder)
    (root / "clip01" / "cams.json").unlink()
    timed = pipeline._read(root / "words.json")
    timed[1]["e"] = 3.9
    pipeline._write(root / "words.json", timed)
    TALKS[_key(folder / "talk.mp4")] = timed
    run(root, only={2})
    now = live(root)
    return {"running clip 2 leaves clip 1's work alone": (all(now.values()), _lost(now))}


class Killed(BaseException):
    pass


@contextmanager
def killed_at(step: int, backwards=False):
    """The power goes at the ``step``th rename, delete or new folder: that one and every later one never happens.

    A folder is read by name, or ``backwards``. Each system has its own order, and it decides which files are left."""
    seen, scan = [0], os.scandir

    @contextmanager
    def ordered(*args):
        with scan(*args) as found:
            yield iter(sorted(found, key=lambda x: x.name, reverse=backwards))

    def dying(real):
        def call(*args, **kwargs):
            seen[0] += 1
            if seen[0] >= step:
                raise Killed
            return real(*args, **kwargs)
        return call
    with patch.object(os, "scandir", ordered), patch.multiple(os, **{name: dying(getattr(os, name)) for name in ("replace", "rename", "unlink", "remove", "rmdir", "mkdir")}):
        yield seen


def trimmed(folder: Path) -> dict:
    """Trim clip 1, then do it again with the power cut at each rename, delete and new folder in turn."""
    root, checks = two_clips(folder / "made")
    before = other_clip(root)

    def copy(name):
        there = folder / name
        shutil.copytree(root, there)
        return there

    def look(there, runs=1):
        """After a trim and ``runs`` more runs: what is wrong with the new clip, and with the old version of it."""
        saved = {p.relative_to(there).as_posix(): p.read_bytes() for p in there.rglob("*") if p.is_file() and "versions" in p.parts}
        for _ in range(runs):
            run(there)
        m, now = pipeline.load_moments(there)["moments"][0], live(there)
        new = [f"wrong bounds {m['start']}-{m['end']}"] if not (4.5 < m["start"] <= 5 and 9 <= m["end"] < 9.5) else []
        if stopped(there) or [w["w"] for w in pipeline._read(there / "clip01" / "words.json")["words"]] != ["They", "cheer."]:
            new.append(stopped(there) or "wrong words")
        new += [f"the old {k} is on the new clip" for k, there_too in {**now, "rating": rating(there)}.items() if there_too]
        new += ["the other clip changed"] if other_clip(there) != before else []
        # An old version is whichever folder has the edited copy. Everything else must be in that same folder.
        olds = []
        for post in there.rglob("post.json"):
            if post.parent != there / "clip01" and "clip02" not in post.parts:
                d = post.parent
                kept_rating = next((json.loads(p.read_text(encoding="utf-8")) for p in d.rglob("rating*.json")), {})
                olds.append(mine(d, next((p.parent for p in d.rglob("clip01-*.json")), d), kept_rating.get("clip01") or kept_rating))
        best = max(olds, key=lambda x: sum(x.values()), default=dict.fromkeys(MINE, False))
        kept = {p.relative_to(there).as_posix(): p.read_bytes() for p in there.rglob("*") if p.is_file() and "versions" in p.parts}
        return new, _lost(best) or ("the old version changed" if kept != saved else "")
    plain = copy("plain")
    pipeline.trim(plain, "clip01", 5, 9)
    new, old = look(plain, runs=2)
    checks["a trim makes the new clip"] = not new, "; ".join(new)
    checks["a trim keeps the old version whole"] = not old, old
    news, olds, count = Counter(), Counter(), 0
    for backwards in (False, True):
        counted = copy(f"count{backwards}")
        with killed_at(10 ** 9, backwards) as seen:
            pipeline.trim(counted, "clip01", 5, 9)
        count += seen[0]
        for step in range(1, seen[0] + 1):
            there = copy(f"step{step}{backwards}")
            try:
                with killed_at(step, backwards):
                    pipeline.trim(there, "clip01", 5, 9)
                news["the trim was not interrupted"] += 1
            except Killed:
                pass
            run(there)
            pipeline.trim(there, "clip01", 5, 9)
            new, old = look(there)
            news.update(new)
            olds.update([old] if old else [])
    checks["an interrupted trim still ends in the new clip"] = not news, f"{sum(news.values())} of {count} steps: {dict(news)}" if news else ""
    checks["an interrupted trim keeps the old version whole"] = not olds, f"{sum(olds.values())} of {count} steps: {dict(olds)}" if olds else ""
    return checks


def open_old(folder: Path, name: str, **answers) -> Path:
    """A project exactly as an older Zing saved it (see tests/fixtures/clip-history/README.md)."""
    root = folder / name
    shutil.copytree(HISTORY / name, root)
    media = _media(folder)
    TALKS[_key(media)] = pipeline._read(root / "words.json")
    pipeline._write(root / "source.json", {"media": str(media), "name": "Talk", "url": "", "date": "", "tag": ""})
    for task, value in answers.items():
        pipeline._write(root / "answers" / f"{task}.json", value)
    return root


def played(root: Path) -> str:
    return stopped(root) or "plays " + " ".join(w["w"] for w in pipeline._read(root / "clip01" / "words.json")["words"])


PICKS = re.compile("plays i really love the spacewalk training we do and i've been helping out a little bit with the next generation space "
                   "suit that we'll wear on the next moonwalk the exploration emu or xemu( anne| and)?( and)? kayla this has been so fun")


def older(folder: Path) -> dict:
    checks = {}
    for turn in ("first", "second"):
        if turn == "first":
            root = open_old(folder, "whole-take-trimmed")
        shutil.rmtree(root / "clip01", ignore_errors=True)
        run(root)
        checks[f"an older trim of a whole take still plays the trim, {turn} run"] = played(root) == "plays We won.", played(root)
    root = open_old(folder, "film")
    for turn in ("first", "second"):
        run(root)
        got = played(root)
        checks[f"an older film whose picks are gone stops, {turn} run"] = got.startswith("refused"), got
    shutil.rmtree(root)
    root = open_old(folder, "film", scout=json.loads((HISTORY / "film-answer.json").read_text(encoding="utf-8")))
    run(root)
    got = played(root)                                           # the name both passes misheard is real-opening's to judge
    checks["an older film with its saved answer plays the picks"] = bool(PICKS.fullmatch(" ".join(map(plainly, got.split())))), got
    return checks


def rated_early(folder: Path) -> dict:
    root = project(folder / "early", _media(folder), [{"hook": "Hook", "start": 0, "end": 4}], SAID, TIMED)
    pipeline.rate(root, "clip01", "post", "my favorite")
    pipeline.redo(root, "scout")
    return {"a new scout does not inherit an old rating": (not rating(root), shown(root, "rating"))}


STORIES = (recut, retitled, only_the_other, trimmed, trimmed_roughly, older, rated_early)


def histories(folder: Path) -> dict[str, tuple[bool, str]]:
    out = {}
    for story in STORIES:
        (folder / story.__name__).mkdir(parents=True)
        FAILED.clear()
        try:
            out |= story(folder / story.__name__)
        except Exception as exc:                                                  # one broken story does not hide the others
            FAILED.append(exc)
        bad = [x for x in FAILED if not (story is older and isinstance(x, FactoryError))]          # an older film may refuse
        out[f"nothing fails on the way: {story.__name__}"] = not bad, "; ".join(dict.fromkeys(map(repr, bad)))[:200]
    return out


def write_old(folder: Path) -> None:
    """Make the older projects in tests/fixtures/clip-history with the checkout this runs on."""
    nasa = json.loads((HISTORY / "nasa.json").read_text(encoding="utf-8"))
    film = {"hook": "Hook", "start": 3656.24, "end": 3714.0, "spans": [{"start": 3656.24, "end": 3666.58}, {"start": 3712.016, "end": 3714.0}]}
    whole = {"hook": "Hook", "start": 0, "end": 7, "whole": True, "by": "hand"}
    for name, moment, said, timed in (("whole-take-trimmed", whole, lines(("We won.", 1, 5)), rows("Hey.|0|.7 We|1|2 won.|4|5 Next.|6|7")),
                                      ("film", film, nasa["lines"], nasa["words"])):
        root = project(folder / name, _media(folder), [moment], said, timed)
        run(root)
        if name != "film":
            pipeline.trim(root, "clip01", 1, 5)
        for path in list(root.iterdir()):
            if path.name not in ("moments.json", "transcript.json", "words.json", "factory.json"):
                shutil.rmtree(path) if path.is_dir() else path.unlink()
    pipeline._write(folder / "film-answer.json", {"moments": [film]})
    (folder / "talk.mp4").unlink()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkout")
    ap.add_argument("--only", help="fixed cases to run, by name, with commas")
    ap.add_argument("--random", type=int, default=0, metavar="N")
    ap.add_argument("--first", type=int, default=0, metavar="SEED")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--page", action="store_true")
    ap.add_argument("--write-old", type=Path, metavar="FOLDER", help="write the older projects of tests/fixtures/clip-history")
    args = ap.parse_args()

    def show(verdict, name, why):
        print(f"{verdict:8} {name:66} {why[:600]}")

    def told(why):
        return "; ".join(f"{a}: {b}" for a, b in why)
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        if args.write_old:
            with zing(temp / "home", ffmpeg=False):
                write_old(args.write_old)
        elif args.random:
            cases = [random_case(s) for s in range(args.first, args.first + args.random)]
            table = Counter()
            for key, (verdict, why) in try_all([(c.name, c, None) for c in cases], temp, args.jobs).items():
                table[key.split("-", 1)[1], verdict] += 1
                if verdict == "wrong":
                    show(verdict, key, told(why))
            for error in dict.fromkeys(e.replace(" ", "-") for e in ERRORS):
                print(f"{error:14}", ", ".join(f"{v} {table[error, v]}" for v in ("right", "refused", "wrong")))
        elif args.page:
            case = pauses("page", "", 2, word=.5, gap=.9, pack="desk")
            with zing(Path(os.environ.get("ZING_HOME", temp / "home")), page=True):
                for name, broken in (("page: every word is on screen while it is heard", None), ("broken: page captions 0.3 s late", "late")):
                    verdict, why = try_case(case, temp / str(broken), page=True, broken=broken)
                    show(verdict, name, told(why))
        else:
            named = {c.name: c for c in sound_cases()}
            only = args.only.split(",") if args.only else None
            jobs = [(n, c, None) for n, c in named.items() if not only or n in only]
            jobs += [] if only else [(f"broken: {k}", named[v[0]], k) for k, v in BREAKS.items()]
            for key, (verdict, why) in try_all([(k.replace(": ", "-"), c, b) for k, c, b in jobs], temp, args.jobs).items():
                show(verdict, key, told(why))
            if not only:
                with zing(temp / "home", ffmpeg=False):
                    (temp / "talks").mkdir()
                    for name, (ok, why) in {**disagreements(temp / "talks"), **histories(temp / "lives")}.items():
                        show("right" if ok else "wrong", name, why)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
