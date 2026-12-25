"""Import time-coded interpretations without rewriting measured evidence."""

from __future__ import annotations

import hashlib
import json
import re

from . import evidence, frames, library, moments

TAG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _text(value, label, length=600):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= length:
        raise ValueError(f"{label} needs 1 to {length} characters.")
    return " ".join(value.split())


def _note(film, value, *, status="director"):
    if not isinstance(value, dict):
        raise ValueError("Each director note must be an object.")
    extra = value.keys() - {"kind", "title", "what", "why", "adapt", "start", "end",
                            "at", "tags", "beats", "basis"}
    if status == "director":
        extra.discard("from_draft")
    if extra:
        raise ValueError("Unknown note fields: " + ", ".join(sorted(extra)))
    kind, basis = value.get("kind"), value.get("basis", "picture")
    if kind not in moments.KINDS:
        raise ValueError("Choose a kind from " + ", ".join(moments.KINDS))
    if basis not in ("picture", "sound", "words", "picture+sound"):
        raise ValueError("Use picture, sound, words or picture+sound for the evidence basis.")
    start = evidence.number(value.get("start"), "start", maximum=film["duration"])
    end = evidence.number(value.get("end"), "end", maximum=film["duration"])
    if end - start < .001 - 1e-9:
        raise ValueError("A note needs a positive time range of at least 1 ms.")
    point = evidence.number(value.get("at", (start + end) / 2), "at", minimum=start, maximum=end)
    if point >= end:
        raise ValueError("The featured instant must precede the end of the note.")
    tags = value.get("tags")
    if (not isinstance(tags, list) or not 1 <= len(tags) <= 10 or
            any(not isinstance(t, str) or len(t) > 55 or not TAG.fullmatch(t) for t in tags)):
        raise ValueError("Supply 1 to 10 lowercase technique tags like 'match-cut'.")
    if basis == "words":
        if not moments.excerpt(film["speech"], start, end):
            raise ValueError("No timed dialogue supports this note.")
        if kind in ("camera", "design", "sound", "transition"):
            raise ValueError("Dialogue alone cannot verify a visual or audio technique.")
    if "sound" in basis or kind == "sound":
        if "sound" not in basis or not film.get("has_audio"):
            raise ValueError("Sound notes require a movie with an audio track and a sound basis.")
    if "picture" in basis and frames.nearest(film["frames"], start, end) is None:
        raise ValueError("No sampled picture in that interval. Widen the range or use a dialogue basis.")
    if kind == "transition" and not film["movie"]:
        raise ValueError("A transition needs moving footage.")
    if ("tweet-screenshot" in tags or kind in ("camera", "design")) and "picture" not in basis:
        raise ValueError("A visual claim requires picture evidence.")
    beats = value.get("beats", [])
    if not isinstance(beats, list) or len(beats) > 12 or (kind == "joke" and len(beats) < 2):
        raise ValueError("Use up to 12 beats. A joke needs at least a setup and a payoff.")
    sequence = []
    for beat in beats:
        if not isinstance(beat, dict) or set(beat) != {"at", "text"}:
            raise ValueError("Each beat needs at and text.")
        at = evidence.number(beat["at"], "Beat time", minimum=start, maximum=end)
        # A visual pun in a single saved still has a reading order, but no
        # elapsed screen time. Do not invent a second timestamp for it.
        simultaneous = (not film["movie"] and kind == "joke" and basis == "picture"
                        and at in film["frames"] and sequence and at == sequence[-1]["at"])
        if at >= end or (sequence and at <= sequence[-1]["at"] and not simultaneous):
            raise ValueError("Order the beats by time inside the note.")
        sequence.append({"at": at, "text": _text(beat["text"], "Beat", 250)})
    item = moments.moment(film, kind, start, end, _text(value.get("title"), "title", 120),
                          _text(value.get("what"), "what"), why=_text(value.get("why"), "why"),
                          adapt=_text(value.get("adapt"), "adapt"), tags=list(dict.fromkeys(tags)),
                          status=status, at=point, beats=sequence)
    if "from_draft" in value:
        if value["from_draft"] not in film.get("_draft_ids", []):
            raise ValueError("Choose a draft from this film. Reload to check the current suggestions.")
        item["from_draft"] = value["from_draft"]
    return dict(item, basis=basis, at=point)


def pending(drafts, review):
    """One decision closes one suggestion, even if other notes overlap it."""
    closed = set(review.get("dismiss", []))
    # Plain answers (including an unmodified draft.json) and old exports
    # have no provenance. Only identical readings are safe to match.
    def reading(note):
        return {k: v for k, v in note.items() if k not in ("id", "status")}
    legacy = []
    for note in review.get("moments", []):
        if "from_draft" in note:
            closed.add(note["from_draft"])
        else:
            legacy.append(reading(note))
    return [d for d in drafts if d["id"] not in closed and reading(d) not in legacy]


def validate(film, answer, *, status="director"):
    if not isinstance(answer, dict) or answer.get("sha256") != film["sha256"]:
        raise ValueError("Wrong source revision. Read the current packet before reviewing.")
    if answer.keys() - {"sha256", "moments", "summary", "dismiss"}:
        raise ValueError("Use only sha256, summary, moments and dismiss at the top level.")
    raw = answer.get("moments")
    if not isinstance(raw, list) or len(raw) > 120 or not raw and not answer.get("dismiss"):
        raise ValueError("Supply up to 120 director notes or dismiss a suggestion.")
    notes = [_note(film, row, status=status) for row in raw]
    if len({m["id"] for m in notes}) != len(notes):
        raise ValueError("Duplicate director note. Combine the techniques in its tags.")
    dismiss = answer.get("dismiss", [])
    candidates = {m["id"] for m in film["observed"] if m["status"] == "candidate"}
    if status == "director":
        candidates.update(film.get("_draft_ids", []))
    if not isinstance(dismiss, list) or any(not isinstance(i, str) or i not in candidates for i in dismiss):
        raise ValueError("Only existing candidate or draft IDs may be dismissed.")
    return {"sha256": film["sha256"], "summary": _text(answer.get("summary"), "Summary", 1000) if notes else "",
            "moments": notes, "dismiss": list(dict.fromkeys(dismiss))}


def revision(record):
    data = json.dumps(record, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _link(old, note):
    note["id"] = old["id"]
    if "from_draft" in old:
        note.setdefault("from_draft", old["from_draft"])


def _keep_links(previous, notes):
    """Preserve links and votes for unambiguous wording or timing corrections."""
    assigned = {n["id"] for n in notes}
    for note in notes:
        same = [m for m in previous if m["kind"] == note["kind"] and m["tags"] == note["tags"]
                and m["what"] == note["what"] and m["start"] < note["end"] and m["end"] > note["start"]]
        if len(same) == 1 and same[0]["id"] not in assigned:
            _link(same[0], note)
            assigned.add(note["id"])


def _amend(film, answer, append):
    """Apply explicit edits to the exact review the player opened."""
    prior = film["director"]
    updates = []
    if isinstance(answer, dict) and "base" in answer:
        answer = dict(answer)
        if answer.pop("base") != revision(prior):
            raise ValueError("This review changed. Reload the film and check the current notes.")
        updates = answer.pop("replaces", None)
        if not isinstance(updates, list):
            raise ValueError("Expected replacement IDs from the player.")
    added = validate(film, answer)
    previous = prior.get("moments", [])
    if not append:
        if updates:
            raise ValueError("Use --append for changes from the player.")
        _keep_links(previous, added["moments"])
        return added
    notes = {m["id"]: m for m in previous}
    if updates and len(updates) != len(added["moments"]):
        raise ValueError("One replacement ID is required per note.")
    replaced = set()
    for i, m in enumerate(added["moments"]):
        old = updates[i] if updates else None
        if old is not None:
            if not isinstance(old, str) or old not in notes or old in replaced:
                raise ValueError("Choose a current note to correct, once per export.")
            replaced.add(old)
            if m["id"] in notes and m["id"] != old:
                raise ValueError("That note already exists in this film.")
            _link(notes[old], m)
        elif m["id"] in notes and m != notes[m["id"]]:
            raise ValueError("This note already exists. Edit the existing note or choose a different title.")
        notes[m["id"]] = m
    if len(notes) > 120:
        raise ValueError("A film can have up to 120 director notes.")
    added["summary"] = prior.get("summary") or added["summary"]
    added["moments"] = list(notes.values())
    added["dismiss"] = list(dict.fromkeys([*prior.get("dismiss", []), *added["dismiss"]]))
    return added


def review(film_id, answer, *, replace=False, append=False):
    if append and replace:
        raise ValueError("Choose append or replace.")
    with library.lock():
        film = library.load(film_id)
        record = _amend(film, answer, append)
        path = library.film_dir(film_id) / "director.json"
        if record == film["director"]:
            return film
        if film["director"]:
            if not (replace or append):
                raise ValueError("This film already has notes. Use --replace to archive and replace them.")
            revision = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            archive = path.with_name(f"director-{revision}.json")
            if not archive.exists():
                evidence.save(archive, film["director"])
        evidence.save(path, record)
        return library.load(film_id)
