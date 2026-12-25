"""Line up a transcript with the word-timing pass, and say which edges both agree on.

The transcript a clip is picked from has rough times. The word pass has exact times and slightly different words. An edge
is good only when every best way of lining the two texts up puts it on the same heard word and agrees on what lies just
outside. Anything else is refused.
"""
from __future__ import annotations

import math
import re
import unicodedata
from difflib import SequenceMatcher

FILLER = {"and", "so", "yeah", "well", "um", "uh", "like", "okay"}
NEGATION = {"not", "no", "never", "none", "nobody", "nothing", "neither", "nor", "cannot", "without"}
STOP = re.compile(r"""[.?!。！？…]["'”’」)\]]*$""")
NEAR_S = 2.5            # how far a word can sit from its line's own times
LATE_S = 1.0            # a line's times are off by less than this, so a word further outside it belongs to another line
MATCH, SWAP, ODD, GAP = 4, -2, -3, -2   # whole numbers, so equal scores compare exactly; ODD swaps a filler for a real word
# scripts written without spaces between words: Thai, Lao, Myanmar, Khmer, kana, Han
UNSPACED = ((0x0e00, 0x0eff), (0x1000, 0x109f), (0x1780, 0x17ff), (0x3040, 0x30ff), (0x3400, 0x4dbf), (0x4e00, 0x9fff),
            (0xf900, 0xfaff), (0x20000, 0x3ffff))


def unspaced(char: str) -> bool:
    return any(a <= ord(char) <= b for a, b in UNSPACED)


def tokens(text: str) -> list[str]:
    """Words to compare, one character each in scripts without spaces. "we'll" stays apart from "well"."""
    out, word = [], ""
    for c in unicodedata.normalize("NFKC", text).casefold().replace("’", "'") + " ":
        mark = unicodedata.category(c)[0] == "M"
        if mark and not word and out:
            out[-1] += c
        elif (c.isalnum() or mark or c == "'") and not unspaced(c):
            word += c
        else:
            out += [word.strip("'")] if word.strip("'") else []
            word = ""
            if c.isalnum():
                out.append(c)
    out = [re.sub(r"^(\d+)(st|nd|rd|th)$", r"\1", w) for w in out]
    return ["okay" if w == "ok" else w for w in out]


def negative(token: str) -> bool:
    return token in NEGATION or token.endswith("n't")


class Unit:
    """One word, or the same word said several times in a row; ``at`` and ``stop`` have one entry per copy."""
    __slots__ = ("token", "at", "stop", "s", "e")

    def __init__(self, token, at, stop, s, e):
        self.token, self.at, self.stop, self.s, self.e = token, [at], [stop], s, e


def units(rows: list[dict], key: str, start: float, end: float, halves: dict[str, tuple] = {}) -> list[Unit]:
    """The words of the rows between two times. ``halves`` says which words to read as two."""
    out: list[Unit] = []
    for n, row in enumerate(rows):
        if row["e"] < start or row["s"] > end:
            continue
        for part in row[key].split():
            found = [half for token in tokens(part) for half in halves.get(token, (token,))]
            for k, token in enumerate(found):
                stop = k == len(found) - 1 and bool(STOP.search(part))
                if out and out[-1].token == token:
                    out[-1].at.append(n)
                    out[-1].stop.append(stop)
                    out[-1].e = max(out[-1].e, row["e"])
                else:
                    out.append(Unit(token, n, stop, row["s"], row["e"]))
    return out


def _halves(ours: list[Unit], theirs: list[Unit]) -> dict[str, tuple]:
    """Words of ours that they write as two: "JupyterBook" and "Jupyter Book"."""
    known, own = {u.token for u in theirs}, {u.token for u in ours}
    return {a.token + b.token: (a.token, b.token) for a, b in zip(theirs, theirs[1:])
            if a.token + b.token in own - known and not negative(a.token) and not negative(b.token)}


def _pair(a: str, b: str) -> int:
    return MATCH if a == b else ODD if (a in FILLER) != (b in FILLER) else SWAP


def alike(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b).ratio() >= .5


class Lineup:
    """Every best line-up of the transcript lines (``said``) and the timed words (``heard``) between two times."""

    def __init__(self, lines: list[dict], words: list[dict], start: float, end: float):
        self.words = words
        said, heard = units(lines, "text", start, end), units(words, "w", start, end)
        self.said = units(lines, "text", start, end, _halves(said, heard))
        self.heard = units(words, "w", start, end, _halves(heard, said))
        n, m = len(self.said), len(self.heard)
        self.pairs = [[_pair(a.token, b.token) if a.s - NEAR_S <= (b.s + b.e) / 2 <= a.e + NEAR_S else None
                       for b in self.heard] for a in self.said]
        # best score of any line-up of the first i and j words, and of the rest; leftovers at the window's ends are free
        self.before = [[0] * (m + 1) for _ in range(n + 1)]
        for i in range(1, n + 1):
            up, row, pairs, side = self.before[i - 1], self.before[i], self.pairs[i - 1], GAP if i < n else 0
            for j in range(1, m + 1):
                best = max(up[j] + (GAP if j < m else 0), row[j - 1] + side)
                if pairs[j - 1] is not None:
                    best = max(best, up[j - 1] + pairs[j - 1])
                row[j] = best
        self.after = [[0] * (m + 1) for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            down, row, pairs, side = self.after[i + 1], self.after[i], self.pairs[i], GAP if i else 0
            for j in range(m - 1, -1, -1):
                best = max(down[j] + (GAP if j else 0), row[j + 1] + side)
                if pairs[j] is not None:
                    best = max(best, down[j + 1] + pairs[j])
                row[j] = best
        self.best = self.before[n][m]

    def partner(self, i: int) -> int | None:
        """The one heard word that said word ``i`` meets in every best line-up; None when there is no such word."""
        m, found = len(self.heard), None
        before, after = self.before[i], self.after[i + 1]
        for j in range(m + 1):
            if before[j] + (GAP if 0 < j < m else 0) + after[j] == self.best:       # a best line-up leaves it unheard
                return None
            if j < m and self.pairs[i][j] is not None and before[j] + self.pairs[i][j] + after[j + 1] == self.best:
                if found is not None:
                    return None
                found = j
        return found

    def _same(self, i: int, j: int) -> bool:
        """Both passes have this word here, as often as each other."""
        said, heard = self.said, self.heard
        return (0 <= i < len(said) and 0 <= j < len(heard) and said[i].token == heard[j].token
                and len(said[i].at) == len(heard[j].at) and self.partner(i) == j)

    def _misheard(self, i: int, j: int, step: int) -> bool:
        """The passes spell the word here differently, but it is one word: it was heard inside its own line's time and
        the word beyond it is the same in both."""
        said, heard = self.said, self.heard
        if not (0 <= i < len(said) and 0 <= j < len(heard) and len(said[i].at) == len(heard[j].at) == 1
                and self.partner(i) == j and said[i].s - .15 <= (heard[j].s + heard[j].e) / 2 <= said[i].e + .15):
            return False
        i, j = i + step, j + step
        while 0 <= j < len(heard) and heard[j].token in FILLER and not self._same(i, j):
            j += step
        return self._same(i, j)

    def meets(self, j: int) -> int | None:
        """The said word that heard word ``j`` meets in every best line-up."""
        return next((i for i in range(len(self.said)) if self.partner(i) == j), None)

    def _respelled(self, i: int, j: int, step: int) -> bool:
        """The passes spell the edge word itself differently ("human", "humanity"), but it is one word: it looks alike, was
        heard inside its own line's time, and both sides of it agree. Up to two words before it may be spelled differently
        too ("Brunel Bub", "Burnell Bubb")."""
        said, heard, pair = self.said, self.heard, self.said[i].token + self.heard[j].token
        if any(c.isdigit() for c in pair) or not alike(said[i].token, heard[j].token):
            return False                                # "13" and "30" look alike and are not
        if not (self._same(i + step, j + step) or self._stops(i, j, step)):
            return False
        for n in range(3):
            a, b = i - n * step, j - n * step
            if n and self._same(a, b):
                return True
            if not (0 <= a < len(said) and 0 <= b < len(heard) and len(said[a].at) == len(heard[b].at) == 1
                    and self.partner(a) == b and not {said[a].token, heard[b].token} & FILLER
                    and not negative(said[a].token) and not negative(heard[b].token)
                    and said[a].s - .15 <= (heard[b].s + heard[b].e) / 2 <= said[a].e + .15):
                return False
        return False

    def doubtful(self, i: int, j: int, step: int) -> bool:
        """The word just inside the edge has no partner and is spelled like the edge word. That one may be the edge word, and
        this one the first word of the next line."""
        said, heard, a, b = self.said, self.heard, i - step, j - step
        return (0 <= b < len(heard) and self.meets(b) is None and alike(said[i].token, heard[b].token)
                or 0 <= a < len(said) and self.partner(a) is None and alike(said[a].token, heard[j].token))

    def _stops(self, i: int, j: int, step: int) -> bool:
        """Both passes have the end of a sentence just outside these words."""
        if step > 0:
            return self.said[i].stop[-1] and self.heard[j].stop[-1]
        return i > 0 and j > 0 and self.said[i - 1].stop[-1] and self.heard[j - 1].stop[-1]

    def _added(self, i: int, j: int, step: int) -> int:
        """How many words, one or two, only the word pass has at this edge of the sentence: "sometimes. But one night" where
        the transcript has "Sometimes. One night". Both agree where the sentence before or after begins, so they are ours."""
        for n in (1, 2):
            beyond = j + (n + 1) * step
            if not 0 <= beyond < len(self.heard) or self.meets(j + n * step) is not None:
                return 0
            if self._same(i + step, beyond):
                between = range(j, j + n) if step > 0 else range(j - n, j)       # no other sentence ends in between
                return n if self._stops(i, j + n * step, step) and not any(heard.stop[-1] for heard in map(
                    self.heard.__getitem__, between)) else 0
        return 0

    def edge(self, i: int, copies: int, step: int) -> tuple[int, float] | None:
        """(index of the picked edge word, how much quiet is known beside it), or None if the passes differ.

        ``step`` points out of the clip: -1 at its start, 1 at its end. ``copies`` is how many of a repeated word's copies
        are on the picked side. The quiet is what the transcript allows; the caller also stops at the next timed word."""
        said, heard, j = self.said, self.heard, self.partner(i)
        if j is None or not (said[i].token == heard[j].token or self._respelled(i, j, step)):
            return None
        if self.doubtful(i, j, step):
            return None
        there, got, mine = len(said[i].at), len(heard[j].at), heard[j].at
        if copies < there and got < there:              # "You know, I... | I really" heard with one "I": it is ours only
            at = mine[0]                                # when it runs straight into our next word, with no room for another
            inner = at - step
            if (there, got, copies) != (2, 1, 1) or not 0 <= inner < len(self.words) or not self._same(i - step, j - step):
                return None
            if step < 0 and heard[j].stop[0]:           # it was heard as the end of the line before
                return None
            a, b = sorted((at, inner))
            return (at, 0.) if self.words[b]["s"] - self.words[a]["e"] <= .05 else None
        if got < there or (got > there and (negative(said[i].token) or any(heard[j].stop[:-1]))):
            return None                                 # not all heard, or one extra that ends another sentence
        if copies < got and not (copies == there and self._stops(i, j, step)):    # the edge falls between two copies
            ours, inner = got - copies if step < 0 else copies - 1, (i - step, j - step)
            if got > there and (not self._same(*inner) or self._stops(*inner, step)):
                return None                             # the extra one may be another word of ours, heard wrong
            return (mine[ours], math.inf) if mine[ours] != mine[ours + step] else None
        added = self._added(i, j, step) if not self._stops(i, j, step) else 0
        for unit in range(j + added * step, j - step, -step):                     # no filler first in a clip
            if step > 0 or unit == j or heard[unit].token not in FILLER:
                break
        at, n = heard[unit].at[0 if step < 0 else -1], unit + step
        if 0 <= n < len(heard) and at in heard[n].at:   # one timed word holds the end of one line and the start of another
            return None
        known = self.quiet(i, at, step)
        if known < math.inf and self.words[at]["e"] - self.words[at]["s"] > LATE_S:
            return None                                 # the word beside it was not heard, and this one is long enough to hold it
        return (at, known) if added or self._outside(i, j, at, step) else None

    def quiet(self, i: int, at: int, step: int) -> float:
        """How far the transcript knows of no other word. One that was not heard could be anywhere near its line's time."""
        a, word = i + step, self.words[at]
        if not 0 <= a < len(self.said):
            return math.inf
        b = self.partner(a)
        if b is not None and len(self.heard[b].at) >= len(self.said[a].at):
            return math.inf
        return max(0., (self.said[a].s - word["e"] if step > 0 else word["s"] - self.said[a].e) - LATE_S)

    def _outside(self, i: int, j: int, at: int, step: int) -> bool:
        """Whether the two passes agree on what lies just outside an edge."""
        said, heard, word, a, b = self.said, self.heard, self.words[at], i + step, j + step
        if self._same(a, b) or self._stops(i, j, step):
            return True
        while 0 <= a < len(said) and said[a].token in FILLER:
            a += step
        while 0 <= b < len(heard) and heard[b].token in FILLER:
            b += step
        if self._same(a, b) or self._misheard(a, b, step):
            return True
        known, there = 0 <= a < len(said), 0 <= b < len(heard)
        if step < 0:
            near = (known and said[a].e > word["s"] - NEAR_S, there and heard[b].e > word["s"] - NEAR_S)
            apart = there and heard[b].e < said[i].s - LATE_S
        else:
            near = (known and said[a].s < word["e"] + NEAR_S, there and heard[b].s < word["e"] + NEAR_S)
            apart = there and heard[b].s > said[i].e + LATE_S
        # only the word pass has the next word, and it is too far from our line to be part of it
        return not any(near) or (apart and self.meets(b) is None and (not known or self.partner(a) is not None))
