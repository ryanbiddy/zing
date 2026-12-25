"""Line up a transcript with the word-timing pass, and say which edges both agree on.

The transcript a clip is picked from has rough times. The word pass has exact times and slightly different words. An edge
is good only when every best way of lining the two texts up puts it on the same heard word and agrees on what lies just
outside. Anything else is refused; nothing here guesses.
"""
from __future__ import annotations

import re
import unicodedata

FILLER = {"and", "so", "yeah", "well", "um", "uh", "like", "okay"}
NEGATION = {"not", "no", "never", "none", "nobody", "nothing", "neither", "nor", "cannot", "without"}
STOP = re.compile(r"""[.?!。！？…]["'”’」)\]]*$""")
NEAR_S = 2.5            # how far a word can sit from its line's own times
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


def units(rows: list[dict], key: str, start: float, end: float) -> list[Unit]:
    out: list[Unit] = []
    for n, row in enumerate(rows):
        if row["e"] < start or row["s"] > end:
            continue
        for part in row[key].split():
            found = tokens(part)
            for k, token in enumerate(found):
                stop = k == len(found) - 1 and bool(STOP.search(part))
                if out and out[-1].token == token:
                    out[-1].at.append(n)
                    out[-1].stop.append(stop)
                    out[-1].e = max(out[-1].e, row["e"])
                else:
                    out.append(Unit(token, n, stop, row["s"], row["e"]))
    return out


def _pair(a: str, b: str) -> int:
    return MATCH if a == b else ODD if (a in FILLER) != (b in FILLER) else SWAP


class Lineup:
    """Every best line-up of the transcript lines (``said``) and the timed words (``heard``) between two times."""

    def __init__(self, lines: list[dict], words: list[dict], start: float, end: float):
        self.words = words
        self.said, self.heard = units(lines, "text", start, end), units(words, "w", start, end)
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

    def edge(self, i: int, copies: int, step: int) -> tuple[int, bool] | None:
        """(index of the picked edge word, whether the gap outside it is known to be empty), or None if the passes differ.

        ``step`` points out of the clip: -1 at its start, 1 at its end. ``copies`` is how many of a repeated word's copies
        are on the picked side."""
        said, heard, j = self.said, self.heard, self.partner(i)
        if j is None or said[i].token != heard[j].token:
            return None
        there, got = len(said[i].at), len(heard[j].at)
        if copies < there and got == there:             # the edge falls between two copies, and both were heard
            ours = len(heard[j].at) - copies if step < 0 else copies - 1
            return (heard[j].at[ours], True) if heard[j].at[ours] != heard[j].at[ours + step] else None
        if copies < there or got < there:               # "You know, I... | I really" heard with one "I": it is ours only
            at = heard[j].at[0]                         # when it runs straight into our next word, with no room for another
            inner = at - step
            if (there, got, copies) != (2, 1, 1) or not 0 <= inner < len(self.words):
                return None
            if step < 0 and heard[j].stop[0]:           # it was heard as the end of the line before
                return None
            a, b = sorted((at, inner))
            return (at, False) if self.words[b]["s"] - self.words[a]["e"] <= .05 else None
        if got > there:                                 # one copy more was heard, and nothing says whose it is
            return None
        at, n = heard[j].at[0 if step < 0 else -1], j + step
        if 0 <= n < len(heard) and at in heard[n].at:   # one timed word holds the end of one line and the start of another
            return None
        a, b = i + step, n
        if self._same(a, b) and said[a].token not in FILLER:
            return at, True
        while 0 <= a < len(said) and said[a].token in FILLER:
            a += step
        while 0 <= b < len(heard) and heard[b].token in FILLER:
            b += step
        if self._same(a, b) or self._misheard(a, b, step):
            return at, all(self._same(k, k - i + j) for k in range(i + step, a, step))      # an unheard filler sits there
        word = self.words[at]
        if step < 0:
            near = (a >= 0 and said[a].e > word["s"] - NEAR_S, b >= 0 and heard[b].e > word["s"] - NEAR_S)
            stops = (any(u.stop[-1] for u in said[max(a, 0):i]), any(u.stop[-1] for u in heard[max(b, 0):j]))
        else:
            near = (a < len(said) and said[a].s < word["e"] + NEAR_S, b < len(heard) and heard[b].s < word["e"] + NEAR_S)
            stops = (said[i].stop[-1], heard[j].stop[-1])
        return (at, not any(near)) if all(stops) or not any(near) else None
