"""Scout: pick the strongest self-contained moments from an episode transcript, then snap them to sentences."""
from __future__ import annotations

import math
import re

from . import campaign
from .tools import data_path

FILLER = {"and", "so", "yeah", "well", "um", "uh", "like", "okay", "ok"}
PICK_S, DRIFT_S = 0.15, 2.0     # a pick this close to a line's time means that line; its words lie this close by
AROUND_S = 15.0                 # how much text on each side of a pick is matched up
PAD_S = 0.05                    # air left around a clip's first and last word
STOP = re.compile(r"""[.?!\u3002\uff01\uff1f\u2026]["'\u201d\u2019\u300d)\]]*$""")   # also full-width stops
ARCHETYPES = ("confession", "conflict", "counterintuitive", "how_it_works", "funny", "origin", "prediction", "other")


def prompt(segments: list[dict], n: int, mode: str = "context", *, focus: str | None = None,
           taste: list[dict] | None = None, news: dict | None = None, brief: dict | None = None,
           channel: str | None = None, ranked: str | None = None) -> str:
    lines = "\n".join(f"[{s['s']:.1f}-{s['e']:.1f}] {s['text']}" for s in segments)
    if news:   # the clips are the backstory to today's news
        lines = (f"NEWS PEG: {news['peg']}\nThese clips are posted as \"here's how it happened\" shorts about this news. "
                 "Favor moments where the speaker explains how it came about: the origin, the turning points, the bets "
                 "and the numbers.\n\n" + lines)
    return (data_path("prompts", "scout-launch.md" if mode == "launch" else "scout.md").read_text(encoding="utf-8")
            .replace("{LENGTH}", length_rule(brief or {}, mode)).replace("{BRIEF}", brief_rules(brief or {}))
            .replace("{N}", str(n)).replace("{STEER}", steer(focus, taste, channel, ranked)).replace("{TRANSCRIPT}", lines))


def length_bounds(brief: dict, mode: str) -> dict:
    return {key: brief[key] + margin for key, margin in (("min_seconds", 1.0),
            ("max_seconds", -4.0 if mode == "launch" else -1.0)) if key in brief}


def length_rule(brief: dict, mode: str) -> str:
    brief = length_bounds(brief, mode)
    low, high = brief.get("min_seconds"), brief.get("max_seconds")
    if low is not None or high is not None:
        bounds = f"{low:g} to {high:g}" if low is not None and high is not None else (
            f"at least {low:g}" if low is not None else f"at most {high:g}")
        return f"Each clip must use {bounds} seconds of source material in total."
    return ("40 to 120 seconds of speech in total. A second film can be a 20 to 35 second teaser."
            if mode == "launch" else "25–70 seconds of speech.")


def brief_rules(brief: dict) -> str:
    out = []
    if brief.get("banned"):
        out.append("Avoid these topics. " + "; ".join(brief["banned"]))
    if brief.get("notes"):
        out.append(brief["notes"])
    return "Campaign rules\n" + "\n".join(out) + "\n\n" if out else ""


CALLS = {"post": "POSTED", "fix": "POSTED AFTER EDITS", "no": "PASSED"}


def steer(focus: str | None, taste: list[dict] | None, channel: str | None = None, ranked: str | None = None) -> str:
    """What the user asked for, and the Post/No calls they made on earlier clips of this show."""
    out = []
    if focus:
        out.append(f"WHAT THE USER WANTS: {focus}\nFavor moments about this. If fewer fit than asked for, fill the rest "
                   "with the strongest other moments, and say in each 'why' whether it is on the user's ask.")
    calls = [r for r in taste or [] if r.get("v") in CALLS and r.get("hook")]
    if calls:
        out.append("THE USER'S PAST CALLS on clips from this show, newest first. Learn what they post and what they "
                   "pass on, and don't pick moments like the passed ones:\n" + "\n".join(
                       f"- {CALLS[r['v']]}: \"{r['hook'].replace('*', '')}\"" + (f" ({r['topic']})" if r.get("topic") else "")
                       + (f". Their reason: {r['why']}" if r.get("why") else "") for r in calls))
    if channel:
        from myzing.channels.learn import steer as learned
        out.append(learned(channel))
    if ranked:
        out.append(ranked)
    return "\n\n".join(out) + "\n\n" if out else ""


def parts(moment: dict) -> list[list[float]]:
    """The spans a moment plays, in order: one for a clip, several for a launch film."""
    return [[s["start"], s["end"]] for s in moment["spans"]] if moment.get("spans") else [[moment["start"], moment["end"]]]


def check(answer: dict, duration: float | None = None, brief: dict | None = None, mode: str = "context") -> list[dict]:
    moments = answer.get("moments")
    if not isinstance(moments, list) or not moments:
        raise ValueError("scout answer needs a non-empty 'moments' list")
    out, off = [], []
    for m in moments:
        spans = [{"start": float(s["start"]), "end": float(s["end"]), "role": str(s.get("role", ""))}
                 for s in m.get("spans") or []]
        for s in spans or [{"start": float(m["start"]), "end": float(m["end"])}]:
            if not 0 <= s["start"] < s["end"] or (duration and s["start"] >= duration):
                raise ValueError(f"moment {s['start']}-{s['end']} is outside the episode")
        if any(a["start"] < b["end"] and b["start"] < a["end"] for i, a in enumerate(spans) for b in spans[i + 1:]):
            raise ValueError("a film uses the same part of the recording twice")
        rec = {"hook": str(m["hook"]), "why": str(m.get("why", "")), "topic": str(m.get("topic", "")), "score": m.get("score", "")}
        rec["archetype"] = m.get("archetype") if m.get("archetype") in ARCHETYPES else "other"
        if spans:
            rec.update(start=spans[0]["start"], end=spans[-1]["end"], spans=spans)
        else:
            rec.update(start=float(m["start"]), end=float(m["end"]))
        errors = campaign.length_errors(length_bounds(brief or {}, mode), sum(b - a for a, b in parts(rec)))
        if errors:                                  # one long pick drops out; the rest of the answer stands
            off += errors
            continue
        out.append(rec)
    if not out:
        raise ValueError("; ".join(off))
    return out


def timed(words: list[dict]) -> list[dict]:
    """The words that have a start and an end; a word file from elsewhere can lack one."""
    return [w for w in words if all(isinstance(w.get(k), (int, float)) for k in ("s", "e"))]


def snap(moment: dict, words: list[dict], brief: dict | None = None, mode: str = "context",
         segments: list[dict] | None = None, bounds: tuple[float, float] | None = None) -> dict:
    """End on a sentence end and start after a leading filler word (And/So/Yeah/Well/Um); each span of a film alike.

    ``segments`` is the transcript the moment was picked from. Its times come from another speech pass than ``words``
    and can sit a second away from them, so the two texts are matched up first (``_owners``) and a pick on a line
    takes that line's own words. A cut is a run of whole words; no word is cut through or played in two spans.
    ``bounds`` is the shortest and longest a clip may run. A snap that breaks a limit the pick kept is adjusted within
    the air around its words, and dropped if that is not enough."""
    words = timed(words)
    picks = [(s["start"], s["end"]) for s in moment.get("spans") or [moment]]
    runs = _apart([_run(a, b, words, segments, bool(moment.get("whole"))) for a, b in picks])
    if not any(runs):
        return moment
    picked, limits = sum(b - a for a, b in picks), length_bounds(brief or {}, mode)

    def fits(cuts):
        length = round(sum(b - a for a, b in cuts), 2)
        return not campaign.length_errors(limits, length) and not (
            bounds and bounds[0] <= picked <= bounds[1] and not bounds[0] <= length <= bounds[1])

    def cuts(before, after):
        return [_cut(run, words, before, after, runs) if run else pick for run, pick in zip(runs, picks)]
    # the usual air first, then less of it for a clip that runs over; the pick itself if it cuts through no word; then
    # more air for one that falls short
    split = any(w["s"] < edge < w["e"] for pick in picks for edge in pick for w in words)
    for before, after in ((PAD_S, PAD_S), (PAD_S, 0), (0, PAD_S), (0, 0), (None, None), (.5, PAD_S), (PAD_S, .5), (.5, .5), (1, 1)):
        if before is None:
            if split:
                continue
            return moment
        found = cuts(before, after)
        if fits(found):
            break
    else:
        return moment
    kept = {"scout_start": moment.get("start"), "scout_end": moment.get("end")} if not moment.get("spans") else {}
    if moment.get("spans"):
        kept["spans"] = [{**s, "start": a, "end": b} for s, (a, b) in zip(moment["spans"], found)]
    return {**moment, **kept, "start": found[0][0], "end": found[-1][1]}


def _token(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _middle(w: dict) -> float:
    return (w["s"] + w["e"]) / 2


def _owners(segments: list[dict], words: list[dict], at: float) -> dict[int, tuple[int, bool]]:
    """{word index: (line index, same word)} around ``at``: which transcript line each heard word belongs to.

    One left-to-right alignment of the two texts. Order decides first and time settles repeats, so every word gets one
    line, a chorus stays in step, and a word far from a line can't be taken for it."""
    near = [n for n, seg in enumerate(segments) if seg["e"] >= at - AROUND_S and seg["s"] <= at + AROUND_S]
    said = []
    for n in near:
        tokens = [tok for tok in map(_token, segments[n]["text"].split()) if tok]
        step = (segments[n]["e"] - segments[n]["s"]) / max(1, len(tokens))
        said += [(tok, n, segments[n]["s"] + (k + .5) * step) for k, tok in enumerate(tokens)]
    heard = [(i, _token(w["w"]), _middle(w)) for i, w in enumerate(words) if abs(_middle(w) - at) <= AROUND_S and _token(w["w"])]
    gap = -.4
    rows = [[gap * k for k in range(len(heard) + 1)]]
    moves = []
    for j, (tok, n, when) in enumerate(said, 1):
        prev, row, move = rows[-1], [gap * j], []
        low, high = segments[n]["s"] - DRIFT_S, segments[n]["e"] + DRIFT_S
        for k, (_, word, mid) in enumerate(heard, 1):
            best, how = max((prev[k] + gap, "said"), (row[k - 1] + gap, "heard"))
            if low <= mid <= high:
                off = min(abs(mid - when), 3)
                if word == tok:
                    pair = prev[k - 1] + 2 - .3 * off
                elif min(len(word), len(tok)) > 1 and (word.startswith(tok) or tok.startswith(word)):   # "31" for "31st"
                    pair = prev[k - 1] + 1 - .3 * off
                else:                                     # misheard: only a word at about the same time
                    pair = prev[k - 1] - .3 - .5 * off
                if pair >= best:
                    best, how = pair, "pair"
            row.append(best)
            move.append(how)
        rows.append(row)
        moves.append(move)
    owner, j, k = {}, len(said), len(heard)
    while j and k:
        how = moves[j - 1][k - 1]
        if how == "pair":
            owner[heard[k - 1][0]] = (said[j - 1][1], heard[k - 1][1] == said[j - 1][0])
        j, k = j - (how != "heard"), k - (how != "said")
    # a word only the careful pass heard goes with the words around it, or with the nearer line at a border
    placed = sorted(owner)
    for i, _, mid in heard:
        if i in owner or not placed:
            continue
        left = max((p for p in placed if p < i), default=None)
        right = min((p for p in placed if p > i), default=None)
        a, b = (owner[p][0] if p is not None else None for p in (left, right))
        if a is None or b is None:                        # past the last match: only inside that line's own time
            line, between = (b, range(i, right)) if a is None else (a, range(left, i))
            if (segments[line]["s"] <= mid <= segments[line]["e"]
                    and not any(STOP.search(words[p]["w"]) for p in between)):
                owner[i] = (line, False)
        elif a != b and any(STOP.search(words[p]["w"]) for p in range(left, i)):
            owner[i] = (b, False)
        else:
            owner[i] = (a if mid <= (segments[a]["e"] + segments[b]["s"]) / 2 else b, False)
    return owner


def _line_words(at: float, edge: str, words: list[dict], segments: list[dict] | None) -> tuple[int, int] | None:
    """First and last word of the transcript line picked at ``at``, or None when the pick is not on a line's edge or
    the two passes heard different things there."""
    n = min(range(len(segments or [])), key=lambda n: abs(segments[n][edge] - at), default=None)
    if n is None or abs(segments[n][edge] - at) > PICK_S:
        return None
    owner = _owners(segments, words, at)
    mine = sorted(i for i, (line, _) in owner.items() if line == n)
    tokens = [tok for tok in map(_token, segments[n]["text"].split()) if tok]
    if not mine or 2 * sum(owner[i][1] for i in mine) < len(tokens):
        return None
    first, last = mine[0], mine[-1]
    # "You know, I... I really love" heard with one "I": the line that goes on with it keeps it
    if (first and _token(words[first]["w"]) != tokens[0] == _token(words[first - 1]["w"])
            and words[first]["s"] - words[first - 1]["e"] < .3):
        first -= 1
    return first, last


def _run(start: float, end: float, words: list[dict], segments: list[dict] | None, whole: bool) -> tuple[int, int] | None:
    """The first and last word (by index) of the clip picked at start-end."""
    opening, closing = _line_words(start, "s", words, segments), _line_words(end, "e", words, segments)
    # a pick between lines keeps the word it lands in when most of that word is inside
    inside = [i for i, w in enumerate(words) if start <= _middle(w) <= end]
    ahead = [i for i, w in enumerate(words) if _middle(w) >= start and w["s"] <= end + 6.5]
    if not (opening or ahead):
        return None
    first = opening[0] if opening else ahead[0]
    if whole and inside:
        first = min(first, inside[0])
    reach = [i for i in range(first, len(words)) if words[i]["s"] <= end + 6.5] or [first]
    stay = closing[1] if closing and closing[1] >= first else reach[-1]          # "And." alone is still a line
    while first < stay and re.sub(r"[^a-z]", "", words[first]["w"].lower()) in FILLER:
        first += 1
    last = max(first, inside[-1] if inside else first)
    if whole:                                             # a whole recorded take keeps its end
        return first, max(last, closing[1] if closing else last)
    stops = [i for i in reach if i >= first and STOP.search(words[i]["w"])]
    if closing and closing[1] >= first:
        last = closing[1]
        if STOP.search(segments[min(range(len(segments)), key=lambda n: abs(segments[n]["e"] - end))]["text"].strip()):
            return first, last
    else:                                                 # the full stop the pick was aimed at, a moment early or late
        near = [i for i in stops if abs(words[i]["e"] - end) <= .5 and i >= last]
        near += [i for i in stops if i == last - 1 and words[last]["e"] > end and words[i]["e"] >= end - .5]
        if near:
            return first, min(near, key=lambda i: abs(words[i]["e"] - end))
    if last not in stops:
        after = [i for i in stops if i > last]
        before = [i for i in stops if i < last and words[i]["e"] > words[first]["s"] + 20]
        last = after[0] if after else (before[-1] if before else last)
    return first, last


def _apart(runs: list[tuple[int, int] | None]) -> list[tuple[int, int] | None]:
    """No word in two spans: where two runs share words, the later one in the episode keeps them."""
    out = list(runs)
    order = sorted((n for n, run in enumerate(out) if run), key=lambda n: out[n])
    for n, later in zip(order, order[1:]):
        if out[n] and out[n][1] >= out[later][0]:
            if out[n][0] < out[later][0]:
                out[n] = (out[n][0], out[later][0] - 1)
            else:                                         # both start on one word: the shorter run keeps it, and a
                rest = (out[n][1] + 1, out[later][1])     # span left with no words plays exactly as it was picked
                out[later] = rest if rest[0] <= rest[1] else None
    return out


def _between(a: dict, b: dict) -> float:
    """Where one span stops and the next starts when they share a border."""
    return (a["e"] + b["s"]) / 2 if a["e"] < b["s"] else b["s"]


def _cut(run: tuple[int, int], words: list[dict], before: float, after: float,
         runs: list[tuple[int, int] | None]) -> tuple[float, float]:
    """Times that play the whole run with some air around it, short of the middle of a word next door (that would
    caption it) and short of another span."""
    first, last = run
    start, end = max(0.0, words[first]["s"] - before), words[last]["e"] + after
    if first:
        start = max(start, _middle(words[first - 1]) + .01)
        if any(r and r[1] == first - 1 for r in runs):
            start = max(start, _between(words[first - 1], words[first]))
    if last + 1 < len(words):
        end = min(end, _middle(words[last + 1]))
        if any(r and r[0] == last + 1 for r in runs):
            end = min(end, _between(words[last], words[last + 1]))
    # hundredths are enough for air; at a word's own edge keep its exact time, so rounding never cuts it
    start, end = math.ceil(start * 100 - 1e-6) / 100, math.floor(end * 100 + 1e-6) / 100
    return min(start, words[first]["s"]), max(end, words[last]["e"])
