"""Scout: pick the strongest self-contained moments from an episode transcript, then snap them to sentences."""
from __future__ import annotations

import math
import re
from difflib import SequenceMatcher

from . import campaign
from .tools import data_path

FILLER = {"and", "so", "yeah", "well", "um", "uh", "like", "okay", "ok"}
PICK_S, DRIFT_S = 0.15, 2.0     # a pick this close to a line's time means that line; its words lie this close by
AROUND_S = 15.0                 # how much text on each side of a pick is matched up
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


def snap(moment: dict, words: list[dict], brief: dict | None = None, mode: str = "context",
         segments: list[dict] | None = None, bounds: tuple[float, float] | None = None) -> dict:
    """End on a sentence end and start after a leading filler word (And/So/Yeah/Well/Um); each span of a film alike.

    ``segments`` is the transcript the moment was picked from. Its times come from another speech pass than ``words``
    and can sit a second away from them, so a pick on a transcript line is found again by its words, not its time.
    ``bounds`` is the shortest and longest a clip may run. A snap that breaks a limit the pick kept is not used."""
    words = [w for w in words if w.get("s") is not None and w.get("e") is not None]
    if moment.get("spans"):
        spans = [{**s, **{k: v for k, v in _snap(s, words, segments).items() if k in ("start", "end")}} for s in moment["spans"]]
        for a in spans:                                   # neighbors in the episode never play the same word twice
            for b in spans:
                if a["start"] < b["start"] < a["end"]:
                    a["end"] = b["start"]
        snapped = {**moment, "spans": spans, "start": spans[0]["start"], "end": spans[-1]["end"]}
    else:
        snapped = _snap(moment, words, segments)
    picked, length = (sum(b - a for a, b in parts(m)) for m in (moment, snapped))
    if campaign.length_errors(length_bounds(brief or {}, mode), length):
        return moment
    if bounds and bounds[0] <= picked <= bounds[1] and not bounds[0] <= length <= bounds[1]:
        return moment
    return snapped


def _token(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _line_edge(segments: list[dict] | None, words: list[dict], at: float, edge: str) -> int | None:
    """Index of the word that opens (edge "s") or closes ("e") the transcript line picked at ``at``.

    The lines and the words around the pick are matched up as two texts, so a repeated phrase, a word only one pass
    heard, or a one-word line lands on the right side of the boundary."""
    line = min(segments or [], key=lambda seg: abs(seg[edge] - at), default=None)
    if line is None or abs(line[edge] - at) > PICK_S or (edge == "e" and not STOP.search(line["text"].strip())):
        return None
    near = [seg for seg in segments if seg["e"] >= at - AROUND_S and seg["s"] <= at + AROUND_S]
    said = [(tok, seg) for seg in near for tok in map(_token, seg["text"].split()) if tok]
    heard = [(i, _token(w["w"])) for i, w in enumerate(words) if at - AROUND_S <= w[edge] <= at + AROUND_S]
    heard = [(i, tok) for i, tok in heard if tok]
    if edge == "e":                                       # the same question asked from the other side
        said, heard = said[::-1], heard[::-1]
    own = [n for n, (_, seg) in enumerate(said) if seg is line]
    pairs = [(block.a + n, block.b + n)
             for block in SequenceMatcher(None, [x[0] for x in said], [x[1] for x in heard], autojunk=False).get_matching_blocks()
             for n in range(block.size)]
    pairs = [(a, b) for a, b in pairs
             if said[a][1]["s"] - DRIFT_S <= _middle(words[heard[b][0]]) <= said[a][1]["e"] + DRIFT_S]
    mine = [(a, b) for a, b in pairs if own and own[0] <= a <= own[-1]]
    if not mine or 2 * len(mine) < len(own):
        return None                                       # the passes heard different things here: go by time
    first, at_word = mine[0]
    before = max((b for a, b in pairs if a < own[0]), default=-1)
    neighbor_whole = any(a == own[0] - 1 for a, _ in pairs)
    for n in range(first - 1, own[0] - 1, -1):            # the line's outer words were misheard: take as many words back
        if at_word - 1 <= before:                         # "You know, I... I really" heard with one "I": it opens this line
            if at_word and edge == "s" and heard[at_word - 1][1] == said[n][0]:
                at_word -= 1
            break
        border = words[heard[at_word - 1 if edge == "s" else at_word][0]]
        if not neighbor_whole and STOP.search(border["w"]):
            break
        at_word -= 1
    return heard[at_word][0]


def _middle(w: dict) -> float:
    return (w["s"] + w["e"]) / 2


def _snap(moment: dict, words: list[dict], segments: list[dict] | None = None) -> dict:
    whole = moment.get("whole")                           # a whole recorded take keeps its end
    first = None if whole else _line_edge(segments, words, moment["start"], "s")
    last = None if whole else _line_edge(segments, words, moment["end"], "e")
    # a pick between lines keeps the word it lands in when most of that word is inside
    ws = [i for i, w in enumerate(words) if w["s"] <= moment["end"] + 6.5
          and (i >= first if first is not None else _middle(w) >= moment["start"])]
    if not ws:
        return moment
    k = 0
    while k < len(ws) - 1 and re.sub(r"[^a-z]", "", words[ws[k]]["w"].lower()) in FILLER:
        k += 1
    begin, ws = ws[k], ws[k:]
    inside = [i for i in ws if _middle(words[i]) <= moment["end"]] or ws[:1]
    stops = [i for i in ws if STOP.search(words[i]["w"])]
    # the full stop the pick was aimed at, a moment early or late, unless another whole word was picked after it
    near = [i for i in stops if abs(words[i]["e"] - moment["end"]) <= .5
            and not any(j > i and words[j]["e"] <= moment["end"] for j in inside)]
    final = inside[-1]
    if last is not None and last >= begin:
        final = last
    elif near and not whole:
        final = min(near, key=lambda i: abs(words[i]["e"] - moment["end"]))
    elif not whole and final not in stops:
        after = [i for i in stops if i > final]
        before = [i for i in stops if i in inside and words[i]["e"] > words[begin]["s"] + 20]
        final = after[0] if after else (before[-1] if before else final)
    # a little air on both sides, never as far as the middle of a word next door: that would caption it
    start, end = max(0.0, words[begin]["s"] - 0.05), words[final]["e"] + 0.05
    start, end = round(start, 2), round(end, 2)
    if begin and start <= _middle(words[begin - 1]):
        start = min(words[begin]["s"], math.floor(_middle(words[begin - 1]) * 100 + 1) / 100)
    if final + 1 < len(words) and end > _middle(words[final + 1]):
        end = max(words[final]["e"], math.floor(_middle(words[final + 1]) * 100) / 100)
    return {**moment, "scout_start": moment["start"], "scout_end": moment["end"], "start": start, "end": end}
