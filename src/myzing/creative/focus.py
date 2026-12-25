"""A selected source clock is independent of the playback lead-in and the new script."""
from __future__ import annotations

import hashlib
import re

from . import evidence, library


def selection(at=None, until=None, moment=None):
    if moment is not None:
        if at is not None or until is not None or not isinstance(moment, str) or not library.MOMENT_ID.fullmatch(moment):
            raise ValueError("Choose one moment ID or a time, not both.")
        return {"moment": moment}
    if at is None:
        if until is not None:
            raise ValueError("Give a start time with the end time.")
        return None
    start = evidence.number(at, "Start")
    if until is None:
        return {"start": start}
    end = evidence.number(until, "End")
    if not start < end <= start + 120:
        raise ValueError("Choose an end after the start, up to two minutes later.")
    return {"start": start, "end": end}


def request(value):
    if (not isinstance(value, dict) or not value or value.keys() - {"moment", "start", "end", "cue"}
            or None in value.values()):
        raise ValueError("Select a moment or specify a start and optional end.")
    result = selection(value.get("start"), value.get("end"), value.get("moment"))
    if "cue" in value:
        if ("end" not in value or not isinstance(value["cue"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", value["cue"])):
            raise ValueError("Select a timed line in the reader.")
        result["cue"] = value["cue"]
    return result


def selected_line(rows, start, end, digest):
    """Two people can speak at the same time. The text checksum identifies the chosen line."""
    return next((r for r in rows if r["start"] == start and r["end"] == end
                 and hashlib.sha256(r["text"].encode()).hexdigest() == digest), None)


def words(value):
    return re.findall(r"\w+", str(value).casefold().replace("’", "").replace("'", ""))


def check_notes(notes, shots):
    """Directing notes stay off the soundtrack and the picture, across beat boundaries."""
    copies = [words(" ".join(s[key] for s in shots)) for key in ("line", "text")]
    for note in notes:
        for field in ("adapt", "why", "observation", "what"):
            text = words(note.get(field) or "")
            width = min(len(text), 7)
            if width < 5:
                continue                     # leave short everyday phrases available to the performer
            spans = {tuple(text[i:i+width]) for i in range(len(text) - width + 1)}
            if any(tuple(copy[i:i+width]) in spans for copy in copies for i in range(len(copy) - width + 1)):
                raise ValueError("A directing note became dialogue or overlay copy. Write new words or leave it empty.")


def _reading(film, start, end, lines, prior, following, cuts):
    """Offer a specific experiment, never infer an unseen performance from words."""
    if not lines:
        if prior and following:
            gap = following["start"] - prior["end"]
            return ("Between lines", f"There's {gap:.2f}s between the surrounding transcript cues. "
                    "That space could give a reaction time to land.",
                    "Try holding on the reaction before the next line. Compare it with a straight cut.")
        if cuts:
            return ("Picture change", "A cut can redirect attention before the next line explains the change.",
                    "End one shot on a gesture. Start the next on its consequence.")
        return ("A visual beat to check", "No transcript cue covers this time. Check the picture or sound before naming the move.",
                "Describe what changes here. Stage that change with something you have on hand.")
    words = lines[0]["text"].strip()
    if "?" in words or "？" in words:
        return ("A question sets up an answer", "A question gives the viewer a moment to predict the reply.",
                "Ask it in your own setting. Let an action answer before anyone speaks.")
    if any(w.casefold() in {"but", "instead", "actually", "except", "until"} for w in
           words.replace(",", " ").strip(".!?").split()):
        return ("A change of plan", "The line gives the listener a reason to revise what they expected.",
                "Show the first plan clearly. Let one small obstacle force a different move.")
    if start <= 2:
        return ("Open in the middle", "An opening line can give the audience a job before they know the backstory.",
                "Begin in the middle of the task. Let the next action supply the missing context.")
    if prior and prior["text"].rstrip().endswith(("?", "？")):
        return ("A reply", "The question before this line sets an expectation for the answer.",
                "Keep the pause before the reply. Try a physical answer and a spoken one.")
    if following and following["start"] - lines[-1]["end"] >= .6:
        return ("Room after a line", f"The next cue starts {following['start'] - lines[-1]['end']:.2f}s later. "
                "That leaves room for the viewer to catch up or anticipate a response.",
                "Hold the frame after your line. Use a change of expression instead of more dialogue.")
    return ("A timed line", f"The selected dialogue spans {lines[-1]['end'] - lines[0]['start']:.2f}s. "
            "Try using that rhythm to set up what the viewer should notice next.",
            "Write a new line at the same pace, then show its effect in one action.")


def describe(film, value, *, opened=None):
    """Resolve from the saved evidence, never from caller-supplied claims or quote text."""
    value = request(value)
    chosen = None
    if "moment" in value:
        chosen = next((m for m in library.entries(film, with_tracks=True) if m["id"] == value["moment"]), None)
        if not chosen:
            raise ValueError("That moment isn't in the first film. Select it again in the library.")
        start, end = chosen["start"], chosen["end"]
    else:
        start, end = value["start"], value.get("end")
    if not 0 <= start < film["duration"] or end is not None and not start < end <= film["duration"]:
        raise ValueError("Choose a moment inside the saved film.")

    def overlaps(row):
        return row["end"] > start and (row["start"] < end if end is not None else row["start"] <= start)

    def inside(t):
        return start <= t < end if end is not None else t == start

    if "cue" in value:
        line = selected_line(film["speech"], start, end, value["cue"])
        if line is None:
            raise ValueError("This line changed. Select it again in the reader.")
        lines = [line]
    elif chosen and chosen["kind"] == "dialogue" and chosen["status"] == "measured":
        # One line was chosen. Someone else can be speaking over it.
        lines = [r for r in film["speech"] if overlaps(r) and r["text"] == chosen["what"]][:1]
    else:
        lines = [r for r in film["speech"] if overlaps(r)]
    prior = max((r for r in film["speech"] if r["end"] <= start), key=lambda r: r["end"], default=None)
    following = next((r for r in film["speech"] if r["start"] >= (end or start) and not overlaps(r)), None)
    cuts = [t for t in film["cuts"] if inside(t)][:8]
    checked = chosen if chosen and chosen["status"] == "director" else None
    if chosen is None:
        # An overlapping note is useful context, but must not move the creator's pin.
        covering = [m for m in film["director"].get("moments", [])
                    if m["start"] <= start < m["end"] and (end is None or end <= m["end"])]
        if covering:
            checked = min(covering, key=lambda m: m["end"] - m["start"])
    if checked:
        title, why, adapt = checked["title"], checked["why"], checked["adapt"]
    else:
        title, why, adapt = _reading(film, start, end, lines, prior, following, cuts)
    frame = next((i for i, t in enumerate(film["frames"]) if inside(t)), None)
    if chosen is not None and chosen.get("frame") is not None and inside(film["frames"][chosen["frame"]]):
        frame = chosen["frame"]
    card = dict(film=film["id"], selection=value, start=start, end=end,
                pick=checked["id"] if checked else film["id"], checked=bool(checked),
                title=title, why=why, adapt=adapt, mode=film["mode"],
                quote=" ".join(r["text"] for r in lines)[:800], frame=frame,
                screen=" ".join(r["text"] for r in film["screen"] if overlaps(r))[:380],
                cuts=cuts, sound=[r["label"] for r in film.get("cues", []) if overlaps(r)][:4])
    if film.get("ref", "").startswith("uoink://item/"):
        card["ref"] = film["ref"]
    if frame is not None:
        card["frame_time"] = film["frames"][frame]
    if checked:
        card["observation"] = checked["what"]
        card["basis"] = checked.get("basis", "")
    elif chosen:
        card["observation"] = chosen["what"]
        card["basis"] = chosen["status"]
    if prior and start - prior["end"] <= 6:
        card["before"] = prior["text"][:190]
    if following and following["start"] - (end or start) <= 6:
        card["after"] = following["text"][:190]
    if (opened and opened["film"] == card["film"] and opened["selection"] == card["selection"]
            and opened != card):
        raise ValueError("This selection changed. Open the moment again from Uoink.")
    return card


def verify(card, shots):
    if not isinstance(card, dict) or not isinstance(card.get("film"), str):
        raise ValueError("Use the original source moment from Zing.")
    saved = describe(library.load(card["film"]), card.get("selection"))
    if saved != card or not any(s["pick"] == saved["pick"] for s in shots):
        raise ValueError("The selected moment changed. Reopen the reference and choose the beat again.")
    return saved
