"""Cut points and text are evidence. Editorial readings are a separate layer."""

from __future__ import annotations

import hashlib
import re
from statistics import median

from .frames import nearest

KINDS = ("opening", "joke", "transition", "proof", "demo", "camera", "sound",
         "design", "story", "ending")
TRACKS = ("dialogue", "screen", "frame")
ALIASES = {
    "opening": ["hook", "open", "opener", "opens", "openings", "starts", "first shot"],
    "joke": ["funny", "jokes", "humor", "humour", "comedy", "punchline", "gag"],
    "transition": ["transitions", "cuts", "changing scenes"],
    "sound": ["audio", "sound design", "music", "sound effects"],
    "proof": ["evidence", "receipts", "social proof"],
    "demo": ["product demo", "walkthrough", "reveal", "demos"],
    "camera": ["framing", "shots", "cinematography", "lighting", "videography"],
    "design": ["typography", "motion graphics", "art direction"],
    "ending": ["cta", "close", "call to action", "end card", "outro", "endings"],
    "tweet-screenshot": ["tweet", "tweets", "tweet screenshot", "tweet screenshots",
                         "twitter", "twitter post", "twitter screenshot", "x post",
                         "x posts", "x screenshot", "x screenshots", "screenshot of a tweet",
                         "twitter screenshots", "screenshots of tweets", "screenshots of x posts"],
    "message": ["text message", "imessage", "messages", "chat screenshot"],
    "pace-change": ["pace", "pace changes", "pacing", "slow down", "slowdown", "rhythm"],
}
# Require actual post furniture *in the same sample*. An email address, a
# spoken tweet or the URL of an X-hosted movie is not an on-screen post.
_HANDLE = re.compile(r"(?<![\w.])@[a-z0-9_]{1,15}\b", re.I)
_POST_TIME = re.compile(r"^[ \t]*(?:[·•-][ \t]*)?\d{1,3}[ \t]*[smhd]\b", re.I)
_MONTH_DAY = (r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\.?[ \t]+"
              r"(?:[1-9]|[12]\d|3[01])\b")
_POST_DATE = re.compile(r"^[ \t]*[·•][ \t]*" + _MONTH_DAY, re.I)
# OCR can lose the first @ on a fast insert. Require the account-like token,
# date separator and calendar date immediately followed by a visible mention.
_DATED_MENTION = re.compile(r"(?<![\w.@])[a-z0-9_]{3,15}[ \t]*[·•][ \t]*" + _MONTH_DAY
                             + r"[ \t]*\n?[ \t]*@[a-z0-9_]{1,15}\b", re.I)
_POST_FOOTER = re.compile(r"\b(?:twitter for (?:iphone|android)|post your reply|"
                          r"\d+:\d+\s*[ap]m\s*[·•-]\s*[\w ,]{3,30}[·•-]\s*[\d.,]+[kmb]?\s*views)\b", re.I)


def _post(text):
    # Relative time must follow the handle on the same line. Expanded posts
    # have a footer instead. Standalone words like "repost" are ordinary prose.
    if _DATED_MENTION.search(text):
        return True
    for match in _HANDLE.finditer(text):
        below = text[match.end():match.end()+400]
        if _POST_TIME.match(below) or _POST_DATE.match(below) or _POST_FOOTER.search(below):
            return True
    return False


def moment(film, kind, start, end, title, what, *, why="", adapt="", tags=(),
           status="measured", at=None, beats=(), content=""):
    start = round(start, 4)
    end = min(film["duration"], round(end, 4))
    idx = nearest(film["frames"], start, end, at)
    key = f"{film['id']}/{status}/{kind}/{start:.4f}/{end:.4f}/{title}" + (f"/{content}" if content else "")
    return dict(id=hashlib.sha256(key.encode()).hexdigest()[:12], kind=kind, start=start,
                end=end, title=title, what=what, why=why, adapt=adapt, tags=list(tags),
                status=status, frame=idx, beats=list(beats))


def excerpt(track, start, end, limit=220):
    text = " ".join(c["text"] for c in track if c["start"] < end and c["end"] > start)
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _cards(film):
    # These are prompts for inspection, never automatic findings about intent.
    seen = {}
    for row in film["screen"]:
        text = row["text"]
        sig = None
        if _post(text):
            sig = ("proof", "Possible X post", "tweet-screenshot",
                   "Check the account, timestamp and reply controls. Keep the surrounding thread in view.")
        elif re.search(r"\b(?:facetime|incoming call|decline.{0,16}accept|who ghosted us)\b", text, re.I):
            sig = ("design", "Call interface", "incoming-call",
                   "Watch what the contact name adds to the line you hear.")
        elif re.search(r"[$£€]\s?[\d,.]+\s?(?:[mkb]\b|mrr|arr)|\d[\d,.]*\s*(?:views|users|downloads|customers)\b", text, re.I):
            sig = ("proof", "Number on screen", "metric",
                   "Check what the number measures and whether the film supplies a source.")
        elif re.search(r"\b(?:get started|join (?:the )?waitlist|try (?:it|for free)|download now|sign up)\b", text, re.I):
            sig = ("ending" if row["start"] > film["duration"] * .7 else "demo",
                   "Action on screen", "call-to-action", "Check which next step the viewer can take.")
        if sig:
            ranges = seen.setdefault(sig, [])
            if ranges and row["start"] - ranges[-1][1] <= .55:
                ranges[-1][1] = row["end"]
            else:
                ranges.append([row["start"], row["end"], text])
    for (kind, title, tag, note), ranges in seen.items():
        for start, end, text in ranges[:12]:
            yield moment(film, kind, max(0, start - .2), min(film["duration"], end + .2),
                         title, text[:300], adapt=note, tags=[tag], status="candidate", at=start)


def _quiet(film):
    curve = film["sound"].get("loudness_curve", [])
    drops = [(min(curve[i-1], curve[i+1]) - v, i) for i, v in enumerate(curve)
             if 0 < i < len(curve) - 1 and v < -25 and i + 1 < film["duration"]]
    for gap, sec in sorted(drops, reverse=True)[:3]:
        if gap >= 9:
            yield moment(film, "sound", sec - .5, sec + 1.5, "A drop in the mix",
                         f"The second at {sec}s is {gap:.1f} dB quieter than both neighbors.",
                         tags=["audio-drop"], adapt="Listen for what replaces the missing sound.")


def cadence(film):
    """Describe the detector's clock. Sparse saved frames do not define shots."""
    if not film["movie"]:
        return {}
    ends = [0, *film["cuts"], film["duration"]]
    lengths = [b - a for a, b in zip(ends, ends[1:])]
    return dict(cuts=len(film["cuts"]), opening_cuts=sum(t < 3 for t in film["cuts"]),
                median_shot=round(median(lengths), 3), longest_shot=round(max(lengths), 3))


def rhythm_changes(film):
    if not film["movie"]:
        return
    edges = [0, *film["cuts"], film["duration"]]
    for i in range(4, len(edges) - 1):
        before = edges[i] - edges[i-4]
        hold = edges[i+1] - edges[i]
        if not 0 < before <= 4 or hold < max(2.5, before):
            continue
        yield moment(film, "transition", edges[i-4], edges[i+1], "Four short shots, then a hold",
                     f"The detector found four shots in {before:.2f}s, then {hold:.2f}s without another cut.",
                     tags=["pace-change"], at=edges[i] + .5,
                     beats=[{"at": round(edges[i], 4), "text": "The longer shot starts here."}],
                     adapt="Check whether the extra time lets you follow a new action or read a result.")


def detect(film):
    duration = film["duration"]
    rows = []
    for kind, a, b in [("opening", 0, min(duration, 3)), ("ending", max(0, duration - 3), duration)]:
        if kind == "ending" and duration <= 3:
            continue
        speech = excerpt(film["speech"], a, b)
        if film["movie"]:
            cuts = [t for t in film["cuts"] if a < t < b]
            detail = f"{len(cuts)} detected cut{'s' if len(cuts) != 1 else ''} in {b - a:.1f}s."
        else:
            n = sum(a <= t < b for t in film["frames"])
            if not speech and not n:
                continue
            detail = f"{n} saved frame{'s' if n != 1 else ''} in this interval."
        title = "First three seconds" if kind == "opening" else "Last three seconds"
        if duration < 3:
            title = "Opening"
        tags = []
        if kind == "opening" and speech and "?" in speech:
            tags.append("spoken-question")
        rows.append(moment(film, kind, a, b, title, detail + (" " + speech if speech else ""),
                           tags=tags, at=a + .35 if kind == "opening" else b - .35))
    rows.extend(_cards(film))
    rows.extend(_quiet(film))
    for t in film["transitions"]:
        kind, start, end = t["kind"], t["start"], t["end"]
        if start < 0 or start >= duration or end < start:
            continue
        tags = [kind.replace("_", "-")]
        detail = f"Detector marked {start:g}–{end:g}s."
        if t["audio_aligned"]:
            tags.append("onset-cut")
            detail += " An audio onset falls near the change."
        rows.append(moment(film, "transition", max(0., start - .55), min(duration, end + .55),
                           kind.replace("_", " ").capitalize(), detail, tags=tags, status="candidate",
                           adapt="Step through the change to confirm the cut and what carries across it."))
    return rows


def tokens(item):
    return {item["kind"], *item["tags"]}


def track_rows(film):
    """Cue-level links for text searches without treating a mention as a creative choice."""
    for kind, key, title in (("dialogue", "speech", "Spoken words"), ("screen", "screen", "Text on screen")):
        for n, row in enumerate(film[key]):
            yield moment(film, kind, row["start"], row["end"], f"{title} · {n+1}", row["text"],
                         content=row["text"])      # a corrected line is a different moment
    if not film["movie"]:
        for n, t in enumerate(film["frames"]):
            yield moment(film, "frame", t, t + .001, f"Saved frame · {n+1}",
                         f"Uoink screenshot at {t:g}s.", at=t)


def normalize(text):
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def query(text):
    term = normalize(text)
    term = re.sub(r"^(?:show me |find )?(?:which |what )?(?:videos|films|launches) (?:use|show|have|using|with|that use) (?:a |an )?", "", term)
    for tag, phrases in ALIASES.items():
        if term in phrases or term == normalize(tag):
            return tag, ""
    return "", term


def matches(film, item, tag, term):
    if tag:
        return tag in tokens(item)
    if not term:
        return True
    if item["kind"] in TRACKS:
        return term in normalize(item["what"])
    haystack = " ".join([film["title"], film["author"], *tokens(item), item["title"],
                         item["what"], item["why"], item["adapt"], *(b["text"] for b in item["beats"])])
    if all(word in normalize(haystack).split() for word in term.split()):
        return True
    return False
