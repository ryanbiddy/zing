"""Build a bounded visual record for the local player and the reviewing agent."""

from __future__ import annotations

import math
from pathlib import Path

from .evidence import screen_track

LIMIT = 240
PER_SHEET = 16


def _samples(duration, shots, transitions):
    # A single frame at the beginning of a shot misses a mid-shot cursor move.
    # Cover the whole film, the first three seconds densely and both sides of cuts.
    points = {0., max(0., duration - .1)}
    points.update(n / 5 for n in range(1, 16) if n / 5 < duration)
    for sec in (s.start for s in [*shots, *transitions]):
        points.update(t for t in (sec - .12, sec + .12) if 0 < t < duration)
    points.update(i * max(.5, duration / 120) for i in range(min(120, math.ceil(duration * 2))))
    times = sorted(t for t in points if t < duration)
    spaced = []
    for t in times:
        if not spaced or t - spaced[-1] >= .08:
            spaced.append(t)
    return _spread(spaced)


def _spread(items):
    if len(items) <= LIMIT:
        return items
    return [items[round(i * (len(items) - 1) / (LIMIT - 1))] for i in range(LIMIT)]


def _video(path, times):
    import av
    with av.open(str(path), options={"protocol_whitelist": "file,pipe"}) as movie:
        stream = movie.streams.video[0]
        origin = None
        idx = 0
        for frame in movie.decode(stream):
            if frame.pts is None:
                continue
            if origin is None:
                origin = frame.pts
            t = float((frame.pts - origin) * stream.time_base)
            if t < times[idx]:
                continue
            yield round(t, 4), frame.to_image()
            while idx < len(times) and times[idx] <= t:
                idx += 1
            if idx == len(times):
                break


def _saved(stills):
    from PIL import Image, ImageOps
    for time, path in _spread(stills):
        with Image.open(path, formats=("JPEG", "WEBP", "PNG")) as src:
            if src.width * src.height > 32_000_000:
                raise ValueError("Saved screenshot is too large to inspect.")
            yield time, ImageOps.exif_transpose(src).convert("RGB")


def _scan(samples, duration, warnings):
    """Use the same offline OCR as the caption reader, only at sampled instants."""
    from myzing.study import captions, caption_models
    try:
        import numpy as np
        engine, _ = caption_models.engine()
    except (ImportError, ValueError, RuntimeError, OSError) as exc:
        warnings.append(f"Saved screenshot OCR unavailable ({type(exc).__name__}).")
        return []
    out = []
    from PIL import Image
    for t, path in samples:
        try:
            with Image.open(path) as image:
                lines = captions._ocr(engine, np.array(image)[:, :, ::-1].copy())
            out.append(captions.Observation(t, .001, lines))
        except Exception as exc:
            warnings.append(f"Screenshot OCR unavailable at {t:g}s ({type(exc).__name__}).")
    return screen_track(out, duration)


def collect(dest: Path, source, movie, breakdown, duration):
    if movie is None and not source.stills:
        return [], []
    try:
        from PIL import Image, ImageDraw, ImageFont
        stream = (_video(movie, _samples(duration, breakdown.shots, breakdown.transitions))
                  if movie else _saved(source.stills))
        directory = dest / "frames"
        directory.mkdir()
        samples = []
        sheet = None
        for t, image in stream:
            if t >= duration:
                continue
            idx = len(samples)
            slot = idx % PER_SHEET
            if slot == 0:
                sheet = Image.new("RGB", (1280, 848), "#151923")
                draw = ImageDraw.Draw(sheet)
                font = ImageFont.load_default(size=16)
            frame = directory / f"{idx}.jpg"
            image.thumbnail((640, 540))
            image.save(frame, quality=88)
            samples.append((t, frame))
            image.thumbnail((316, 180))
            x, y = slot % 4 * 320, slot // 4 * 212
            sheet.paste(image, (x + (320 - image.width) // 2, y + (180 - image.height) // 2))
            draw.text((x + 6, y + 183), f"{idx}    {t:.2f}s", fill="#FFDB42", font=font)
            if slot == PER_SHEET - 1:
                sheet.save(dest / f"sheet-{idx // PER_SHEET + 1}.jpg", quality=88)
        if len(samples) % PER_SHEET:
            sheet.save(dest / f"sheet-{len(samples) // PER_SHEET + 1}.jpg", quality=88)
    except ImportError as exc:
        raise ValueError("Install the factory extra for frame inspection (uv sync --frozen --extra factory).") from exc
    if not samples and movie:
        raise ValueError("Could not extract timed frames from the movie.")
    if len(source.stills) > LIMIT:
        source.notes.append(f"Review uses {LIMIT} evenly spaced saved screenshots.")
    return [s[0] for s in samples], _scan(samples, duration, source.notes) if not movie else []


def nearest(times, start, end, at=None):
    """A frame outside a note's interval cannot substantiate the note."""
    target = (start + end) / 2 if at is None else at
    return min((i for i, t in enumerate(times) if start <= t < end),
               key=lambda i: abs(times[i] - target), default=None)
