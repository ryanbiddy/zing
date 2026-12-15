"""Translate a shortlist into timing and direction, never into borrowed footage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from myzing.schemas import AudioTrack, Clip, EDL

from . import evidence, library, storyboard, taste

FPS = 30


def _identity(plan):
    payload = {k: v for k, v in plan.items() if k != "id"}
    # JSON has one number type. A browser round trip writes e.g. 126.0 as
    # 126. Keep seconds in the same representation as the original plan.
    payload["duration"] = evidence.number(plan.get("duration"), "Plan duration", maximum=600)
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


def check_plan(plan):
    if (not isinstance(plan, dict) or plan.get("version") != 1 or plan.get("fps") != FPS
            or not isinstance(plan.get("shots"), list) or not 1 <= len(plan["shots"]) <= 24
            or plan.get("id") != _identity(plan)):
        raise ValueError("Use a saved creative plan. Regenerate it if the selections changed.")
    end = 0
    for shot in plan["shots"]:
        if (not isinstance(shot, dict) or type(shot.get("start_frame")) is not int or shot["start_frame"] != end
                or type(shot.get("end_frame")) is not int or shot["end_frame"] < end + 3
                or not isinstance(shot.get("reference"), dict)):
            raise ValueError("Invalid shot timing or reference.")
        ref = shot["reference"]
        source = library.load(ref.get("film"))
        item = next((m for m in source["director"].get("moments", []) if m["id"] == ref.get("moment")), None)
        uncredited = ("staging" in shot and ref.get("moment") == "" and shot.get("tags") == [])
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
                                 shots=[s.get("staging") for s in plan["shots"]]),
                            {s["reference"]["moment"] or s["reference"]["film"] for s in plan["shots"]})
    if end / FPS != plan.get("duration"):
        raise ValueError("Plan length does not match its shots.")


def write(plan, dest: Path):
    dest = library.export_path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / "plan.json"
    if target.exists() and evidence.read(target) != plan:
        raise ValueError("This folder holds a different cut. Choose a new output folder.")
    lines = [f"# {plan['product']}", "",
             f"{len(plan['shots'])} shots over {plan['duration']:.2f} seconds at {FPS} fps.",
             "Film your own takes. Each reference points to a technique in your library.", ""]
    take = 0
    for i, s in enumerate(plan["shots"], 1):
        ref = s["reference"]
        if stage := s.get("staging"):
            take += int(not stage["continuous"])
            lines.extend([f"## {i}. {stage['title']} · {s['start_frame']/FPS:.2f}–{s['end_frame']/FPS:.2f}s",
                          "", f"Take {take:02} · {stage['place']} · " +
                          ("Keep rolling" if stage["continuous"] else f"Record {take:02}.mp4"), ""])
            for label, key in [("Camera", "camera"), ("Action", "action"), ("Say", "line"),
                               ("On screen", "text"), ("Sound", "sound"), ("Exit", "cut")]:
                if stage[key]:
                    lines.extend([f"**{label}**  {stage[key]}", ""])
            lines.extend([f"Reference · {ref['author']} {ref['title']} · {ref['start']:.2f}–{ref['end']:.2f}s", ""])
            continue
        lines.extend([f"## {i}. {s['kind'].capitalize()} · {s['start_frame']/FPS:.2f}–{s['end_frame']/FPS:.2f}s",
                      "", s["direction"], "", s["why"], "",
                      f"Reference · {ref['author']} {ref['title']} · {ref['start']:.2f}–{ref['end']:.2f}s "
                      f"· `{ref['moment']}`", ""])
    body = "\n".join(lines)
    md = dest / "shot-list.md"
    if md.exists() and md.read_text(encoding="utf-8") != body:
        raise ValueError("A different shot list already exists. Choose a new output folder.")
    page = dest / "storyboard.html"
    if page.exists() and not target.exists():
        raise ValueError("A storyboard already exists. Choose a new output folder.")
    html = storyboard.portable(plan) if not page.exists() else None
    evidence.save(target, plan)
    from myzing.storage import _write_atomic
    _write_atomic(md, body)
    if html:
        _write_atomic(page, html)
    return target


def assemble(plan, files, starts=(), *, portrait=False, music=None):
    from myzing.study.ingest import probe, _duration, _video_stream
    check_plan(plan)
    takes = storyboard.takes(plan)
    if len(files) != len(takes) or starts and len(starts) != len(files):
        raise ValueError("Provide one --clip per take and, if trimming, one --start per clip.")
    clips = []
    for i, (shot, src) in enumerate(zip(takes, files)):
        file = Path(src).expanduser().resolve()
        if not file.is_file() or file.is_relative_to((library.folder() / "films").resolve()):
            raise ValueError(f"Shot {i+1} needs your own local footage outside the reference library.")
        start = evidence.number(starts[i] if starts else 0., "Clip offset")
        info = probe(file)
        stream = _video_stream(info, file)
        duration = float(stream.get("duration") or _duration(info, stream))
        end = start + (shot["end_frame"] - shot["start_frame"]) / FPS
        if not end <= duration + .0001:
            raise ValueError(f"Shot {i+1} needs footage through {end:.3f}s. The clip ends at {duration:.3f}s.")
        clips.append(Clip(str(file), start, end, shot["start_frame"] / FPS))
    width, height = (1080, 1920) if portrait or plan.get("aspect") == "9:16" else (1920, 1080)
    audio = []
    if music:
        path = Path(music).expanduser().resolve()
        if (not path.is_file() or path.is_relative_to((library.folder() / "films").resolve())
                or not any(s.get("codec_type") == "audio" for s in probe(path).get("streams", []))):
            raise ValueError("Supply a local soundtrack outside the reference library.")
        audio.append(AudioTrack(str(path), "music"))
    return EDL(clips=clips, audio=audio, fps=FPS, width=width, height=height).to_dict()
