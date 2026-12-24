"""Narrate line by line, or align a single local recording to the script."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from myzing.story.voice import generate as narrate
from . import LessonError
from .contract import HUMAN_MARKER, narration_digest, require


def beat_grid(music):
    if music is None:
        return None, None
    if not Path(music).is_file():
        raise LessonError(f"Music file is missing: {music}")
    try:
        import librosa
        import numpy as np
    except ImportError:
        return None, "Beat sync skipped. Install librosa to snap lines to the music."
    y, rate = librosa.load(str(music), sr=22050, mono=True, duration=150)
    _, frames = librosa.beat.beat_track(y=y, sr=rate, trim=False)
    times = librosa.frames_to_time(frames, sr=rate)
    if len(times) >= 3:
        n = np.arange(len(times))
        period, offset = np.polyfit(n, times, 1)
        if period > 0 and np.abs(times - (offset + n * period)).mean() <= 0.06:
            return {"period": float(period), "offset": float(offset % period)}, None
    return None, "Beat sync skipped. This track has no steady beat."


def generate(directory, *, human=False, **options):
    """Write narration.wav and timings.json, and mark the narration human only when asked to."""
    directory = Path(directory)
    try:
        timings = _generate(directory, human=human, **options)
    except (OverflowError, MemoryError) as exc:
        raise LessonError(
            "A pause or the outro is too long to record. Keep each gap to 5 s or less and the outro to 30 s or less."
        ) from exc
    if human:
        marker = {"version": 1, "narration_sha256": narration_digest(directory)}
        (directory / HUMAN_MARKER).write_text(json.dumps(marker) + "\n", encoding="utf-8")
    else:
        (directory / HUMAN_MARKER).unlink(missing_ok=True)
    return timings


def _generate(
    directory, *, provider=None, voice=None, speed=1.0, lines_dir=None, take=None, human=False, music=None
):
    lesson = require(directory)
    if take and (lines_dir or provider):
        raise LessonError("Choose either --take or a voice provider")
    if human and not (take or lines_dir or provider == "lines"):
        raise LessonError("--human needs supplied line recordings or a take")
    if take:
        from .align import align

        if Path(take).resolve() in [(directory / name).resolve() for name in ("narration.wav", "lesson.mp4")]:
            raise LessonError(f"Rename {Path(take).name} first: Zing writes its own file with that name here")
        if music is not None and not Path(music).is_file():
            raise LessonError(f"Music file is missing: {music}")
        return align(directory, lesson, take, human)
    grid, note = beat_grid(music)
    beats = [{**b, "tail": b.get("gap", 0.3)} for b in lesson["beats"]]
    script = {**lesson, "beats": beats}
    with tempfile.TemporaryDirectory(dir=directory, prefix=".lesson-voice-") as tmp:
        if provider == "qwen":
            if speed != 1.0:
                raise LessonError("Qwen uses its natural speaking speed. Omit --speed.")
            if lines_dir:
                raise LessonError("Use --lines-dir only with supplied recordings")
            model = Path(os.environ.get("ZING_QWEN_MODEL", "")).expanduser()
            if not os.environ.get("ZING_QWEN_MODEL") or not model.is_dir():
                raise LessonError("Set ZING_QWEN_MODEL to a local Qwen3-TTS CustomVoice model directory")
            lines_dir = Path(tmp)
            command = [
                os.environ.get("ZING_QWEN_PYTHON") or sys.executable,
                str(Path(__file__).with_name("qwen.py")),
                str(Path(directory) / "lesson.json"),
                str(lines_dir),
                str(model),
                voice or "Aiden",
            ]
            try:
                subprocess.run(
                    command,
                    check=True,
                    capture_output=True,
                    env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise LessonError(
                    "Qwen could not narrate. Check ZING_QWEN_PYTHON, qwen_tts and the local model."
                ) from exc
        timings = narrate(
            Path(tmp),
            script,
            provider="lines" if provider == "qwen" else provider,
            voice=voice,
            speed=speed,
            lines_dir=lines_dir,
            synthetic=not human,
            grid=grid,
        )
        if provider == "qwen":
            timings.update(provider="qwen", voice=voice or "Aiden")
        if note:
            timings["notes"] = [note]
        (Path(tmp) / "timings.json").write_text(json.dumps(timings, indent=1), encoding="utf-8")
        for name in ("narration.wav", "timings.json"):
            (Path(tmp) / name).replace(directory / name)
    return timings
