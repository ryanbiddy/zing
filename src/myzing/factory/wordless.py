"""Stretches of the episode with sound but no words in the transcript.

Zing's voice filter skips a line spoken over loud music, and caption files often leave it out too. Nothing here can
tell that line from the music around it, so the stretch is reported and a person listens.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import source, transcript_sync
from .tools import ffmpeg, run

GAP_S = source.PAUSE_S
SOUND_S = 3.0                   # less sound than this is a cough or a door
SILENCE_DB, SILENCE_S = -35, 2.0
SHOWN = 4


def key(segments: list[dict]) -> str:
    """Changes when a line's times change, so a result is never shown for another transcript."""
    return hashlib.sha256(json.dumps([[s["s"], s["e"]] for s in segments]).encode()).hexdigest()


def gaps(segments: list[dict], duration: float) -> list[tuple[float, float]]:
    """Spans of at least GAP_S that no transcript line covers, the start and end of the file included."""
    out, heard = [], 0.0
    for start, end in [*sorted((s["s"], s["e"]) for s in segments), (duration, duration)]:
        if min(start, duration) - heard >= GAP_S:
            out.append((heard, min(start, duration)))
        heard = max(heard, end)
    return out


def sound(media: Path, start: float, end: float) -> list[tuple[float, float]]:
    """The parts of a span that are not silent."""
    log = run(ffmpeg(), "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(media),
              "-vn", "-sn", "-dn", "-af", f"silencedetect=noise={SILENCE_DB}dB:d={SILENCE_S}", "-f", "null", "-",
              capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    out, at = [], start
    for kind, value in re.findall(r"silence_(start|end): (-?[0-9.]+)", log):
        t = min(end, max(start, start + float(value)))
        if kind == "start":
            out.append((at, t))
            at = end                                      # silent to the end unless a silence_end follows
        else:
            at = t
    out.append((at, end))
    return [(a, b) for a, b in out if b > a]


def find(media: Path, segments: list[dict]) -> list[dict]:
    found = []
    for start, end in gaps(segments, transcript_sync.duration(media)):
        runs: list[list[float]] = []                      # [start, end, seconds of sound]
        for a, b in sound(media, start, end):
            if runs and a - runs[-1][1] < GAP_S:
                runs[-1][1:] = [b, runs[-1][2] + b - a]
            else:
                runs.append([a, b, b - a])
        found += [{"start": round(a, 1), "end": round(b, 1)} for a, b, heard in runs if heard >= SOUND_S]
    return found


def check(media: Path, segments: list[dict]) -> dict:
    """The saved record. A failed scan is recorded as one, never as a clean result."""
    try:
        return {"transcript": key(segments), "stretches": find(media, segments)}
    except Exception as exc:                              # a check that only adds a warning never stops the run
        detail = getattr(exc, "stderr", None) or exc
        return {"transcript": key(segments), "error": " ".join(str(detail).split())[-300:] or type(exc).__name__}


def _clock(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def message(record: dict) -> str | None:
    if record.get("error"):
        return ("Zing could not check for sound that the transcript has no words for. "
                "Listen to any long gap between lines before you rely on the transcript.")
    rows = record.get("stretches") or []
    if not rows:
        return None
    shown = ", ".join(f"{_clock(r['start'])} to {_clock(r['end'])}" for r in rows[:SHOWN])
    more = f" and {len(rows) - SHOWN} more" if len(rows) > SHOWN else ""
    return (f"There is sound but no words in the transcript at {shown}{more}. It may only be music. "
            "If someone speaks there, that line is missing from the transcript.")
