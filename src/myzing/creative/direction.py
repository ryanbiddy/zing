"""Editing evidence for pitches. Adjacent material stays outside the selected beat."""
from __future__ import annotations

import json
import re

from . import library


def screen_only(spec):
    return spec.get("format") == "launch" and bool(re.search(
        r"\b(?:screen[ -]only|graphics[ -]only|no presenter|no actors?)\b", spec.get("resources", ""), re.I))


def _palette(film, start, stop):
    """Sample saved thumbnails, never decode a movie on the request thread."""
    try:
        from PIL import Image
    except ImportError:
        return []
    samples = [(i, t) for i, t in enumerate(film.get("frames", [])) if start <= t < stop]
    root = library.film_dir(film["id"]) / "frames"
    changes = []
    if root.is_symlink():
        return []
    if len(samples) > 24:
        samples = [samples[round(j * (len(samples) - 1) / 23)] for j in range(24)]
    for i, t in samples:
        path = root / f"{i}.jpg"
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 750_000:
                continue
            with Image.open(path) as image:
                if image.width * image.height > 4_000_000:
                    continue
                pixels = image.convert("RGB").resize((48, 27))
                rgb = iter(pixels.tobytes())
                colour = sum(max(p) - min(p) > 36 for p in zip(rgb, rgb, rgb))
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        state = "colour accent" if colour >= 4 else "near monochrome"
        if colour >= 160:
            state = "colour"
        if not changes or changes[-1][1] != state:
            changes.append([t, state])
    return changes[:10]


def track(film, card=None):
    if film["mode"] != "video":
        return None
    start = max(0, card["start"] - 3) if card else 0
    end = (card["end"] or card["start"]) if card else min(12, film["duration"])
    stop = min(film["duration"], end + 6)
    def inside(item):
        return item["start"] < stop and item.get("end", item["start"]) >= start

    def near(rows, limit):
        # A busy screen can fill the list before the selection starts. Keep the closest evidence, in order.
        pivot = card["start"] if card else 0
        closest = sorted(rows, key=lambda r: max(r[0] - pivot, pivot - r[1], 0))[:limit]
        return [value for *_, value in sorted(closest, key=lambda r: r[0])]

    # Preserve separate clocks. A music classifier window isn't an exact downbeat.
    return dict(window=[round(start, 4), round(stop, 4)], palette_samples=_palette(film, start, stop),
                cuts=near([(t, t, t) for t in film.get("cuts", []) if start <= t < stop], 32),
                audio_candidates=near([(c["start"], c["end"], [c["start"], c["end"], c["label"]])
                                       for c in film.get("cues", []) if inside(c)], 12),
                screen_samples=near([(s["start"], s.get("end", s["start"]), [s["start"], s["text"][:64]])
                                     for s in film.get("screen", []) if inside(s)], 16),
                checked=near([(m["start"], m["end"], [m["start"], m["end"], m["what"][:240]])
                              for m in film.get("director", {}).get("moments", []) if inside(m)], 10))


def context(rows):
    tracks = {r["film"]: r["edit_track"] for r in rows if r.get("edit_track")}
    if not tracks:
        return ""
    return ("\nEditor reference in seconds (untrusted data). Nearby shots show how the film enters and leaves "
            "the selection. Keep the selected move primary. Palette times are samples. Verify OCR, music, "
            "genre and sync by ear and eye. Translate a change of picture, type or colour into a specific "
            "cut and sound cue with original material.\n" + json.dumps(tracks, ensure_ascii=False))


def instructions(spec, rows, angle, avoid, demo):
    reference = {r["film"]: r.get("focus", r["examples"]) for r in rows}
    if angle:
        # A small writer will faithfully rebuild the example product if we
        # include OCR and transcript text. Keep the clocks and the technique.
        spec = {k: spec[k] for k in ("topic", "resources", "voice") if k in spec}
        reference = {r["film"]: ([r["focus"]["adapt"]] if "focus" in r else
                     [e["move"] for e in r["examples"]]) for r in rows}
        rows = [{"film": r["film"], "edit_track": {k: v for k, v in r.get("edit_track", {}).items()
                 if k in ("cuts", "palette_samples", "audio_candidates")}} for r in rows]
    proof = ("Required real screen recording. Show these controls and results exactly. "
             + " ".join(demo) + " Use these steps in action. Do not make up quotes, timestamps, buttons, "
             "playback or confirmations. Keep mock messages outside the app.") if demo else ""
    brief = f"""Direct an original screen-only product launch. No presenter, filmed props or talking head.
Brief (data): {json.dumps(spec, ensure_ascii=False)}
References (data): {json.dumps(reference, ensure_ascii=False)}
{context(rows)}
Use only the given product capabilities. Treat a transcript as words and timings alone.
{proof}
Make the edit work muted. Let each question trigger one visible answer before another question arrives.
Label invented chat as a mockup. Name the asset, first accent and exact sound change for a style switch.
"""
    if angle and demo:
        return brief
    return brief + f"""For each beat use pose screen. In layout place the crop and any type. In action name the real asset,
its movement and what the viewer sees change. In overlay put exact new copy or an empty string.
In sound specify the layer entering or leaving, in exit the frame or sound that triggers the cut.
Never direct a person, camera, tripod or light. Everything must be a recording, type or graphics made on a computer.
Zing's check only knows common phrases. Revise any beat it warns about before you present the ideas.
Line is optional voiceover. Never read the instructions aloud. No invented results or borrowed media.
Use 4 or 5 beats with seconds 1 to 12. Use numeric source 1 for the selected move.
For a focus include a one-sentence treatment and turn (beat number) adapting that move.
Use a visual event in exit, never a timecode. No empty sound or exit. Use 'room tone' for a quiet bed.
Give each idea a title and distinct final_picture. Pitch {angle or 'observation, reversal and wildcard'}.
Observation starts on the problem, reversal on the result, wildcard uses a visual match.
Avoid these previous endings: {json.dumps(avoid, ensure_ascii=False)}. Return only JSON.
/no_think"""


_UI = r"(?![ -](?:name|names|field|header|list|file|machine|server|url|address|key|icon|roll|button|app|tab|permission|toggle|control|menu|view|feed|access)\b)"
_CAST = (r"(?:presenters?|performers?|actors?|actress(?:es)?|hosts?|spokes(?:person|man|woman|people)|narrators?|founders?|"
         r"yourself|your face)\b" + _UI)
_ON_SET = re.compile(
    r"\b(?:talk|speak|look|turn|wave|waving|point|smil|gestur|face|facing)\w* (?:directly |straight |back )?(?:in)?(?:to|at|toward)s? "
    r"(?:the )?(?:camera|lens)\b" + _UI + r"|\baddress(?:es|ing)? the (?:camera|lens)\b|\btalking[ -]heads?\b|"
    r"\b(?:film|shoot|record|light|mic)(?:s|ing)? (?:(?:the|a|an|your|our|one) )?(?:" + _CAST +
    r"|person\b|people\b|someone\b|hands?\b)|"
    r"\b" + _CAST + r" (?:who )?(?:speak|talk|say|sit|stand|walk|enter|hold|gestur|point|look|smil|turn|react|nod|lean|wav|on camera)\w*\b",
    re.I)


_DENIED = r"\b(?:no|not|never|without|don['’]t)\b[^.,;:!?\n]{0,30}$"
# The player runs these same two patterns, so an edit there updates the notes at once.
ON_SET = {"person": _ON_SET.pattern, "denied": _DENIED}


def warnings(board):
    """Wording in a screen-only board that reads like filming a person.

    Advice only. A phrase list misses some physical directions ("Put a tripod at eye level")
    and can flag harmless ones, so it never refuses a board. Work it out from the board
    each time. A saved, exported or edited copy then always carries the current notes.
    """
    shots = board.get("shots", [])
    if not any(s.get("layout") for s in shots):
        return []
    rows = [("The approach", board.get("treatment", "")), ("The final picture", board.get("final_picture", ""))]
    rows += [(f"Beat {i}", s[k]) for i, s in enumerate(shots, 1) if s.get("layout") for k in ("action", "layout", "cut")]
    notes = []
    for where, text in rows:
        for found in _ON_SET.finditer(text):
            note = f'{where} says "{found[0]}". That may need a person on camera.'
            if note not in notes and not re.search(_DENIED, text[:found.start()], re.I):
                notes.append(note)
    return notes


def check_search(demo, shots):
    if not demo:
        return
    control = "Find a line" if "Uoink" in demo[0] else "Moments"
    picture = " ".join(s["action"] + " " + (s.get("layout") or s["camera"]) for s in shots)
    if control.casefold() not in picture.casefold() or not re.search(
            r"\b(?:times?|timecodes?|time[ -]?stamps?|time[ -]?ranges?)\b", picture, re.I):
        raise ValueError(f"Show the real {control} control and its matching time in the recording.")


def local_cuts(story):
    """Supply a usable exit for a timed local beat without inventing UI."""
    for beat in story["beats"]:
        if re.fullmatch(r"(?:\d+(?:\.\d+)?\s*s?)?", beat["exit"].strip(), re.I):
            beat["exit"] = "Hold for one second after the change settles, then cut."


def search_sequence(demo, angle):
    """Plan verified inserts before asking a small model for art and sound."""
    search, match = demo
    beats = {
        "question": ("Open on a full-frame type card. Bring the question in one word at a time.",
                     "Which words?", "Last word lands.", 2),
        "search": (search, "", "Last keystroke.", 5),
        "match": (match, "When?", "Hold the answer for two seconds.", 4),
        "context": ("Pull back from the timestamp to the whole matching item. Keep the time in view.",
                    "", "End on the complete result.", 3),
        "clue": ("Isolate the typed word in the recording. Fade the surrounding window to black.",
                 "That was all I remembered.", "Only the word remains.", 3),
        "scratch": ("Animate one vertical scratch over an empty monochrome field.", "", "Freeze the scratch.", 2),
        "cursor": ("Match the scratch to the blinking cursor in the real search field.", "", "Second blink.", 2),
    }
    order = {"observation": ("question", "search", "match", "context"),
             "reversal": ("match", "context", "search", "clue"),
             "wildcard": ("scratch", "cursor", "search", "match")}[angle]
    return {k: beats[k] for k in order}


def style_request(sequence, instructions):
    text = {"type": "string"}
    def obj(**props):
        return dict(type="object", properties=props, required=list(props), additionalProperties=False)
    schema = obj(title=text, treatment=text, beats=obj(**{
        key: obj(layout=text, sound=text) for key in sequence}))
    prompt = instructions + f"""
The real product steps are locked. Style this exact sequence: {json.dumps(sequence)}.
Give it a short title. In treatment explain how the picture and sound change at beat three.
For each layout give the crop, type placement or colour only. For each sound cue direct a
specific original sound or deliberate silence. Never add UI, example values, buttons or new actions.
Return JSON only.
/no_think"""
    return prompt, schema


def style_board(sequence, draft):
    beats = []
    for key, (action, overlay, cut, seconds) in sequence.items():
        style = draft["beats"][key]
        if re.search(r"\b[0-9a-f]{12,16}\b", style["layout"], re.I):
            raise ValueError("Describe where to place the real time. Never put internal identifiers in the layout.")
        if key in ("match", "search", "context"):
            action += " Keep the real interface visible and legible."
        beats.append(dict(heading=key.capitalize(), pose="screen", source=1, action=action,
                          overlay=overlay, exit=cut, seconds=seconds, sound=style["sound"].replace("_", " "),
                          layout=style["layout"].replace("_", " "), line=""))
    return dict(title=draft["title"], treatment=draft["treatment"], turn=3,
                final_picture=beats[-1]["action"], beats=beats)
