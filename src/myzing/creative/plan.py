"""Translate a shortlist into timing and direction, never into borrowed footage."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re

from myzing.match.process import run_lock
from myzing.project import probe
from myzing.project.api import hash_file
from myzing.schemas import AudioTrack, Clip, EDL

from . import direction, evidence, focus, library, storyboard, taste

FPS = 30


def _identity(plan):
    payload = {k: v for k, v in plan.items() if k != "id"}
    # JSON has one number type. A browser round trip writes e.g. 126.0 as
    # 126. Keep seconds in the same representation as the original plan.
    payload["duration"] = evidence.number(plan.get("duration"), "Plan duration", maximum=600)
    if "focus" in payload:
        # The portable player can write an integral second without its decimal.
        def numbers(value):
            if isinstance(value, dict):
                return {k: numbers(v) for k, v in value.items()}
            if isinstance(value, list):
                return [numbers(v) for v in value]
            return int(value) if isinstance(value, float) and value.is_integer() else value
        payload["focus"] = numbers(payload["focus"])
    shots = []
    for shot in plan["shots"]:
        if not isinstance(shot, dict) or not isinstance(shot.get("reference"), dict):
            raise ValueError("Invalid shot timing or reference.")
        ref = dict(shot["reference"])
        for key in ("start", "end"):
            ref[key] = evidence.number(ref.get(key), "Reference time")
        shots.append(dict(shot, reference=ref))
    payload["shots"] = shots
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False).encode()).hexdigest()[:16]


def _select(rows, picks):
    if picks:
        index = {r["id"]: r for r in rows}
        if len(set(picks)) != len(picks) or len(picks) > 24 or any(i not in index for i in picks):
            raise ValueError("Choose up to 24 distinct director note IDs from this library.")
        return [index[i] for i in picks]
    # Don't pad the plan when a library lacks a kind. A user shortlist always
    # wins. Otherwise reserve one example for each role in the proposed edit.
    kept = [r for r in rows if r["choice"] == "keep"]
    if kept:
        order = ("opening", "story", "camera", "design", "transition", "demo", "joke", "sound", "proof", "ending")
        return sorted(kept, key=lambda r: order.index(r["kind"]))[:24]
    chosen = []
    for role in ("opening", "transition", "demo", "proof", "joke", "ending"):
        match = next((r for r in rows if r["kind"] == role and r["choice"] != "skip"), None)
        if match:
            chosen.append(match)
    if not chosen:
        raise ValueError("Review a film first, or choose a saved director note with --pick.")
    return chosen


def create(product, *, picks=(), seconds=None, metric="hold-3s", directions=(), durations=()):
    product = " ".join(product.split())
    if not product or len(product) > 200:
        raise ValueError("Name your product in 1 to 200 characters.")
    films = library.films()
    learning = taste.Learning(films, metric)
    rows = taste.search(films, learning, status="director")
    items = _select(rows, picks)
    if directions and (len(directions) != len(items) or any(not d.strip() or len(d) > 600 for d in directions)):
        raise ValueError("Provide one short --direction per selected moment.")
    if durations and (len(durations) != len(items) or seconds is not None):
        raise ValueError("Provide one --duration per shot or one --seconds for the whole edit.")
    spans = ([evidence.number(x, "Shot seconds", minimum=.1, maximum=600) for x in durations]
             if durations else [m["end"] - m["start"] for m in items])
    target = evidence.number(sum(spans) if seconds is None else seconds, "seconds", minimum=.1, maximum=600)
    shots = []
    previous, elapsed = 0, 0.
    for i, (m, span) in enumerate(zip(items, spans)):
        elapsed += span
        boundary = round(FPS * target * elapsed / sum(spans))
        if boundary - previous < 3:
            raise ValueError("A shot would be shorter than 3 frames. Choose a longer edit.")
        shots.append(dict(kind=m["kind"], tags=m["tags"], start_frame=previous, end_frame=boundary,
                          direction=directions[i].strip() if directions else m["adapt"], why=m["why"],
                          reference=dict(film=m["film"], title=m["film_title"], author=m["author"],
                                         start=m["start"], end=m["end"], moment=m["id"], url=m["source"])))
        previous = boundary
    plan = dict(version=1, product=product, fps=FPS, duration=previous / FPS, shots=shots)
    return {**plan, "id": _identity(plan)}


def check_plan(plan, *, require_library=True):
    """Technical checks can travel with the crew. Learning needs the actual notes."""
    if (not isinstance(plan, dict) or plan.get("version") != 1 or plan.get("fps") != FPS
            or not isinstance(plan.get("product"), str) or not plan["product"].strip()
            or plan.get("aspect", "16:9") not in ("9:16", "16:9")
            or not isinstance(plan.get("shots"), list) or not 1 <= len(plan["shots"]) <= 24
            or plan.get("id") != _identity(plan)):
        raise ValueError("Use a saved creative plan. Regenerate it if the selections changed.")
    end = 0
    for shot in plan["shots"]:
        if (not isinstance(shot, dict) or type(shot.get("start_frame")) is not int or shot["start_frame"] != end
                or type(shot.get("end_frame")) is not int or shot["end_frame"] < end + 3
                or not isinstance(shot.get("kind"), str) or not isinstance(shot.get("direction"), str)
                or not isinstance(shot.get("reference"), dict)):
            raise ValueError("Invalid shot timing or reference.")
        ref = shot["reference"]
        uncredited = ("staging" in shot and ref.get("moment") == "" and shot.get("tags") == [])
        if ref.get("film") == storyboard.ORIGINAL:
            if not uncredited or ref.get("url") or ref.get("start") != 0 or ref.get("end") != 0:
                raise ValueError("An original scene cannot claim a reference or technique.")
        elif (not isinstance(ref.get("film"), str) or not library.FILM_ID.fullmatch(ref["film"])
              or not isinstance(ref.get("moment"), str)
              or not uncredited and not library.MOMENT_ID.fullmatch(ref["moment"])):
            raise ValueError("Invalid reference in this shoot plan.")
        elif require_library:
            source = library.load(ref.get("film"))
            item = next((m for m in source["director"].get("moments", []) if m["id"] == ref.get("moment")), None)
            if not uncredited and (item is None or item["tags"] != shot.get("tags")):
                raise ValueError("A selected note changed or no longer exists in this library.")
        if "staging" in shot:
            staging = shot["staging"]
            if (not isinstance(staging, dict) or staging.get("pick") != (ref["moment"] or ref["film"])
                    or staging.get("frames") != shot["end_frame"] - end or staging.get("action") != shot["direction"]):
                raise ValueError("The shooting directions do not match this plan.")
        end = shot["end_frame"]
    if any("staging" in s for s in plan["shots"]):
        storyboard.validate(dict(version=1, kind="zing-storyboard", product=plan.get("product"),
                                 format=plan.get("format"), aspect=plan.get("aspect"),
                                 **{k: plan[k] for k in storyboard.STORY if k in plan},
                                 shots=[s.get("staging") for s in plan["shots"]]),
                            {s["reference"]["moment"] or s["reference"]["film"] for s in plan["shots"]})
        if "focus" in plan:
            # make_plan verifies the chosen evidence against the library. The
            # plan ID then binds this snapshot. A later review must not rewrite
            # the shoot or retroactively give an inferred technique credit.
            card = plan["focus"]
            choice = focus.request(card.get("selection"))
            if (not {"start", "end", "film", "why"} <= card.keys() or
                    "start" in choice and (choice["start"] != card["start"] or choice.get("end") != card["end"])):
                raise ValueError("The selected time does not match the shoot.")
            for shot in plan["shots"]:
                ref = shot["reference"]
                if shot["staging"]["pick"] == card["pick"] and (
                        ref["film"] != card["film"] or ref["start"] != card["start"]
                        or ref["end"] != (card["end"] or card["start"]) or shot["why"] != card["why"]):
                    raise ValueError("The selected time or explanation no longer matches the shoot.")
    if end / FPS != plan.get("duration"):
        raise ValueError("Plan length does not match its shots.")


EXPORT_LOCK = ".zing-shoot"
CHECK = "> Check before you make this · "


def notes(plan):
    """What to double-check in a screen-only plan. Never part of its identity."""
    return direction.warnings(dict(plan, shots=[s.get("staging", {}) for s in plan["shots"]]))


def _directions(text):
    """A later Zing can word its notes differently. That must not lock anyone out of a saved shoot."""
    return [line for line in text.splitlines() if line and not line.startswith(CHECK)]


def claim(dest):
    lock = dest / EXPORT_LOCK
    if lock.is_symlink() or (lock / "run.lock").is_symlink():
        raise ValueError("Choose a shoot folder without a redirected lock.")
    return run_lock(dest, folder=EXPORT_LOCK, busy_message="Another shoot is saving here. Choose another folder.")


def write(plan, dest: Path):
    dest = library.export_path(dest)
    with claim(dest):
        return write_claimed(plan, dest)


def write_claimed(plan, dest: Path, *, photos=None):
    """Hold the destination lease across the entire shoot, including example extras."""
    from . import prepare
    target = dest / "plan.json"
    takes = dest / "Takes"
    rehearsal = dest / "rehearse.html"
    if (takes.is_symlink() or takes.resolve() != takes or takes.exists() and not takes.is_dir()
            or rehearsal.is_symlink() or rehearsal.exists() and not rehearsal.is_file()):
        raise ValueError("Choose a fresh shoot folder. Existing work was left in place.")
    if target.exists() and evidence.read(target) != plan:
        raise ValueError("This folder holds a different cut. Choose a new output folder.")
    lines = [f"# {plan['product']}", "",
             f"{len(plan['shots'])} shots over {plan['duration']:.2f} seconds at {FPS} fps.",
             "Film your own takes. Each reference points to a technique in your library." if
             any(s["reference"]["film"] != storyboard.ORIGINAL for s in plan["shots"]) else
             "Film your own takes. The timings and lines are yours to change.", ""]
    if card := plan.get("focus"):
        stamp = f"{card['start']:.3f}s" + (f"–{card['end']:.3f}s" if card["end"] is not None else " pin")
        lines.extend([f"## {card['title']} · {stamp}", "",
                      ("Checked note" if card["checked"] else "Possible reading") + " · " + card["why"], "",
                      "In this version · " + plan["treatment"], ""])
    if final := plan.get("final_picture"):
        lines.extend([f"Final picture · {final}", ""])
    lines.extend(line for note in notes(plan) for line in (CHECK + note, ""))
    take = 0
    for i, s in enumerate(plan["shots"], 1):
        ref = s["reference"]
        if stage := s.get("staging"):
            take += int(not stage["continuous"])
            lines.extend([f"## {i}. {stage['title']} · {s['start_frame']/FPS:.2f}–{s['end_frame']/FPS:.2f}s",
                          "", f"Take {take:02} · {stage['place']} · " +
                          ("Keep rolling" if stage["continuous"] else f"Record {take:02}.mp4"), ""])
            labels = ("Camera", "Action", "Say", "On screen", "Sound", "Exit")
            framing = "layout" if stage.get("layout") else "camera"
            if stage["place"] == "Screen edit" and stage["pose"] == "screen":
                labels = ("Layout", "Picture", "Voiceover", "Overlay", "Sound", "Cut on")
            for label, key in zip(labels, (framing, "action", "line", "text", "sound", "cut")):
                if stage[key]:
                    lines.extend([f"**{label}**  {stage[key]}", ""])
            if ref["film"] != storyboard.ORIGINAL:
                stamp = (f"{ref['start']:.3f}–{ref['end']:.3f}s" if ref["start"] != ref["end"]
                         else f"Pin at {ref['start']:.3f}s")
                lines.extend([f"Reference · {ref['author']} {ref['title']} · {stamp}", ""])
            continue
        lines.extend([f"## {i}. {s['kind'].capitalize()} · {s['start_frame']/FPS:.2f}–{s['end_frame']/FPS:.2f}s",
                      "", s["direction"], "", s["why"], "",
                      f"Reference · {ref['author']} {ref['title']} · {ref['start']:.2f}–{ref['end']:.2f}s "
                      f"· `{ref['moment']}`", ""])
    body = "\n".join(lines)
    md = dest / "shot-list.md"
    if md.exists() and _directions(md.read_text(encoding="utf-8")) != _directions(body):
        raise ValueError("A different shot list already exists. Choose a new output folder.")
    page = dest / "storyboard.html"
    if page.exists() and not target.exists():
        raise ValueError("A storyboard already exists. Choose a new output folder.")
    if rehearsal.exists() and not target.exists():
        raise ValueError("A rehearsal already exists. Choose a new output folder.")
    html = storyboard.portable(plan, photos=photos) if not page.exists() else None
    practice = prepare.inspect(plan, None) if not rehearsal.exists() else None
    takes.mkdir(exist_ok=True)
    evidence.save(target, plan)
    from myzing.storage import _write_atomic
    _write_atomic(md, body)
    if html:
        _write_atomic(page, html)
    if practice:
        prepare.write_claimed(practice, rehearsal)
    return target


def _is_reference(file):
    """True for a saved reference movie, including a hard link or a copy under another name."""
    root = (library.folder() / "films").resolve()
    if file.is_relative_to(root):
        return True
    size = file.stat().st_size
    for movie in root.glob("*/media.mp4"):
        if movie.stat().st_size == size and (file.samefile(movie) or hash_file(file) == hash_file(movie)):
            return True
    return False


def footage(file, label):
    """Prepare and assemble use the same picture duration, excluding audio padding."""
    if not file.is_file() or _is_reference(file):
        raise ValueError(f"{label} needs your own local footage outside the reference library.")
    info = probe.probe_file(file)
    if "no_video" in info.flags or "unknown_duration" in info.flags:
        raise ValueError(f"{label} needs a video with a measurable picture duration.")
    video = next(s for s in info.streams if s.get("codec_type") == "video"
                 and not s.get("disposition", {}).get("attached_pic"))
    duration = probe.video_duration(video, {})
    # A take must have picture for the whole beat. Matroska and WebM may
    # expose only a track clock. Other editors use the full container clock.
    if not duration:
        tags = video.get("tags") or {}
        stamp = tags.get("DURATION", tags.get("duration"))
        if isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,6}:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,12})?", stamp):
            h, m, s = stamp.split(":")
            duration = int(h) * 3600 + int(m) * 60 + float(s)
    if duration is not None and duration > 0:
        return replace(info, duration=duration)
    if info.has_audio or duration is not None:
        raise ValueError(f"{label} has no separate picture duration. Export a video with a timed picture track.")
    return info


def assemble(plan, files, starts=(), *, portrait=False, music=None):
    check_plan(plan, require_library=False)
    takes = storyboard.takes(plan)
    if len(files) != len(takes) or starts and len(starts) != len(files):
        raise ValueError("Provide one --clip per take and, if trimming, one --start per clip.")
    clips = []
    for i, (shot, src) in enumerate(zip(takes, files)):
        file = Path(src).expanduser().resolve()
        start = evidence.number(starts[i] if starts else 0., "Clip offset")
        duration = footage(file, f"Shot {i+1}").duration
        end = start + (shot["end_frame"] - shot["start_frame"]) / FPS
        if not end <= duration + .0001:
            raise ValueError(f"Shot {i+1} needs footage through {end:.3f}s. The clip ends at {duration:.3f}s.")
        clips.append(Clip(str(file), start, end, shot["start_frame"] / FPS))
    width, height = (1080, 1920) if portrait or plan.get("aspect") == "9:16" else (1920, 1080)
    audio = []
    if music:
        path = Path(music).expanduser().resolve()
        if (not path.is_file() or _is_reference(path)
                or not probe.probe_file(path).has_audio):
            raise ValueError("Supply a local soundtrack outside the reference library.")
        audio.append(AudioTrack(str(path), "music"))
    return EDL(clips=clips, audio=audio, fps=FPS, width=width, height=height).to_dict()
