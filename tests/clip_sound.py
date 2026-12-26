"""Make a talk whose every word is its own tone, and measure which words a finished file really plays.

The truth is a list of Words, written before either speech pass is made wrong. Nothing here reads Zing's own numbers: a file is
decoded, its time runs from the first picture, and each 10 ms window (every 5 ms) is asked how loud each word's tone is.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import NamedTuple

RATE, FPS = 48000, 30
WINDOW, HOP = 480, 240                  # 10 ms, every 5 ms
STEP, LOW = 200, 500                    # tones 200 Hz apart are blind to each other in a 10 ms Hann window
LOUD, QUIET = .25, .018                 # a quiet tail is under the level Zing calls silence, and still there
EDGE_S = .010                           # how far off a measured edge can be (see test_a_clean_file_measures_right)
FRAME_S = 1 / FPS
CLICK_S = .025                          # the cut may fade up to 20 ms at a join against clicks


class Word(NamedTuple):
    text: str
    s: float
    e: float
    quiet: float | None = None          # the word goes on, very quietly, from here


class Heard(NamedTuple):
    word: int                           # its number in the truth
    s: float
    e: float
    level: float                        # its weakest moment beside what it should be; 1 is untouched
    loudest: float = 1.


def tone(n: int, count: int) -> float:
    """Neighbours in the talk are far apart in pitch, so the edge of one word is not mistaken for the next."""
    step = next(k for k in (7, 5, 11, 3, 1) if count % k or k == 1)
    return LOW + STEP * (n * step % count)


def shade(n: int) -> int:
    """How bright the picture is during a word. It is black in silence."""
    return 60 + n % 6 * 38


def write_talk(path: Path, words: list[Word], seconds: float) -> None:
    import numpy as np
    count = round(seconds * RATE)
    sound, at = np.zeros(count, np.float32), np.arange(count) / RATE
    for n, w in enumerate(words):
        a, b = round(w.s * RATE), round(w.e * RATE)
        t = at[a:b]
        level = np.full(b - a, LOUD)
        if w.quiet is not None:
            level = np.interp(t, [w.quiet, w.quiet + .02], [LOUD, QUIET])
        ends = np.minimum(np.arange(b - a), np.arange(b - a)[::-1])
        ramp = .5 - .5 * np.cos(np.pi * np.minimum(1, ends / 192))                      # 4 ms, so an edge is not a click
        sound[a:b] = level * ramp * np.sin(2 * np.pi * tone(n, len(words)) * t)
    middle = (np.arange(round(seconds * FPS)) + .5) / FPS
    grey = np.zeros(len(middle), np.uint8)
    for n, w in enumerate(words):
        grey[(w.s <= middle) & (middle < w.e)] = shade(n)
    raw = path.with_suffix(".f32")
    raw.write_bytes(sound.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "64x64", "-r", str(FPS), "-i", "-",
                    "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", str(raw), "-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", "8", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(path)],
                   input=np.repeat(grey, 64 * 64).tobytes(), check=True)
    raw.unlink()


def decode(path: Path):
    """(sound, brightness of each picture, seconds), as a player shows them: time zero is the first picture."""
    import numpy as np
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time,duration", "-of", "json", str(path)],
                         capture_output=True, check=True).stdout
    found = {s["codec_type"]: s for s in json.loads(out)["streams"]}
    start = float(found["video"]["start_time"])

    def raw(*args):
        return subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), *args, "-"], capture_output=True, check=True).stdout
    sound = np.frombuffer(raw("-map", "0:a:0", "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(RATE), "-f", "f32le"), "<f4")
    shift = round(start * RATE)
    sound = sound[shift:] if shift > 0 else np.concatenate([np.zeros(-shift, "<f4"), sound])
    grey = np.frombuffer(raw("-map", "0:v:0", "-vf", "scale=16:16,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo"), np.uint8)
    return sound, grey.reshape(-1, 256).mean(axis=1), max(float(found["video"]["duration"]), len(sound) / RATE)


def pictures(path: Path):
    """Every picture of the finished file, small and grey."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vf", "scale=270:480,format=gray", "-fps_mode", "passthrough",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 480, 270)


def levels(sound, count: int):
    """How loud each word's tone is in each window, and what is left over when all of them are taken away."""
    import numpy as np
    sound = np.concatenate([np.zeros(WINDOW // 2), sound, np.zeros(WINDOW)])            # window n is centred on n * 5 ms
    views = np.lib.stride_tricks.sliding_window_view(sound, WINDOW)[::HOP]
    hann = .5 - .5 * np.cos(2 * np.pi * np.arange(WINDOW) / WINDOW)
    waves = np.exp(-2j * np.pi * np.arange(WINDOW)[:, None] * np.array([tone(n, count) for n in range(count)]) / RATE)
    found = 2 * np.abs((views * hann) @ waves) / hann.sum()
    energy = ((views * hann) ** 2).sum(axis=1) / (hann ** 2).sum() * 2
    return found, np.sqrt(np.maximum(0, energy - (found ** 2).sum(axis=1)))


def listen(sound, words: list[Word]) -> tuple[list[Heard], float]:
    """Every stretch in which a word is heard, in order, and the loudest sound that is no word at all."""
    import numpy as np
    found, other = levels(sound, len(words))
    out, near = [], np.zeros(len(other), bool)
    for n, w in enumerate(words):
        floor = (QUIET if w.quiet is not None else LOUD) / 2       # a window half inside a word reads half its level
        on = np.flatnonzero(np.diff(np.concatenate([[0], found[:, n] >= floor, [0]])))
        runs = []
        for a, b in zip(on[::2], on[1::2]):                                             # to the exact crossing
            y = found[:, n]
            s = a - (y[a] - floor) / (y[a] - y[a - 1]) if a else 0.
            e = b - 1 + (y[b - 1] - floor) / (y[b - 1] - y[b]) if b < len(y) else len(y) - 1.
            s, e = s * HOP / RATE, e * HOP / RATE
            if runs and s - runs[-1][1] <= .015:
                runs[-1][1] = e
            else:
                runs.append([s, e])
        for a, b in runs:
            if w.quiet is not None and b - a < .02:                                     # the next word's edge, not this one
                continue
            inside = found[round((a + CLICK_S) * RATE / HOP):round((b - CLICK_S) * RATE / HOP) + 1, n]
            if w.quiet is not None:                                                     # each part beside its own level
                turn = round((a + w.quiet - w.s) * RATE / HOP)
                inside = np.concatenate([found[round((a + CLICK_S) * RATE / HOP):turn - 2, n] / LOUD,
                                         found[turn + 7:round((b - CLICK_S) * RATE / HOP) + 1, n] / QUIET]) * LOUD
                near[max(0, turn - 3):turn + 8] = True
            out.append(Heard(n, a, b, *(map(float, (inside.min() / LOUD, inside.max() / LOUD)) if len(inside) else (1., 1.))))
            near[max(0, round((a - .015) * RATE / HOP)):round((a + .015) * RATE / HOP) + 1] = True
            near[max(0, round((b - .015) * RATE / HOP)):round((b + .015) * RATE / HOP) + 1] = True
    return sorted(out, key=lambda h: h.s), float(other[~near].max(initial=0))
