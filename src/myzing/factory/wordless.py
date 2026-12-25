"""Stretches of the episode with sound but no words in the transcript.

Zing's voice filter skips a line spoken over loud music, and caption files often leave it out too. Nothing here can
tell that line from the music around it, so the stretch is reported and a person listens.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from myzing.project.probe import probe_file
from myzing.study.proc import MEDIA_DEMUXERS

from . import source, transcript_sync
from .tools import ffmpeg, run

GAP_S = source.PAUSE_S
SOUND_S = 3.0                   # less sound than this is a cough or a door
SILENCE_DB, SILENCE_S = -35, 2.0
RATE, STEP_S = 8000, 0.5        # the loudest sample of each half second is enough to tell sound from silence
SHOWN = 4


def _lines(segments: list[dict]) -> list[tuple[float, float]]:
    """Start and end of every line that has words and usable times."""
    return sorted((s["s"], s["e"]) for s in segments if isinstance(s, dict) and str(s.get("text", "-") or "").strip()
                  and all(isinstance(s.get(k), (int, float)) and math.isfinite(s[k]) for k in "se") and s["s"] <= s["e"])


def key(segments: list[dict]) -> str:
    """Changes when a line's times change, so a result is never shown for another transcript."""
    return hashlib.sha256(json.dumps(_lines(segments)).encode()).hexdigest()


def gaps(segments: list[dict], duration: float) -> list[tuple[float, float]]:
    """Spans of at least GAP_S that no transcript line covers, the start and end of the file included."""
    out, heard = [], 0.0
    for start, end in [*_lines(segments), (duration, duration)]:
        if min(start, duration) - heard >= GAP_S:
            out.append((heard, min(start, duration)))
        heard = max(heard, end)
    return out


def sound(media: Path, start: float, end: float) -> list[tuple[float, float]]:
    """The parts of a span that are not silent. Only audio FFmpeg really decoded counts, so a track that starts late or
    ends early is silence there. Levels come on stdout: the log can quote anything a file's title says."""
    levels = run(ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
                 "-format_whitelist", MEDIA_DEMUXERS, "-i", str(media),
                 "-vn", "-sn", "-dn", "-af", f"aresample={RATE},asetnsamples={int(RATE * STEP_S)}:p=0,"
                 "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=Peak_level,"
                 "ametadata=print:key=lavfi.astats.Overall.Peak_level:file=-", "-f", "null", "-",
                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60 + end - start).stdout
    out, at = [], start
    for line in levels.splitlines():
        if "pts_time:" in line:
            at = start + float(line.split("pts_time:")[1].split()[0])
        elif "Peak_level=" in line and float(line.split("=")[1]) > SILENCE_DB:
            a, b = max(start, at), min(end, at + STEP_S)
            if b <= a:
                continue
            if out and a - out[-1][1] < SILENCE_S:
                out[-1] = (out[-1][0], max(b, out[-1][1]))
            else:
                out.append((a, b))
    return out


def find(media: Path, segments: list[dict]) -> list[dict]:
    found, spans = [], gaps(segments, transcript_sync.duration(media))
    if not spans or not probe_file(media).has_audio:
        return found
    for start, end in spans:
        runs: list[list[float]] = []                      # [start, end, seconds of sound]
        for a, b in sound(media, start, end):
            if runs and a - runs[-1][1] < GAP_S:
                runs[-1][1:] = [b, runs[-1][2] + b - a]
            else:
                runs.append([a, b, b - a])
        found += [{"start": round(a, 1), "end": round(b, 1)} for a, b, heard in runs if heard >= SOUND_S]
    return found


def check(media: Path, segments: list[dict]) -> dict:
    """The saved record. The scan hears the audio track the transcript is made from. A failed scan is recorded as one, never as a clean result."""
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
