"""Check every take against the edit clock and give the crew a pickup list."""

from __future__ import annotations

import json
import math
from pathlib import Path

from myzing.storage import _write_atomic

from . import evidence, library, plan, storyboard


NO_AUDIO = "This take has lines but no audio track. Record the voice separately or retake it."


def _beats(data):
    groups = []
    for i, shot in enumerate(data["shots"], 1):
        stage = shot.get("staging", {})
        if not stage.get("continuous"):
            groups.append([])
            first = shot["start_frame"]
        groups[-1].append(dict(
            number=i, title=stage.get("title", shot["kind"].capitalize()), place=stage.get("place", "On set"),
            camera=stage.get("camera", ""), action=shot["direction"], line=stage.get("line", ""),
            sound=stage.get("sound", ""), cut=stage.get("cut", ""), text=stage.get("text", ""),
            start_frame=shot["start_frame"] - first, end_frame=shot["end_frame"] - first,
            **({"layout": stage["layout"]} if stage.get("layout") else {}),
        ))
    return groups


def _inspect(path, label):
    info = plan.footage(path.resolve(), label)
    w, h = info.width, info.height
    if abs(info.rotation) % 180 == 90:
        w, h = h, w
    return dict(seconds=info.duration, width=w, height=h, audio=info.has_audio)


def _shape(media, aspect):
    x, y = map(int, aspect.split(":"))
    return abs(media["width"] / media["height"] - x / y) > .01


def _take(folder, index, beats, start, aspect):
    label = f"Take {index:02}"
    need = beats[-1]["end_frame"] / plan.FPS
    row = dict(take=index, file=f"{index:02}.mp4", beats=beats, required=need, start=start,
               places=list(dict.fromkeys(b["place"] for b in beats)), warnings=[], state="missing",
               action=f"Record {index:02}.mp4 through {start + need:.3f}s.")
    try:
        found = storyboard.candidates(folder, index) if folder is not None else []
        if not found:
            return row
        if len(found) > 1:
            return dict(row, state="ambiguous", action=f"Choose one file numbered {index:02}.",
                        candidates=sorted(f.name for f in found))
        row["file"] = found[0].name
        media = _inspect(found[0], label)
    except ValueError as exc:
        return dict(row, state="unreadable", action=str(exc))
    except (RuntimeError, OSError):
        return dict(row, state="unreadable", action=f"Check that {row['file']} plays and ffprobe is installed.")
    row["media"] = media
    if _shape(media, aspect):
        row["warnings"].append(f"Check the crop for {aspect}. The recording is {media['width']} × {media['height']}.")
    if not media["audio"] and any(b["line"] for b in beats):
        row["warnings"].append(NO_AUDIO)
    available = media["seconds"] - start
    if available + .0001 < need:
        first = next(b for b in beats if b["end_frame"] / plan.FPS > available + .0001)
        gap = need - available
        if media["seconds"] >= need:
            # Never round the last usable start up to a trim that fails the next check.
            latest = math.floor((media["seconds"] - need + 1e-9) * 1000) / 1000
            earlier = " or earlier" if latest else ""
            fix = (f"Starting at {start:.3f}s leaves {max(0, available):.3f}s. "
                   f"If the action starts sooner, set the start for take {index:02} to {latest:.3f}s{earlier} "
                   f"and run Prepare again. Otherwise record through {start+need:.3f}s.")
        else:
            fix = f"Record through {start+need:.3f}s."
        return dict(row, state="short", short_by=round(gap, 5), first_missing_beat=first["number"],
                    action=f"Short by {gap:.3f}s at beat {first['number']} ({first['title']}). {fix}")
    return dict(row, state="ready", action="Check the performance and the cut.")


def _cut(path, data, aspect):
    try:
        media = _inspect(path, "Final cut")
    except ValueError as exc:
        return dict(file=path.name, issues=[str(exc)], warnings=[], state="unreadable")
    except (RuntimeError, OSError):
        return dict(file=path.name, issues=["Check that the export plays and ffprobe is installed."],
                    warnings=[], state="unreadable")
    issues, warnings = [], []
    if _shape(media, aspect):
        issues.append(f"Expected {aspect}. The export is {media['width']} × {media['height']}.")
    if abs(media["seconds"] - data["duration"]) > 1 / plan.FPS + .0001:
        issues.append(f"Expected {data['duration']:.3f}s. The export runs {media['seconds']:.3f}s.")
    if not media["audio"]:
        warnings.append("There is no audio track. Check that silence is intentional.")
    return dict(file=path.name, media=media, issues=issues, warnings=warnings,
                state="mismatch" if issues else "review" if warnings else "matched")


def inspect(data, folder, *, starts=(), cut=None, portrait=False, allow_missing=False):
    """Read metadata only. A technical match does not clear a film for publication."""
    plan.check_plan(data, require_library=False)
    if folder is not None:  # A fresh example has no recordings to inspect.
        folder = storyboard.take_folder(folder, data, allow_missing=allow_missing)
    groups = _beats(data)
    if starts and len(starts) != len(groups):
        raise ValueError("Provide one start offset per take, including zeros.")
    aspect = "9:16" if portrait else data.get("aspect", "16:9")
    rows = [_take(folder, i+1, beats, evidence.number(starts[i] if starts else 0, "Clip offset"), aspect)
            for i, beats in enumerate(groups)]
    pickups = [r["take"] for r in rows if r["state"] != "ready"]
    advice, revision = "", ""
    if folder is not None and all(row["state"] in ("ready", "short") for row in rows):
        advice = storyboard.order_advice(folder, len(rows))
        if advice:
            # A short recording may fit another shot. Resolve order before suggesting a retake.
            revision = storyboard.recording_set(data["id"], [folder / row["file"] for row in rows])
            pickups = []
            for row in rows:
                row.update(state="unmatched", action="Match this recording to a shot first.")
                # Dialogue is a shot property. Warn about missing sound only after matching.
                row["warnings"] = [w for w in row["warnings"] if w != NO_AUDIO]
                row.pop("short_by", None)
                row.pop("first_missing_beat", None)
    setups = {}
    for row in rows:
        for place in row["places"]:
            setups.setdefault(place, []).append(row["take"])
    export = _cut(Path(cut).expanduser(), data, aspect) if cut is not None else None
    muted = "Can you follow the story and read any captions?"
    if data.get("format") == "sketch":
        muted = "Can you read the captions and follow the joke?"
    elif data.get("format") in ("launch", "presenter"):
        muted = "Can you read the captions and the product result?"
    return dict(version=1, kind="zing-prepare", plan_id=data["id"], product=data["product"], practice=folder is None,
                fps=plan.FPS, aspect=aspect, duration=data["duration"], beats=len(data["shots"]),
                takes=rows, setups=[dict(place=k, takes=v) for k, v in setups.items()],
                pickups=pickups, ready_to_assemble=not pickups and not advice, order_advice=advice,
                recording_set=revision, cut=export,
                reminders=["Play the ending with sound. Check the last word and leave time for the reaction.",
                           f"Watch once on a phone with sound off. {muted}",
                           "Check names, screen recordings, music credits and permission to use every insert."])


def write(report, path):
    """Write a portable snapshot. No footage, raw transcript or machine paths needed."""
    out = library.export_path(Path(path))
    if out.suffix.lower() != ".html":
        raise ValueError("Choose a new .html file for this shoot report.")
    with plan.claim(out.parent):
        return write_claimed(report, out)


def write_claimed(report, out):
    """The example writer already owns the shoot folder."""
    if out.suffix.lower() != ".html" or out.exists():
        raise ValueError("Choose a new .html file for this shoot report.")
    template = storyboard.template("prepare.html")
    text = json.dumps(report, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    raw = text.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    _write_atomic(out, template.replace("__REPORT__", raw))
    return str(out)
