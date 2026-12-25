"""The property clip edges must have: the words you hear in the finished cut are the picked words, or the clip is refused.

Made-up talks, where the truth is known word by word, go through the real run: the pick is settled, cut, stripped of pauses
and given its last fade. Only FFmpeg is faked, so no sound is made. What is audible is worked out from the ranges the cut
kept and the render's own audio filter, after the last thing that can move an edge.

Run this file with a checkout's path to score that version, from any first talk:
python tests/test_factory_clip_property.py CHECKOUT [TALKS] [FIRST] [hard] [loud]

``hard`` adds the two things neither pass can show, so nothing can catch them every time: a word the timing missed whose sound
is inside the time of the word before it, and a word said twice of which each pass lost another copy. ``loud`` has no words
too quiet to count as sound and leaves out the look's own fade, so only the choice of the first and last word is scored.
"""
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

if __name__ == "__main__":                          # before Zing is imported
    sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "src"))

from myzing.factory import cut, judge, pipeline, render, scout

COMMON = """the a we i you they it is was that this there here moon training suit launch crew engine water station flight pilot
tools rocks gravity orbit lander team year school ocean desert first second people question answer mission control panel light
dark window door hatch glove boot helmet camera radio signal earth mars sun star night day work play food sleep run walk jump
float spin turn push pull house river paper music story picture number little great about before after under between""".split()
FILLERS = ["and", "so", "yeah", "well", "um"]
NOTS = ["not", "never", "don't"]
MISHEARD = """quince vexed thrum yonder gizmo plaid zephyr waltz kiosk fjord nymph turnip walrus pickle cactus bishop oxide jumble
velvet hammock tuba sphinx nugget llama yacht igloo dwarf mosaic ribbon ferry""".split()         # never said, so never right by chance
NEAR = .003


def talk(r, *, errors=True, hard=False, loud=False):
    """(what was said, transcript lines, timed words). Each word can go wrong in one of the two passes, never in both."""
    t, true, lines, sentence = r.uniform(5, 20), [], [], 0
    for n in range(r.randint(8, 16)):
        size, ends = r.choice((1, 2, 3, 5, 7, 9, 11)), r.random() < .75
        for k in range(size):
            roll = r.random()
            if true and roll < .05:
                w = true[-1]["w"]                                                       # said twice
            else:
                w = r.choice(FILLERS if (k == 0 and roll < .35) or roll < .08 else NOTS if roll < .13 else COMMON)
            long = r.uniform(.08, .6) if r.random() < .95 else r.uniform(.6, 1.6)
            true.append({"id": len(true), "w": w, "s": round(t, 3), "e": round(t + long, 3), "line": n, "quiet": r.random() < .04 and not loud,
                         "stop": ends and k == size - 1, "sentence": sentence})
            t += long + (r.uniform(0, .25) if r.random() < .5 else r.uniform(.3, 3) if r.random() < .15 else 0)
        sentence += ends
        t += r.uniform(0, 1.2) if r.random() < .8 else r.uniform(2, 9)
    odd = r.sample(MISHEARD, len(MISHEARD))
    before = {"w": None}
    for x in true:                                  # which pass gets it wrong, and how: lost, spelled differently or another word
        x["said"] = x["heard"] = x["w"]
        roll = r.random() if errors else 1
        twice = x["w"] == before["w"] and before["said"] != before["heard"]
        before = x
        if roll < .10 and (hard or not twice):
            key = "said" if roll < .05 else "heard"
            x[key] = None if roll % .05 < .025 else x["w"] + "y" if roll % .05 < .035 else odd.pop()
    floor = 0
    for n in range(true[-1]["line"] + 1):
        row = [x for x in true if x["line"] == n]
        text = " ".join(x["said"] for x in row if x["said"])
        if not text:
            continue
        s = max(floor, round(row[0]["s"] + r.uniform(-.9, .9), 2))                      # caption times are rough
        floor = e = max(s + .1, round(row[-1]["e"] + r.uniform(-.7, .7), 2))
        lines.append({"s": s, "e": e, "text": text + ("." if row[-1]["stop"] else ""), "n": n})
    words, known = [], [x for x in true if x["heard"]]
    for x, after in zip(known, known[1:] + [{"s": known[-1]["e"] + 1}]):
        tail = r.choice((0, 0, .1, .4, 2.0))                                            # a word's end runs into the quiet
        e = min(after["s"] if hard or x["id"] + 1 == len(true) else true[x["id"] + 1]["s"], x["e"] + tail)
        words.append({"w": x["heard"] + ("." if x["stop"] else ""), "s": x["s"], "e": round(max(e, x["s"] + .02), 3), "id": x["id"]})
    return true, lines, words


def picks(r, true, lines, words):
    """Moments of every kind, each with the runs of words it means."""
    def row(a, b):
        return {"start": lines[a]["s"], "end": lines[b]["e"]}, [x for x in true if lines[a]["n"] <= x["line"] <= lines[b]["n"]]

    out = []
    for _ in range(4):                              # lines, as the scout picks them
        a = r.randrange(len(lines))
        at, want = row(a, min(len(lines) - 1, a + r.randrange(4)))
        out.append(({**at, "hook": "lines"}, [want]))
    for _ in range(2):                              # between lines, as a hand on the timeline does
        a, b = sorted(r.sample(range(len(words)), 2))
        at = {"start": round(words[a]["s"] + .01, 3), "end": round(words[b]["e"] - .01, 3)}
        inside = [w["id"] for w in words if at["start"] <= (w["s"] + w["e"]) / 2 <= at["end"]]
        on_line = any(abs(x["s"] - at["start"]) <= .15 or abs(x["e"] - at["end"]) <= .15 for x in lines)      # means the line
        if at["end"] - at["start"] >= 3 and inside and not on_line:
            out.append(({**at, "hook": "time", "by": "hand"}, [true[inside[0]:inside[-1] + 1]]))
    parts = [row(a, a) for a in r.sample(range(len(lines)), min(len(lines), r.choice((2, 3))))]
    if all(a[0]["end"] <= b[0]["start"] or b[0]["end"] <= a[0]["start"] for i, a in enumerate(parts) for b in parts[i + 1:]):
        out.append(({"start": parts[0][0]["start"], "end": parts[-1][0]["end"], "hook": "film", "spans": [p[0] for p in parts]},
                    [p[1] for p in parts]))
    at, want = row(0, len(lines) - 1)
    out.append(({**at, "start": 0, "end": max(at["end"], true[-1]["e"] + 1), "hook": "whole", "whole": True}, [true]))
    return out


def run_talk(folder, seed, monkeypatch, **kinds):
    """Every pick of one talk through a real run. Yields (kind, verdict, detail)."""
    r = random.Random(seed)
    true, lines, words = talk(r, **kinds)
    moments = picks(r, true, lines, words)
    media = folder / "talk.mp4"
    media.write_bytes(b"\0")
    root = Path(pipeline.init(folder / "project", media, moments=1, shapes=[], pack=r.choice(("desk", "editorial")))["project"])
    rows = [{k: w[k] for k in ("w", "s", "e")} for w in words]
    pipeline._write(root / "transcript.json", [{k: x[k] for k in ("s", "e", "text")} for x in lines])
    pipeline._write(root / "moments.json", {"scouted": True, "moments": [m for m, _ in moments]})
    pipeline._write(root / "words.json", rows)
    loud = [x for x in true if not x["quiet"]]

    def silences(wav, a, b):                        # in the cut's own time, which starts at the piece it cut last
        shift = next(base - off for base, off, long in pieces if base - .01 <= a and b <= base + long + .01)
        marks, at = [], a
        for x in loud:
            s, e = x["s"] + shift, x["e"] + shift
            if e > a and s < b:
                marks.append((at, s))
                at = max(at, e)
        return [(s, e) for s, e in marks + [(at, b)] if e - s > cut.SILENCE_S]

    said = []
    pieces = []                                     # where each starts in the cut, where in the talk, and how long it is

    def run(*args, **kwargs):                       # FFmpeg: remember which stretch of the talk each piece came from
        args = list(map(str, args))
        if "-ss" in args and "-t" in args and str(media) in args:
            off, long = float(args[args.index("-ss") + 1]), float(args[args.index("-t") + 1])
            pieces.append((sum(p[2] for p in pieces), off, long))

    def cut_one(d, *args, **kwargs):
        pieces.clear()
        return real(d, *args, **kwargs)

    real = cut.cut
    with monkeypatch.context() as patch:
        patch.setattr("myzing.layout.detector.require_model", lambda: None)
        patch.setattr(cut, "run", run)
        patch.setattr(cut, "ffmpeg", lambda: "ffmpeg")
        patch.setattr(cut, "silences", silences)
        patch.setattr(cut, "_duration", lambda path: pieces[-1][2])
        patch.setattr(cut, "cams", lambda d: pipeline._write(d / "cams.json", {}))
        patch.setattr(cut, "cut", cut_one)
        patch.setattr(pipeline.source, "transcribe_moments", lambda *a, **k: rows)
        pipeline.run(root, judge.Judge(root), only={1}, say=lambda m: None)
        first = {p: p.read_bytes() for p in (root / "clip01").glob("*.json")}
        settled = pipeline.load_moments(root)["moments"][0]
        pipeline.run(root, judge.Judge(root), say=said.append)
    saved = pipeline.load_moments(root)["moments"]
    yield "other clips", "right" if saved[0] == settled and first == {p: p.read_bytes() for p in first} else "wrong", seed
    pack = json.loads((root / "factory.json").read_text(encoding="utf-8"))["pack"]
    look = None if kinds.get("loud") else render.theme(pack).get("look")
    for i, ((moment, want), got) in enumerate(zip(moments, saved), 1):
        d = root / f"clip{i:02d}"
        if not (d / "words.json").is_file():
            yield moment["hook"], "refused" if got.get("timing_error") else "failed", (seed, i, got.get("timing_error"), said[-1:])
            continue
        info = json.loads((d / "words.json").read_text(encoding="utf-8"))
        verdict = judged(true, want, moment, info, look, {w["id"]: w["w"] for w in words})
        yield moment["hook"], verdict or "right", (seed, i, verdict)


def audible(info, look):
    """The stretches of the talk that are heard at full level, once the render has cut and faded the end."""
    duration, shots, _ = render.timeline({"shots": [{"from": 0, "layout": "solo"}], "hook": "h"}, info, look)
    data = {"duration": duration, "words": info["words"], **({"audioUntil": shots[-1]["from"]} if look else {})}
    left = min(duration, float(re.search(r"afade=t=out:st=([\d.]+)", render.audio_filter(data))[1]))
    out = []
    for a, b in info["ranges"]:
        out.append((a, min(b, a + left)))
        left = max(0, left - (b - a))
    return [(a, b) for a, b in out if b > a]


def judged(true, wants, moment, info, look, heard):
    """What is wrong with a cut, or None."""
    kept, played, spans = audible(info, look), [], info.get("spans") or [[info["start"], info["end"]]]
    for (a, b), want in zip(spans, wants):
        whole, part = set(), set()
        for x in true:
            on = sum(max(0, min(b, x["e"], hi) - max(a, x["s"], lo)) for lo, hi in dict.fromkeys(kept))
            if on >= x["e"] - x["s"] - NEAR:
                whole.add(x["id"])
            elif on > NEAR:
                part.add(x["id"])
        # The first word is the first the transcript has that is not a filler. A word of the same sentence that only the
        # word timing has may play beside the picked ones or not: nobody was asked about it.
        inside = [x["id"] for x in want]
        while inside[0] and not true[inside[0] - 1]["said"] and not true[inside[0] - 1]["stop"]:
            inside.insert(0, inside[0] - 1)
        while inside[-1] + 1 < len(true) and not true[inside[-1] + 1]["said"] and not true[inside[-1]]["stop"]:
            inside.append(inside[-1] + 1)
        first = next((x["id"] for x in want if x["said"] and not {x["said"], x["heard"]} & scout.FILLER), None)
        solid = [x["id"] for x in want if x["said"]]
        last = solid[-1] if solid else inside[-1]

        def twice(a, b):                            # said twice, and the transcript has it once: either one is the word
            return 0 <= b < len(true) and true[a]["w"] == true[b]["w"] and not (true[a]["said"] and true[b]["said"])
        last -= twice(last, last - 1)
        first = last if first is None else first + twice(first, first + 1)
        ends = {last, *range(last, inside[-1] + 1),                          # or on to the end of the sentence
                *(x["id"] for x in true if x["id"] > last and x["sentence"] == true[inside[-1]]["sentence"]
                  and (x["stop"] or x["id"] == max((y["id"] for y in true if y["said"] and y["sentence"] == x["sentence"]), default=-1)))}
        ids = sorted(whole)
        if part:
            return "sliced " + " ".join(true[i]["w"] for i in sorted(part))
        if not ids or ids != list(range(ids[0], ids[-1] + 1)):
            return "a word inside is gone"
        if not inside[0] <= ids[0] <= first or ids[-1] not in ends:
            return f"plays {ids[0]}-{ids[-1]}, picked {first}-{last}"
        played += [heard[i] for i in ids if i in heard]
    if [w["w"] for w in info["words"]] != played:
        return "captions differ from the words that play"
    length = sum(b - a for a, b in spans)
    if moment.get("by") == "hand" and not 3 - NEAR <= length <= 180 + NEAR:
        return f"runs {length} s"
    return None


def score(folder, talks, monkeypatch, *, start=0, **kinds):
    tally, wrong = Counter(), []
    for seed in range(start, start + talks):
        here = folder / str(seed)
        here.mkdir(parents=True)
        for kind, verdict, detail in run_talk(here, seed, monkeypatch, **kinds):
            verdict = verdict if verdict in ("right", "refused") else "wrong"
            tally[kind, verdict] += 1
            if verdict == "wrong":
                wrong.append((kind, detail))
    return tally, wrong


def test_the_words_you_hear_are_the_picked_words(tmp_path, monkeypatch):
    tally, wrong = score(tmp_path, 40, monkeypatch)
    assert wrong == []
    right, refused = (sum(n for (kind, v), n in tally.items() if v == verdict and kind != "other clips") for verdict in ("right", "refused"))
    assert right > refused > 0


def test_nothing_is_refused_when_both_passes_heard_the_same(tmp_path, monkeypatch):
    tally, wrong = score(tmp_path, 12, monkeypatch, errors=False)
    assert wrong == [] and not any(verdict == "refused" for _, verdict in tally)


if __name__ == "__main__":
    import tempfile

    import pytest
    with tempfile.TemporaryDirectory() as temp, pytest.MonkeyPatch.context() as mp:
        got, bad = score(Path(temp), int(sys.argv[2]) if len(sys.argv) > 2 else 150, mp,
                         start=int(sys.argv[3]) if len(sys.argv) > 3 else 0, hard="hard" in sys.argv, loud="loud" in sys.argv)
    for kind in ("lines", "time", "film", "whole", "other clips"):
        print(f"{kind:12}", {v: got[kind, v] for v in ("right", "refused", "wrong")})
    print(len(bad), "wrong", dict(Counter(str(detail[-1]).split()[0] for _, detail in bad if isinstance(detail, tuple))))
    print(*bad[:8], sep="\n")
