"""Measure and capture the same offline stage through Zing's factory sidecar."""

import json
import tempfile
import wave
from pathlib import Path

from myzing.factory.tools import ffmpeg, ffprobe, run
from myzing.factory.visuals import rights_for
from myzing.rights import restricted, settle
from myzing.storage import _write_atomic
from myzing.story.audio import mix
from myzing.story.render import capture, encode
from . import LessonError, TightError, data_path, theme
from .contract import human_voice, read, require
from .models import LessonPlan


def _payload(directory, look):
    lesson = require(directory, timed=True)
    timings = read(directory, "timings")
    timings["human_voice"] = human_voice(directory, timings)  # the stage credits an AI voice otherwise
    return {"story": lesson, "timings": timings, "base": "", "vocabulary": theme.load(look)}


def _measure(data, directory, scratch, sheet):
    result = capture(
        {**data, "sheet": sheet}, scratch, scratch / "frames", scene=data_path("lesson.html"), measure=True
    )
    if sheet:
        path = directory / "tight-sheet.jpg"
        (scratch / "frames" / "sheet.jpg").replace(path)
        result["sheet"] = str(path)
    return result


def tight(directory, *, look=None, sheet=False):
    directory = Path(directory).resolve()
    data = _payload(directory, look)
    with tempfile.TemporaryDirectory(dir=directory, prefix=".tight-", ignore_cleanup_errors=True) as tmp:
        result = _measure(data, directory, Path(tmp), sheet)
        result.pop("effects")
        return result


def _music_record(file, credit, permission=None):
    path = Path(file).expanduser().resolve()
    if not path.is_file():
        raise LessonError(f"Music file is missing: {path}")
    metadata = run(
        ffprobe(),
        "-v",
        "error",
        "-protocol_whitelist",
        "file,pipe",
        "-show_entries",
        "format_tags=artist,title,license,copyright",
        "-of",
        "json",
        path,
        capture_output=True,
    )
    tags = {k.lower(): v for k, v in json.loads(metadata.stdout).get("format", {}).get("tags", {}).items()}
    title = tags.get("title") or path.stem
    attribution = f"{title} by {tags['artist']}" if tags.get("artist") else title
    terms = [tags.get("license"), tags.get("copyright"), credit]
    stated = next((text for text in terms if restricted(text)), tags.get("license") or credit or "")
    named = rights_for({"source": "music", "title": title, "license": stated})[0]
    try:
        # A track that names no license is marked unknown. NC and ND need recorded permission.
        rights = settle(stated, named=named, rights="unknown" if named == "unknown" and not permission else None,
                        permission=permission or "", record="--music-permission")
    except ValueError as exc:
        raise LessonError(f"Music: {exc}") from None
    return {"path": str(path), **tags, "credit": credit or attribution, "rights": rights,
            **({"permission": permission.strip()} if permission and permission.strip() else {})}


def render(directory, *, look=None, music=None, music_credit=None, music_permission=None, sheet=False, out=None):
    directory = Path(directory).resolve()
    data = _payload(directory, look)
    timings = data["timings"]
    sources = LessonPlan.from_dict(read(directory, "plan")).sources
    output = Path(out).resolve() if out else directory / "lesson.mp4"
    if output.suffix.lower() != ".mp4":
        raise LessonError("Use a .mp4 output path")
    music_record = _music_record(music, music_credit, music_permission) if music else None
    if music_record and Path(music_record["path"]) == output:
        raise LessonError("Choose an output different from the music file")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with wave.open(str(directory / "narration.wav")) as audio:
            if abs(audio.getnframes() / audio.getframerate() - timings["duration"]) > 0.002:
                raise LessonError("Narration duration changed. Run zing lesson voice again.")
    except (EOFError, wave.Error, FileNotFoundError) as exc:
        raise LessonError("Run zing lesson voice to create narration.wav") from exc
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".lesson-", ignore_cleanup_errors=True) as tmp:
        scratch = Path(tmp)
        measured = _measure(data, directory, scratch, sheet)
        events = measured.pop("effects")
        if measured["problems"]:
            raise TightError(measured)
        frames = scratch / "frames"
        capture(data, scratch, frames, scene=data_path("lesson.html"))
        audio = mix(directory, data["story"], timings, scratch, events=events, music_file=music)
        video = scratch / "video.mp4"
        encode(ffmpeg(), scratch, audio, timings["duration"], video)
        video.replace(output)
    receipt = {
        "version": 1,
        "output": str(output),
        "duration": timings["duration"],
        "look": str(look or "zing"),
        "sources": sources,
        "voice": {
            "provider": timings["provider"],
            "name": timings.get("voice"),
            "synthetic": not timings["human_voice"],
        },
    }
    if music_record:
        receipt["music"] = music_record
    path = directory / "lesson-receipt.json"
    _write_atomic(path, json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
    return {"rendered": str(output), "receipt": str(path), **measured}
