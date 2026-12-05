"""Check a lesson plan, its spoken script, drawing cues and recorded pacing."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path

from myzing.story.contract import check_timings
from . import LessonError
from .drawing import Drawing, number, validate_op

MAX_GAP = 5  # seconds of silence after a line or a beat
MAX_OUTRO = 30
TERM_GAP = 0.9  # the term plate needs the screen to itself before the next line
HUMAN_MARKER = ".lesson-human-voice.json"


def read(directory, name):
    try:
        obj = json.loads((Path(directory) / (name + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LessonError(f"Cannot read {name}.json: {exc}") from exc
    if not isinstance(obj, dict):
        raise LessonError(f"{name}.json must be an object")
    return obj


def syllables(w):
    w = re.sub(r"[^a-z]", "", w.lower())
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:es|ed|e)$", "", w) if not w.endswith(("le", "ted", "ded")) else w
    return max(1, len(re.findall(r"[aeiouy]+", w)))


def plain(text):
    """Drop combining marks so an accented letter does not split a word."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def word_tokens(text):
    return re.findall(r"[A-Za-z][A-Za-z'-]*", plain(text))


def narration_digest(directory):
    digest = hashlib.sha256()
    with (Path(directory) / "narration.wav").open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def human_voice(directory, timings):
    """A recording counts as human only when `voice --human` marked this exact narration."""
    if timings.get("synthetic") is not False or timings.get("provider") not in ("lines", "take"):
        return False
    try:
        marker = json.loads((Path(directory) / HUMAN_MARKER).read_text(encoding="utf-8"))
        return isinstance(marker, dict) and marker.get("narration_sha256") == narration_digest(directory)
    except (OSError, ValueError):
        return False


def say_matches(text, say):
    """`say` keeps the caption's ordinary words in order.

    It may respell a token that holds a digit, a symbol or two capitals (2025, $8, OpenAI, BBC) in up to
    three spoken words each, and add up to two other words, such as "the word" before a quoted word.
    """

    def norm(w):
        return re.sub(r"[^a-z0-9']", "", plain(w).lower().replace("\u2019", "'"))

    spoken = [w for w in map(norm, say.split()) if w]
    ordinary, respelled = [], 0
    for token in text.split():
        if re.search(r"[0-9$%&@#+=/]", token) or sum(c.isupper() for c in token) >= 2:
            respelled += 1
        elif norm(token):
            ordinary.append(norm(token))
    i = 0
    for w in spoken:
        if i < len(ordinary) and w == ordinary[i]:
            i += 1
    return i == len(ordinary) and len(spoken) - len(ordinary) <= 3 * respelled + 2


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def plan_errors(plan):
    errors = []
    skit = plan.get("kind") == "skit"
    fields = (
        ("premise", "riding", "turn", "button")
        if skit
        else (
            "question",
            "viewer",
            "needs_first",
            "simplest_version",
            "wrong_fix",
            "payoff",
            "everyday",
            "why_care",
            "everyday_words",
        )
    )
    for key in fields:
        if not nonempty(plan.get(key)):
            errors.append(f"plan: '{key}' needs text")
    if type(plan.get("version", 1)) is not int or plan.get("version", 1) != 1:
        errors.append("plan.version must be 1")
    if plan.get("kind", "lesson") not in ("lesson", "skit"):
        errors.append("plan.kind must be lesson or skit")
    if skit and plan.get("real_people") != "none":
        errors.append("plan.real_people must be 'none' for a skit with fictional characters")
    if nonempty(plan.get("question")) and not plan["question"].strip().endswith("?"):
        errors.append("plan.question must end in '?'")
    sources = plan.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("plan.sources needs a fact and source for each claim")
    else:
        for source in sources:
            if not isinstance(source, dict) or not all(nonempty(source.get(k)) for k in ("fact", "source")):
                errors.append("plan: each source needs both fact and source")
    if not skit:
        ladder = plan.get("ladder")
        if not isinstance(ladder, list) or not 2 <= len(ladder) <= 6:
            errors.append("plan.ladder needs 2 to 6 rungs")
        if isinstance(ladder, list):
            for i, rung in enumerate(ladder, 1):
                for field in ("fails", "fix", "name"):
                    if not isinstance(rung, dict) or not nonempty(rung.get(field)):
                        errors.append(f"plan: rung {i} needs '{field}'")
            if isinstance(sources, list) and len(sources) < len(ladder):
                errors.append("plan: fewer sources than rungs")
        if len([w for w in re.findall("[a-zA-Z]+", str(plan.get("everyday_words", ""))) if len(w) >= 3]) < 2:
            errors.append(
                "plan.everyday_words needs two or three words of three or more letters from the comparison"
            )
    allowed = plan.get("plain_ok", [])
    if not isinstance(allowed, list) or not all(nonempty(w) for w in allowed):
        errors.append("plan.plain_ok must list words")
    return errors


def script_errors(plan, lesson, warnings, metrics):
    drawing = Drawing()
    drawing.feed(lesson.get("stage", ""))
    drawing.close()
    errors = drawing.errors
    if not drawing.ids:
        errors.append("lesson.stage needs named drawing elements")
    if type(lesson.get("version", 1)) is not int or lesson.get("version", 1) != 1:
        errors.append("lesson.version must be 1")
    if lesson.get("ratio", "9:16") != "9:16":
        errors.append("Only the 9:16 portrait stage is supported")
    ladder = plan.get("ladder", [])
    skit = plan.get("kind") == "skit"
    ids = drawing.ids
    names = [] if skit else [r.get("name") for r in ladder]
    if (lesson.get("terms") or []) != names:
        errors.append(f"lesson: terms {lesson.get('terms')} do not match the plan's ladder names {names}")
    beats = lesson["beats"]
    topic = lesson.get("topic", "").strip()
    if not topic or len(topic) > 40:
        errors.append("lesson: needs a 'topic' of 40 letters or fewer; it stays on screen in every scene")
    if not isinstance(beats, list) or not beats or not all(b.get("lines") for b in beats):
        return ["lesson: each beat needs spoken lines, starting with the hook"]
    beat_ids = [beat.get("id") for beat in beats]
    if any(not nonempty(i) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", i) for i in beat_ids):
        return [
            "lesson: beat ids must start with a letter and contain only letters, numbers, underscores or hyphens"
        ]
    if len(set(beat_ids)) != len(beat_ids):
        errors.append("lesson: each beat needs a unique id")
    if not number(lesson.get("outro", 5)) or not 0 < lesson.get("outro", 5) <= MAX_OUTRO:
        errors.append(f"lesson.outro needs more than 0 and at most {MAX_OUTRO} seconds for the credit")
    if beats[0].get("role") != "hook":
        errors.append("lesson: the first beat must be the hook (the question)")
    if beats[-1].get("role") != ("button" if skit else "payoff"):
        errors.append(
            "lesson: the last beat must be the button"
            if skit
            else "lesson: the last beat must be the payoff (the answer to the question)"
        )
    rungs = [b for b in beats if b.get("role") == "rung"]
    if len(rungs) != (0 if skit else len(ladder)):
        errors.append(f"lesson: {len(rungs)} rung beats for {len(ladder)} planned rungs")
    words = 0
    for b in beats:
        if not number(b.get("gap", 0.3)) or not 0 <= b.get("gap", 0.3) <= MAX_GAP:
            errors.append(f"{b['id']}: beat gap needs 0 to {MAX_GAP} seconds")
        ops = [(li, op) for li, line in enumerate(b["lines"]) for op in line.get("ops", [])]
        for li, line in enumerate(b["lines"]):
            if not isinstance(line.get("text"), str) or not line["text"].strip():
                return [f"{b['id']}: a spoken line needs text"]
            if not number(line.get("gap", 0.16)) or not 0 <= line.get("gap", 0.16) <= MAX_GAP:
                errors.append(f"{b['id']}: line gap needs 0 to {MAX_GAP} seconds")
            if "say" in line and not nonempty(line["say"]):
                return [f"{b['id']} line {li + 1}: pronunciation override 'say' needs text"]
            if "say" in line and not say_matches(line["text"], line["say"]):
                errors.append(
                    f"{b['id']} line {li + 1}: 'say' must keep the caption's words in order. It may spell out "
                    "numbers, symbols and names in capitals and add up to two other words"
                )
            words += len(line["text"].split())
            if not line.get("ops"):
                warnings.append(f"{b['id']} line {li + 1}: nothing changes on screen while this is said")
            for op in line.get("ops", []):
                errors.extend(validate_op(op, ids))
                at = op.get("at", 0)
                if (
                    isinstance(at, str)
                    and at not in ("end", "after")
                    and at.lower() not in line["text"].lower()
                ):
                    errors.append(f"{b['id']} line {li + 1}: anchor '{at}' is not in the line")
                if op.get("el") and op["el"] not in ids:
                    errors.append(f"{b['id']} line {li + 1}: element '{op['el']}' is not on the stage")
        terms = [op.get("text") for _, op in ops if op.get("do") == "term"]
        if b.get("role") != "rung" and terms:
            errors.append(f"{b['id']}: term plates belong to rung beats")
        if b.get("role") == "rung":
            kinds = [
                (
                    "fail"
                    if op["do"] == "tint" or (op["do"] == "verdict" and not op.get("ok"))
                    else "term"
                    if op["do"] == "term"
                    else "other"
                )
                for _, op in ops
            ]
            if "fail" not in kinds:
                errors.append(f"{b['id']}: the failure is never shown (no red tint or cross)")
            if "term" not in kinds:
                errors.append(f"{b['id']}: the fix is never named on screen")
            elif "fail" in kinds and kinds.index("fail") > kinds.index("term"):
                errors.append(f"{b['id']}: the name lands before the failure is shown")
            for li, line in enumerate(b["lines"]):
                if any(op["do"] == "term" for op in line.get("ops", [])) and (
                    not number(line.get("gap")) or line["gap"] < TERM_GAP
                ):
                    errors.append(
                        f'{b["id"]} line {li + 1}: a line that names the term needs "gap": 0.9 so the plate has the screen to itself'
                    )
            if terms != names[rungs.index(b) : rungs.index(b) + 1]:
                errors.append(f"{b['id']}: name this rung's planned term once")
    if not skit and not any(
        op["do"] == "verdict" and not op.get("ok")
        for b in beats
        for l in b["lines"]
        for op in l.get("ops", [])
        if "think" in l["text"].lower()
    ):
        warnings.append("the wrong fix from the plan has no 'you might think' beat with a cross")

    errors.extend(plain_errors(plan, names, topic, beats, metrics))
    metrics["words"] = words
    return errors


def plain_errors(plan, names, topic, beats, metrics):
    """Check what the viewer hears (`say` when present) and what the captions show."""
    errors = []
    lines = [line for b in beats for line in b["lines"]]
    spoken = " ".join(line.get("say") or line["text"] for line in lines)
    written = " ".join(line["text"] for line in lines)

    def sentences(script):
        return [x for x in re.split(r"(?<=[.?!])\s+", script) if x.strip()]

    for x in dict.fromkeys(sentences(spoken) + sentences(written)):
        n = len(x.split())
        if n > 18:
            errors.append(f'plain: a {n}-word sentence; split it (max 18): "{x[:60]}..."')
    allowed = {
        w.lower() for n in [topic] + list(plan.get("plain_ok") or []) for w in re.findall(r"[A-Za-z]+", plain(n or ""))
    }
    hard = set()
    for line in lines:
        # A ladder name is plain from the line whose term plate teaches it.
        for op in line.get("ops", []):
            if op.get("do") == "term" and op.get("text") in names:
                allowed.update(w.lower() for w in re.findall(r"[A-Za-z]+", plain(op["text"])))
        for w in word_tokens(line["text"]) + word_tokens(line.get("say") or ""):
            parts = w.lower().split("-")
            if w.lower() not in allowed and all(p not in allowed for p in parts) and max(map(syllables, parts)) >= 4:
                hard.add(w.lower())
    if hard:
        errors.append(
            f"plain: long words a 12 year old would trip on: {', '.join(sorted(hard))}. Swap them, or teach one as a term, "
            "or list it in the plan's 'plain_ok' if there is truly no simpler word"
        )
    toks, said = word_tokens(spoken), sentences(spoken)
    if toks and said:
        grade = (
            0.39 * len(toks) / len(said)
            + 11.8 * sum(syllables(part) for w in toks for part in w.split("-")) / len(toks)
            - 15.59
        )
        metrics.update(reading_grade=round(grade, 1), longest_sentence=max(len(x.split()) for x in said))
        if grade > 6.5:
            errors.append(
                f"plain: reading grade {grade:.1f}; get it to 6.5 or lower with shorter sentences and shorter words"
            )
    if plan.get("everyday"):
        keys = [w for w in re.findall(r"[a-z]+", plan.get("everyday_words", "").lower()) if len(w) >= 3]
        if not keys:
            errors.append(
                "plan: 'everyday_words' is missing: two or three words from the comparison that the script must say out loud"
            )
        heard = set(re.findall(r"[a-z]+", plain(spoken).lower()))
        missing = [w for w in keys if w not in heard]
        if missing:
            errors.append(
                f"plain: the everyday comparison is in the plan but the script never says: {', '.join(missing)}"
            )
    first = beats[0]["lines"][0]
    count = max(len(first["text"].split()), len((first.get("say") or "").split()))
    if count > 14:
        errors.append(f"plain: the first line is {count} words; open in 14 or fewer")

    return errors


def pacing(directory, plan, lesson, t, warnings, metrics):
    errors = check_timings(lesson, t, providers=("lines", "kokoro", "elevenlabs", "take", "qwen"))
    if errors:
        return [e.replace("story", "lesson") for e in errors]
    grid = t.get("grid")
    if grid is not None and (
        not isinstance(grid, dict)
        or not math.isfinite(grid.get("period", 0))
        or grid.get("period", 0) <= 0
        or not math.isfinite(grid.get("offset"))
    ):
        return ["timings.grid needs a positive period and a finite offset"]
    skit = plan.get("kind") == "skit"
    beats = lesson["beats"]
    dur = t["duration"]
    lo, hi = (12, 45) if skit else (40, 180)
    if not lo <= dur <= hi:
        errors.append(f"timing: {dur:.0f} s; {'skits' if skit else 'lessons'} run {lo} to {hi} s")
    times = []
    for b, tb in zip(beats, t["beats"]):
        for line, tl in zip(b["lines"], tb["lines"]):
            if "words" in tl:
                ws = tl["words"]
                if (
                    not isinstance(ws, list)
                    or len(ws) != len(line["text"].split())
                    or any(
                        not isinstance(w, dict)
                        or not number(w.get("s"))
                        or not number(w.get("e"))
                        or not tl["start"] <= w["s"] <= w["e"] <= tl["end"]
                        for w in ws
                    )
                ):
                    return ["timings: word times must match the spoken line"]
            for op in line.get("ops", []):
                at = op.get("at", 0)
                base = (
                    tl["start"] + at
                    if isinstance(at, (int, float))
                    else tl["end"]
                    if at in ("end", "after")
                    else tl["start"]
                    + (tl["end"] - tl["start"])
                    * max(0, line["text"].lower().find(at.lower()))
                    / len(line["text"])
                )
                times.append(base + op.get("delay", 0))
    spoken = [
        (b["id"], li, line, tl)
        for b, tb in zip(beats, t["beats"])
        for li, (line, tl) in enumerate(zip(b["lines"], tb["lines"]))
    ]
    for k, (beat_id, li, line, tl) in enumerate(spoken):
        if any(op.get("do") == "term" for op in line.get("ops", [])):
            following = spoken[k + 1][3]["start"] if k + 1 < len(spoken) else t["outro_start"]
            if following - tl["end"] < TERM_GAP - 0.002:
                errors.append(
                    f"{beat_id} line {li + 1}: the next line starts {following - tl['end']:.2f} s after the term; "
                    f"leave at least {TERM_GAP} s so the plate has the screen"
                    + (" (record a pause after it)" if t.get("provider") == "take" else "")
                )
    if t.get("synthetic") is False and not human_voice(directory, t):
        warnings.append(
            "timings say the voice is human, but zing lesson voice --human did not record this narration; "
            "the end card keeps the AI-voice credit"
        )
    times = sorted(times)
    gaps = [(b - a, a) for a, b in zip(times, times[1:]) if b - a > 4.5 and a < t.get("outro_start", dur)]
    for g, a in gaps:
        warnings.append(f"timing: the picture holds still for {g:.1f} s from {a:.1f} s")
    metrics.update(
        duration=dur, picture_changes=len(times), words_per_minute=round(metrics["words"] / dur * 60)
    )
    return errors


def check(directory, *, plan_only=False, timed=True):
    """Report plan errors before touching the lesson or its recorded timings."""
    warnings, metrics = [], {}
    try:
        plan = read(directory, "plan")
        errors = plan_errors(plan)
        if not errors and not plan_only:
            lesson = read(directory, "lesson")
            errors = script_errors(plan, lesson, warnings, metrics)
            if not errors and timed and (Path(directory) / "timings.json").exists():
                errors = pacing(directory, plan, lesson, read(directory, "timings"), warnings, metrics)
    except (LessonError, TypeError, ValueError, KeyError, AttributeError, IndexError) as exc:
        errors = [f"Invalid lesson input: {exc}"]
    return {"valid": not errors, "problems": errors, "warnings": warnings, "metrics": metrics}


def require(directory, *, timed=False):
    report = check(directory, timed=timed)
    if not report["valid"]:
        raise LessonError("\n".join(report["problems"]))
    return read(directory, "lesson")
