"""Measurements for a director. Keep displayed text and dialogue on separate tracks."""

from __future__ import annotations

import json
import math
from pathlib import Path

from myzing import storage
from myzing.schemas import Breakdown


def save(path: Path, data) -> None:
    storage._write_atomic(path, json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def read(path: Path, max_bytes: int = 32_000_000):
    if not path.is_file() or path.stat().st_size > max_bytes:
        raise ValueError(f"Missing or oversized file: {path.name}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def number(value, label: str, *, minimum=0, maximum=86400) -> float:
    if (type(value) not in (float, int) or not minimum <= value <= maximum or not math.isfinite(value)):
        raise ValueError(f"{label} must be a finite number between {minimum} and {maximum}.")
    return float(value)


def screen_track(observations, duration: float) -> list[dict]:
    """Coalesce only adjacent identical frames, never across a failed OCR sample."""
    from myzing.study.captions import ROW_BAND
    rows = []
    for obs in observations:
        if not obs.lines or obs.t >= duration:
            continue
        # Keep separate rows separate. A footer asking for reposts must not
        # supply the missing timestamp for a username elsewhere on the page.
        bands = {}
        for line in sorted(obs.lines, key=lambda v: (int(v.y_center / ROW_BAND), v.x_center)):
            bands.setdefault(int(line.y_center / ROW_BAND), []).append(line.text)
        text = "\n".join(" ".join(" ".join(row).split()) for row in bands.values()).strip()[:1200]
        if not text:
            continue
        end = round(min(duration, obs.t + obs.step), 4)
        if rows and rows[-1]["text"] == text and abs(rows[-1]["end"] - obs.t) < 0.0001:
            rows[-1]["end"] = end
        else:
            rows.append(dict(start=round(obs.t, 4), end=end, text=text))
    return rows


def measure(source: str, workspace: Path, models: Path, *, skip_speech=False) -> tuple[Breakdown, Path, list]:
    from myzing.study.api import study
    from myzing.urls import is_http_url
    observations = []
    result = study(source, workspace=workspace, model_workspace=models,
                   local_models_only=True, local_file_only=not is_http_url(source), detect_transitions=True,
                   speech_model="skip" if skip_speech else None,
                   screen_observations=observations)
    directory = workspace / "breakdowns" / storage.slug_for(source)
    media = directory / result.meta.media_path
    screen = screen_track(observations, result.meta.duration)
    return result, media, screen


def dialogue(words) -> list[dict]:
    """Retain word-clock boundaries with small, readable groups."""
    rows = []
    for w in words:
        if not rows or w.start - rows[-1]["end"] > .45 or w.end - rows[-1]["start"] > 3.5:
            rows.append(dict(start=w.start, end=w.end, text=w.text.strip()))
        else:
            rows[-1]["text"] += " " + w.text.strip()
            rows[-1]["end"] = w.end
    return rows
