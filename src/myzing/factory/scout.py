"""Scout: pick the strongest self-contained moments from an episode transcript, then snap them to sentences."""
from __future__ import annotations

import math
from typing import NamedTuple, NoReturn

from . import campaign
from .lineup import FILLER, LATE_S, NEAR_S, STOP, Lineup, alike, negative, tokens
from .source import segments_from_words
from .tools import data_path

ON_LINE_S = 0.15        # a pick this close to a line's own time means that line; the prompt shows tenths
AROUND_S = 12.0         # how much text on each side of a pick is lined up
REACH_S = 6.5           # a pick that stops mid-sentence runs on to a full stop this close
LONGEST_S = 900         # lining up takes time and memory with the square of the length
ROOM_S = 0.05           # quiet left around a clip's first and last word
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


class Unsure(ValueError):
    """The words of a pick could not be confirmed, so it must not be cut. The message is for the user."""


def spoken(lines: list[dict]) -> list[dict]:
    """The transcript lines with text and usable times."""
    return _usable(lines, "text")


def timed(words: list[dict]) -> list[dict]:
    """The words with usable times, in order. A word file from elsewhere can hold gaps and nonsense, and where two chunks
    of audio met, the speech model can write one word down twice, on top of itself."""
    out: list[dict] = []
    for w in sorted(_usable(words, "w"), key=lambda w: (w["s"], w["e"])):
        if out and w["s"] < out[-1]["e"] and tokens(w["w"]) == tokens(out[-1]["w"]):
            out[-1] = {**w, "s": out[-1]["s"], "e": max(w["e"], out[-1]["e"])}
        else:
            out.append(w)
    return out


def _usable(rows: list[dict], text: str) -> list[dict]:
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get(text), str) and r[text].strip()
            and all(isinstance(r.get(k), (int, float)) and math.isfinite(r[k]) for k in ("s", "e")) and 0 <= r["s"] <= r["e"]]


def snap(moment: dict, words: list[dict], brief: dict | None = None, mode: str = "context",
         lines: list[dict] | None = None, bounds: tuple[float, float] | None = None) -> dict:
    """Move a pick onto its words: whole words only, no leading filler (And/So/Yeah/Well/Um), and on to a full stop.

    ``lines`` is the transcript the moment was picked from (without one, the words are their own); ``words`` come from another
    speech pass, whose times can sit a second away. ``bounds`` is the shortest and longest a clip may run.

    In this order, with no way round it: find the picked words in both texts (_Pick), settle the exact times (_fit), check
    those times (_check). The words it plays are kept in ``heard``, and nothing after this may play others. ``more`` marks a
    word that the transcript has another word after, which was not heard. Raises Unsure when they cannot be confirmed. The
    pick itself is kept in scout_start and scout_end (scout_spans for a film): see ``picked``."""
    words = timed(words)
    lines = segments_from_words(words) if lines is None else spoken(lines)
    if not words:
        raise Unsure("No words were heard in this recording. Check its audio.")
    if not lines:
        raise Unsure("This project has no transcript to check the clip against. Redo the scout to make one.")
    spans = moment.get("spans") or [moment]
    limits, length = length_bounds(brief or {}, mode), sum(s["end"] - s["start"] for s in spans)
    low, high = bounds or (0, math.inf)
    if length >= limits.get("min_seconds", math.inf) - 1e-6:         # a pick already outside the brief stays as it is
        low = max(low, limits["min_seconds"])
    if "max_seconds" in limits:
        high = min(high, max(limits["max_seconds"], length))
    whole = (moment.get("whole") and not moment.get("trimmed") and moment["start"] <= lines[0]["s"] + ON_LINE_S
             and moment["end"] >= lines[-1]["e"] - ON_LINE_S)
    picks = [_Pick(s["start"], s["end"], words, lines, whole) for s in spans]
    runs = [(p.first, p.last) for p in picks]
    try:
        cuts = _fit(runs, words, low, high)
    except Unsure:
        if all(p.last == p.own for p in picks):
            raise
        runs = [(p.first, p.own) for p in picks]                     # no room for the rest of the sentence
        cuts = _fit(runs, words, low, high)
    _check(cuts, runs, words, low, high)
    missed = set().union(*(p.missed() for p in picks))
    moment = {**moment, "heard": [{**words[n], "more": True} if n in missed and n < last.at else words[n]
                                  for first, last in runs for n in range(first.at, last.at + 1)]}
    if moment.get("spans"):
        played = [{**s, "start": a, "end": b} for s, (a, b) in zip(spans, cuts)]
        return {**moment, "scout_spans": moment["spans"], "spans": played, "start": cuts[0][0], "end": cuts[-1][1]}
    return {**moment, "scout_start": moment["start"], "scout_end": moment["end"], "start": cuts[0][0], "end": cuts[0][1]}


def picked(moment: dict) -> dict:
    """The moment as it was picked, before snap."""
    out = {k: v for k, v in moment.items() if k not in ("scout_start", "scout_end", "scout_spans", "heard", "snapped", "timing_error")}
    if moment.get("scout_spans"):
        out.update(spans=moment["scout_spans"], start=moment["scout_spans"][0]["start"], end=moment["scout_spans"][-1]["end"])
    elif "scout_start" in moment and "scout_end" in moment:
        out.update(start=moment["scout_start"], end=moment["scout_end"])
    return out


class Edge(NamedTuple):
    """A confirmed first or last word: its index, how much quiet is known beside it, which word of the transcript it is,
    whether a sentence ends on it, and how much of the quiet to play."""
    at: int
    free: float
    said: int
    stop: bool = False
    room: float = ROOM_S


class _Pick:
    """The words one picked stretch means. ``own`` ends it where it was picked, ``last`` at the full stop.

    A pick on transcript lines means those lines' words. A pick between lines means every word whose middle is inside it. A
    whole recording means everything heard in it."""

    def __init__(self, start: float, end: float, words: list[dict], lines: list[dict], whole: bool | None = False):
        self.start, self.end, self.words, self.lines = start, end, words, lines
        if end - start > LONGEST_S:
            raise Unsure(f"The pick runs {(end - start) / 60:.0f} minutes, too long to check word by word. Pick shorter parts.")
        self.up = Lineup(lines, words, start - AROUND_S, end + AROUND_S)
        if whole:
            self.first, self.own = self._everything()
            self.last = self.own
            return self._agree(self.first, self.own)
        inside = [i for i, w in enumerate(words) if start <= _middle(w) <= end]
        opens, closes = self._line("s", start), self._line("e", end)
        if not inside and None in (opens, closes):
            raise Unsure(f"No words were heard between {_stamp(start)} and {_stamp(end)}. Trim the clip to a line "
                         "with speech or check the audio.")
        until = inside[-1] if closes is None else None
        self.first = self._opening(opens, closes, until) if opens is not None else self._heard(_after_filler(inside, words), -1)
        self.own = self._closing(closes) if closes is not None else self._heard(inside[-1], 1)
        if self.own.at < self.first.at:
            self._refuse(1)
        self._agree(self.first, self.own)
        self.last = self.own
        try:                                        # the rest of the sentence, when that was heard clearly too
            stop = self._full_stop()
            self._agree(self.first, stop)
            self.last = stop
        except Unsure:
            pass

    def _everything(self) -> tuple[Edge, Edge]:
        """A whole recording, from the first word that is not a filler. The transcript must open and close on it too."""
        said, last = self.up.said, len(self.words) - 1
        i = next((i for i, u in enumerate(said) if u.token not in FILLER), 0)
        for n, step in ((i, -1), (len(said) - 1, 1)):
            j = self.up.partner(n) if said else None
            if (j is None or said[n].token != self.up.heard[j].token or len(said[n].at) != len(self.up.heard[j].at)
                    or self.up.doubtful(n, j, step)):
                self._refuse(step)
        rest = max(ROOM_S, self.end - self.words[last]["e"])         # a take plays to its end
        first = _after_filler(range(last + 1), self.words)
        return Edge(first, self.up.quiet(i, first, -1), i), Edge(last, math.inf, len(said) - 1, room=rest)

    def _line(self, key: str, at: float) -> int | None:
        n = min(range(len(self.lines)), key=lambda n: abs(self.lines[n][key] - at), default=None)
        return n if n is not None and abs(self.lines[n][key] - at) <= ON_LINE_S and tokens(self.lines[n]["text"]) else None

    def missed(self) -> set[int]:
        """The words after which the transcript may have one that was not heard: every word between two that both passes
        have, when the passes differ in between."""
        said, out, lost, last = self.up.said, set(), False, self.first.at
        for i in range(self.first.said, self.last.said + 1):
            j = self.up.partner(i)
            if j is None or len(self.up.heard[j].at) < len(said[i].at) or not alike(said[i].token, self.up.heard[j].token):
                lost = True
                continue
            if lost:
                out.update(range(last, self.up.heard[j].at[-1] + 1))
            lost, last = False, self.up.heard[j].at[-1]
        return out | set(range(last, self.last.at)) if lost else out

    def _opening(self, line: int, closes: int | None, until: int | None) -> Edge:
        """The first word of a line that is not a filler, no further than the line or the word the pick ends on."""
        said, heard = self.up.said, self.up.heard
        i, final = next(i for i, u in enumerate(said) if line in u.at), line if closes is None else closes
        while said[i].token in FILLER and i + 1 < len(said) and said[i + 1].at[0] <= final:
            j = self.up.partner(i + 1)
            if until is not None and j is not None and heard[j].at[0] > until:
                break
            i += 1
        return self._edge(i, sum(n >= line for n in said[i].at), -1)

    def _closing(self, line: int) -> Edge:
        i = max(i for i, u in enumerate(self.up.said) if line in u.at)
        return self._edge(i, sum(n <= line for n in self.up.said[i].at), 1)

    def _heard(self, at: int, step: int) -> Edge:
        """An edge picked by time: the word heard there, if the transcript has it there too."""
        j = next((j for j, u in list(enumerate(self.up.heard))[::-step] if at in u.at), None)      # "18,000" is two units
        i = None if j is None else self.up.meets(j)
        if i is None or len(self.up.said[i].at) != len(self.up.heard[j].at):
            self._refuse(step, at)
        copies = self.up.heard[j].at
        edge = self._edge(i, len(copies) - copies.index(at) if step < 0 else len(copies) - copies[::-1].index(at), step, at)
        said, n = self.up.said, i + step
        if 0 <= n < len(said) and self.up.partner(n) is None and (
                said[n].s < self.end - LATE_S if step > 0 else said[n].e > self.start + LATE_S):
            self._refuse(step, at)                  # the transcript has more speech inside the pick, and it was not heard
        return edge

    def _edge(self, i: int, copies: int, step: int, at: int | None = None) -> Edge:
        found = self.up.edge(i, copies, step)
        if found is None:
            self._refuse(step, at)
        return Edge(*found, i, step > 0 and (self.up.said[i].stop[copies - 1] or bool(STOP.search(self.words[found[0]]["w"]))))

    def _full_stop(self) -> Edge:
        """The end of the sentence the pick stops in, in the transcript or the word pass. It only ever moves forward."""
        if self.own.stop:
            return self.own
        for i in range(self.own.said, len(self.up.said)):
            unit, j = self.up.said[i], self.up.partner(i)
            past = 0
            if i == self.own.said:                  # "um um.": the stop can be on a later copy of the same word
                copies = self.up.heard[j].at
                if len(copies) != len(unit.at) or self.own.at not in copies:
                    continue
                past = copies.index(self.own.at) + 1
            if (unit.s if j is None else self.up.heard[j].s) > self.end + REACH_S:
                break
            stops = [n for u in (unit, *([self.up.heard[j]] if j is not None else [])) for n, stop in enumerate(u.stop)
                     if stop and n >= past]
            if stops:
                heard, own = self.up.heard, self.up.partner(self.own.said)
                between = heard[own + 1:j] if None not in (own, j) else []
                if min(stops) >= len(unit.at) or any(any(u.stop) for u in between):     # only one pass has a stop there
                    self._refuse(1)
                return self._edge(i, min(stops) + 1, 1)
        return self.own

    def _agree(self, first: Edge, last: Edge) -> None:
        """Both passes must have every "not" between these words, as often as each other, and share at least half of them."""
        said, heard = self.up.said, self.up.heard
        meets = {i: self.up.partner(i) for i in range(first.said, last.said + 1)}
        met = {j: i for i, j in meets.items() if j is not None}
        played = [j for j, u in enumerate(heard) if u.at[-1] >= first.at and u.at[0] <= last.at]
        denied = [said[i].token for i, j in meets.items()
                  if negative(said[i].token) and (j is None or not negative(heard[j].token)
                                                  or len(said[i].at) != len(heard[j].at))]
        denied += [heard[j].token for j in played if negative(heard[j].token)
                   and (j not in met or not negative(said[met[j]].token))]
        if denied:
            raise Unsure(f'The transcript and the speech disagree on "{denied[0]}" between {_stamp(self.start)} and '
                         f"{_stamp(self.end)}, so the clip could say the opposite. Check the audio or pick another line.")
        same = sum(said[i].token == heard[j].token for j, i in met.items())
        most = max(len(meets), len(played))
        if 2 * same < most:
            raise Unsure(f"The transcript and the speech share only {same} of {most} words between {_stamp(self.start)} and "
                         f"{_stamp(self.end)}. Check that the transcript is for this video.")

    def _refuse(self, step: int, at: int | None = None) -> NoReturn:
        time = (self.start if step < 0 else self.end) if at is None else self.words[at]["s" if step < 0 else "e"]
        said = " ".join(line["text"] for line in self.lines if line["s"] < time + .5 and line["e"] > time - .5)
        heard = " ".join(w["w"] for w in self.words if abs(_middle(w) - time) <= 1.5)
        raise Unsure(f"Could not confirm where the clip {'starts' if step < 0 else 'ends'} ({_stamp(time)}). The transcript "
                     f'has "{_short(said, step)}" and the speech was heard as "{_short(heard, step) or "nothing"}". Trim the '
                     "clip to a nearby line or check the audio.")


def _stamp(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def _short(text: str, step: int) -> str:
    return text if len(text) <= 60 else text[:60].rsplit(" ", 1)[0] + "..." if step < 0 else "..." + text[-60:].split(" ", 1)[-1]


def _middle(w: dict) -> float:
    return (w["s"] + w["e"]) / 2


def _after_filler(inside, words: list[dict]) -> int:
    """The first of these words that is not a filler, or the last one."""
    return next((i for i in inside if set(tokens(words[i]["w"])) - FILLER), inside[-1])


def _fit(runs: list[tuple[Edge, Edge]], words: list[dict], low: float, high: float) -> list[tuple[float, float]]:
    """Exact times for the runs of words: some quiet around each, more or less of it to stay inside the limits.

    Works in whole milliseconds, so a length is never rounded over a limit."""
    played = [i for first, last in runs for i in range(first.at, last.at + 1)]
    if len(played) != len(set(played)):
        raise Unsure("Two parts of this film would play the same words. Pick parts that do not share a line.")
    edges, room, free = [], [], []                      # room and free hold two entries per run: before it and after it
    for first, last in runs:
        a, b = words[first.at], words[last.at]
        spoke, quiet = min(w["s"] for w in words[first.at:last.at + 1]), max(w["e"] for w in words[first.at:last.at + 1])
        for w in (a, b):
            if w["s"] == w["e"]:
                raise Unsure(f'"{w["w"]}" ({_stamp(w["s"])}) has no usable word timing. Trim the clip to a nearby line.')
        ahead = max((w["e"] for w in words[:first.at]), default=0)
        behind = min((w["s"] for w in words[last.at + 1:]), default=quiet + max(ROOM_S, last.room))
        if ahead > spoke or behind < quiet or quiet > b["e"] + ROOM_S:
            raise Unsure(f"Two voices overlap where the clip {'starts' if ahead > spoke else 'ends'} "
                         f"({_stamp(spoke if ahead > spoke else quiet)}). Trim the clip to a nearby line.")
        edges.append((math.floor(spoke * 1000 + 1e-6), math.ceil(quiet * 1000 - 1e-6)))
        for gap, edge in ((spoke - ahead, first), (behind - quiet, last)):
            free.append(int(min(gap, edge.free, max(NEAR_S, edge.room)) * 1000 + 1e-6))
            room.append(min(free[-1], round(edge.room * 1000)))
    spoken = sum(b - a for a, b in edges)
    low, high = math.ceil(low * 1000 - 1e-6), high if high == math.inf else math.floor(high * 1000 + 1e-6)
    if spoken > high:
        raise Unsure(f"The picked words run {spoken / 1000:.1f} s and the limit is {high / 1000:g} s. Pick fewer lines.")
    if spoken + sum(free) < low:
        raise Unsure(f"The picked words run {spoken / 1000:.1f} s and a clip needs {low / 1000:g} s. Pick another line with them.")
    while spoken + sum(room) > high:
        room[max(range(len(room)), key=lambda k: room[k])] -= 1
    while spoken + sum(room) < low:
        room[min((k for k in range(len(room)) if room[k] < free[k]), key=lambda k: room[k])] += 1
    return [((a - room[2 * n]) / 1000, (b + room[2 * n + 1]) / 1000) for n, (a, b) in enumerate(edges)]


def _check(cuts: list[tuple[float, float]], runs: list[tuple[Edge, Edge]], words: list[dict], low: float, high: float) -> None:
    """The one check, on the exact times that will be cut: every picked word whole, no part of any other, the length allowed.
    Nothing may move the times after it."""
    near = .001                                     # times are whole milliseconds
    for (start, end), (first, last) in zip(cuts, runs):
        for n, w in enumerate(words):
            ok = start <= w["s"] + near and w["e"] <= end + near if first.at <= n <= last.at else (
                w["e"] <= start + near or w["s"] >= end - near)
            if not ok:
                raise Unsure(f'"{w["w"]}" ({_stamp(w["s"])}) would be cut through. Trim the clip to a nearby line.')
        ahead = min(w["s"] for w in words[first.at:last.at + 1]) - start
        behind = end - max(w["e"] for w in words[first.at:last.at + 1])
        if ahead > first.free + near or behind > last.free + near:
            raise Unsure(f"The transcript has a word beside {_stamp(start if ahead > first.free else end)} that was not heard. "
                         "Trim the clip to a nearby line.")
    if not low - near <= sum(end - start for start, end in cuts) <= high + near:
        raise Unsure(f"The clip would not fit its limits of {low:g} to {high:g} s. Pick another line.")
