"""Caption OCR -> `CaptionEvent[]`: what text is on screen, when, and
roughly how it looks.

Pipeline from the R1-A measurement review:

- Sample 8 fps in the 0-3s hook window, 4 fps after (binding resolution
  A#9); the schedule is recorded in warnings so downstream knows the
  resolution floor.
- Cheap change-gate before OCR: an unchanged frame reuses the previous
  frame's OCR result instead of re-running inference.
- OCR via rapidocr (PP-OCRv6 models); per-line results below confidence
  0.75 are dropped (the PaddleOCR-family practitioner threshold).
- Temporal clustering into events: consecutive observations merge when one
  is a prefix of the other (word-by-word pop captions grow) or their
  similarity is >= 0.8; the event keeps the LONGEST observed text; short
  OCR flicker gaps (<= 0.5s) don't split an event.

Known blind spots, stated not hidden: emoji cannot be emitted by
dictionary-constrained OCR (dropped/garbled); PP-OCR English models can
merge words ("Thispaper") — word-box-based spacing repair is an S2 item
(rapidocr's return_word_box provides the data). Stylized/animated captions
will produce imperfect text; confidence values keep it honest.

rapidocr + opencv are optional [study] deps, imported lazily; absence is
an honest skip with a warning.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterator

from myzing.schemas import CaptionEvent
from myzing.timing import TimingReviewError, clamp_interval, finite

from . import formats

CONF_THRESHOLD = 0.75
HOOK_FPS = 8.0
SIMILARITY = 0.8
MAX_FLICKER_GAP_S = 0.5

NO_SCORES_WARNING = "OCR backend returned no confidence scores; captions skipped"


class OcrNoScores(RuntimeError):
    """rapidocr returned recognized text without confidence scores (API
    drift, F-08). Confidence gates every line; without scores, silently
    scoring everything 0.0 would turn 'no captions' into a guess — the
    condition must surface as a warning, never as an empty result."""


def sampling_note(duration: float) -> str:
    return (
        f"caption OCR sampled at {HOOK_FPS:.0f} fps in "
        f"0-{formats.hook_window_s(duration):.0f}s, "
        f"{formats.body_fps(duration):.0f} fps after; text between samples "
        "is unobserved"
    )


@dataclass
class Line:
    """One OCR'd text line in one frame."""
    text: str
    score: float
    y_center: float               # 0..1, normalized to frame height
    x_center: float = 0.0         # 0..1, normalized to frame width
    box: tuple[float, float, float, float] | None = None  # normalized x, y, width, height

ROW_BAND = 0.05                   # boxes within ~5% of frame height = one row


@dataclass
class Observation:
    """Everything seen on screen at one sampled time."""
    t: float
    step: float                   # sampling interval at this time
    lines: list[Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Reading order: row-major (y bands, then left-to-right). OCR
        word boxes on one caption line jitter by a few pixels of y; a plain
        y sort scrambles their order, a banded sort does not."""
        ordered = sorted(
            self.lines, key=lambda l: (int(l.y_center / ROW_BAND), l.x_center)
        )
        return " ".join(ln.text for ln in ordered)


@dataclass
class CaptionsResult:
    captions: list[CaptionEvent] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def read_captions(media_path: Path, duration: float, *, local_models_only: bool = False,
                  observations_out: list[Observation] | None = None) -> CaptionsResult:
    result = CaptionsResult(warnings=[sampling_note(duration)])
    if not finite(duration) or duration <= 0:
        result.warnings.append("caption OCR skipped: unknown duration")
        return result
    try:
        if local_models_only:
            from .caption_models import engine as local_engine
            engine, version = local_engine()
            # caption_models already prefixes its version; ocr_backend adds one.
            version = version.removeprefix("rapidocr-")
        else:
            engine, version = _engine()
    except ImportError:
        from myzing.doctor import _install_command
        result.warnings = [
            "caption OCR skipped. rapidocr/onnxruntime not installed. "
            f"Run {_install_command('myzing[study]')}"
        ]
        return result
    except Exception as e:
        result.warnings = [
            f"caption OCR skipped: backend failed to start: {e} - the "
            "package is present but unusable here; run 'zing doctor' for "
            "the environment check"
        ]
        return result

    observations: list[Observation] = []
    errors = 0
    no_scores = False
    try:
        prev_frame = None
        prev_lines: list[Line] = []
        for t, step, frame in _iter_frames(media_path, duration):
            if prev_frame is not None and not _changed(prev_frame, frame):
                lines = prev_lines
            else:
                try:
                    lines = _ocr(engine, frame)
                except OcrNoScores:
                    # F-08: API drift, not a per-frame crash — one honest
                    # warning after the loop, lines treated as unobserved.
                    no_scores = True
                    lines = []
                except Exception:
                    errors += 1
                    lines = []
            observations.append(Observation(t=t, step=step, lines=lines))
            prev_frame, prev_lines = frame, lines
    except Exception as e:
        result.warnings.append(f"caption OCR failed while reading frames: {e}")
        if observations_out is not None:
            observations_out.extend(observations)
        return result

    if no_scores:
        result.warnings.append(NO_SCORES_WARNING)
    if errors:
        result.warnings.append(
            f"caption OCR: {errors} frame(s) failed to OCR and were treated "
            "as empty"
        )
    # A post, title card or caller ID can be the point of a shot. Keep the
    # time-aligned screen separate from the caption track for opt-in callers.
    if observations_out is not None:
        observations_out.extend(observations)
    corrections: list[dict[str, Any]] = []
    result.captions, overlay_notes = cluster_regions(observations, duration, corrections=corrections)
    result.warnings.extend(overlay_notes)
    result.provenance = {
        "ocr_backend": f"rapidocr-{version}",
        "conf_threshold": CONF_THRESHOLD,
        "hook_fps": HOOK_FPS,
        "body_fps": formats.body_fps(duration),
        "hook_window_s": formats.hook_window_s(duration),
        "clustering": "region-tracked v2 (A-Q8)",
    }
    # Only when something was clamped, so unchanged studies stay byte-identical.
    if corrections:
        result.provenance["ocr_interval_corrections"] = corrections
    return result


# -- region tracking (A-Q8) -------------------------------------------------
# One OCR stream carries many text layers (burned captions, watermarks,
# channel labels, scene text). Joining every line per frame conflated them
# — watermark fragments leaked into caption event text on all three real
# videos. Concurrent regions are now tracked independently by vertical
# position; persistent static overlays are excluded from captions and
# reported in warnings instead.
#
# CAPREF separates persistent lines beside changing caption lines before
# blob merging. Same-row HUD/counter contamination remains a known limit;
# see tests/test_overlay_rule_against_labels.py and its calibration fixtures.

BLOB_GAP_Y = 0.07        # y gap that separates two text regions in a frame
TRACK_MATCH_Y = 0.08     # blob-to-track vertical matching distance
OVERLAY_MIN_S = 15.0     # static text at least this old = overlay (short-form)
OVERLAY_MIN_FRACTION = 0.25   # long-form: at least 25% of runtime


@dataclass
class RegionTrack:
    y: float
    observations: list[Observation] = field(default_factory=list)


def _frame_blobs(lines: list[Line]) -> list[tuple[float, list[Line]]]:
    """Group one frame's lines into vertical text regions."""
    blobs: list[tuple[float, list[Line]]] = []
    for line in sorted(lines, key=lambda l: l.y_center):
        if blobs and line.y_center - blobs[-1][1][-1].y_center <= BLOB_GAP_Y:
            blobs[-1][1].append(line)
            blobs[-1] = (
                sum(l.y_center for l in blobs[-1][1]) / len(blobs[-1][1]),
                blobs[-1][1],
            )
        else:
            blobs.append((line.y_center, [line]))
    return blobs


def track_regions(observations: list[Observation]) -> list[RegionTrack]:
    """Split frame-level observations into per-region observation streams."""
    tracks: list[RegionTrack] = []
    for obs in observations:
        for y, blob_lines in _frame_blobs(obs.lines):
            best = None
            best_d = TRACK_MATCH_Y
            for track in tracks:
                d = abs(track.y - y)
                if d < best_d:
                    best, best_d = track, d
            if best is None:
                best = RegionTrack(y=y)
                tracks.append(best)
            best.observations.append(
                Observation(t=obs.t, step=obs.step, lines=blob_lines)
            )
            best.y = 0.7 * best.y + 0.3 * y
    return tracks


def _overlay_threshold_s(duration: float) -> float:
    return max(OVERLAY_MIN_S, OVERLAY_MIN_FRACTION * duration)


def persistent_lines(observations, duration=None):
    """Find static lines beside changing text before vertical blob merging.

    Require six neighbouring texts, or at least four seconds covering half
    the reference beside three neighbours. Coordinates stop repeated speech in a
    different part of the frame from becoming title evidence.
    """
    tracks, by_text = [], {}
    for obs in observations:
        for line in obs.lines:
            key = _normalize(line.text)
            track = next((t for t in by_text.get(key, []) if abs(t['y']-line.y_center) < .02
                          and abs(t['x']-line.x_center) < .04), None)
            if track is None:
                track = dict(text=key, x=line.x_center, y=line.y_center, hits=[], neighbours=set())
                tracks.append(track)
                by_text.setdefault(key, []).append(track)
            track['hits'].append((obs.t, obs.t+obs.step))
            track['neighbours'].update(_normalize(other.text) for other in obs.lines
                if other is not line and .015 < abs(other.y_center-line.y_center) < .2)
    duration = duration or max((o.t + o.step for o in observations), default=0)
    return [t for t in tracks if len(t['hits']) >= 4 and len(t['neighbours']) >= 3
            and sum(b-a for a,b in t['hits']) >= 2
            and (len(t['neighbours']) >= 6
                 or sum(b-a for a,b in t['hits']) >= max(4, duration * .5))]


def is_persistent(line, tracks):
    return any(t['text'] == _normalize(line.text) and abs(t['y']-line.y_center) < .02
               and abs(t['x']-line.x_center) < .04 for t in tracks)


def cluster_regions(
    observations: list[Observation], duration: float, *,
    corrections: list[dict[str, Any]] | None = None,
) -> tuple[list[CaptionEvent], list[str]]:
    """Region-aware clustering: events per concurrent text region, with
    persistent static overlays diverted into warning notes."""
    events: list[CaptionEvent] = []
    notes: list[str] = []
    bounded: list[Observation] = []
    for index, obs in enumerate(observations):
        end = obs.t + obs.step
        try:
            start, stop = clamp_interval(obs.t, end, duration)
        except TimingReviewError as exc:
            notes.append(f"OCR observation {index} at {obs.t!r}-{end!r}s excluded: {exc}")
            continue
        if (start, stop) != (obs.t, end):
            notes.append(f"OCR observation {index} {obs.text!r} clamped from "
                         f"{obs.t:.3f}-{end:.3f}s to {start:.3f}-{stop:.3f}s (media duration)")
            if corrections is not None:
                corrections.append({
                    "version": 1, "observation_index": index, "text": obs.text,
                    "method": "clamped_to_media",
                    "original": {"start": obs.t, "end": end},
                    "corrected": {"start": start, "end": stop},
                })
        bounded.append(replace(obs, t=start, step=stop - start))
    threshold = _overlay_threshold_s(duration)
    static = persistent_lines(bounded, duration)
    if static:
        notes.extend(f"persistent on-screen text excluded from captions before region merging: {t['text']!r}" for t in static)
        bounded = [replace(o, lines=[line for line in o.lines if not is_persistent(line, static)]) for o in bounded]
    for track in track_regions(bounded):
        for event in cluster(track.observations):
            # Event serialization rounds to milliseconds. A duration between
            # millisecond ticks must still be an exact upper bound.
            try:
                start, end = clamp_interval(event.start, event.end, duration)
            except TimingReviewError as exc:
                notes.append(f"OCR event {event.text!r} excluded after rounding: {exc}")
                continue
            if (start, end) != (event.start, event.end):
                notes.append(f"OCR event {event.text!r} clamped to media duration after rounding")
                if corrections is not None:
                    corrections.append({
                        "version": 1, "text": event.text, "method": "clamped_to_media",
                        "original": {"start": event.start, "end": event.end},
                        "corrected": {"start": start, "end": end},
                    })
                event = replace(event, start=start, end=end)
            if event.end - event.start >= threshold:
                notes.append(
                    "persistent on-screen text (likely watermark/label) "
                    f'excluded from captions: "{event.text}" '
                    f"{event.start:.1f}-{event.end:.1f}s at {event.position}"
                )
            else:
                events.append(event)
    events.sort(key=lambda e: (e.start, e.position))
    return events, notes


# -- clustering (pure logic, fully unit-tested) -----------------------------

def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _same_event(a: str, b: str) -> bool:
    """Prefix containment (pop captions grow word by word), identical word
    sets (OCR box order flickers between samples on multi-box regions), or
    fuzzy match."""
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return False
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    if long_.startswith(short):
        return True
    if set(na.split()) == set(nb.split()):
        return True
    return SequenceMatcher(None, na, nb).ratio() >= SIMILARITY


def cluster(observations: list[Observation]) -> list[CaptionEvent]:
    events: list[CaptionEvent] = []
    current: list[Observation] = []
    last_hit_t = 0.0

    def close() -> None:
        if current:
            events.append(_build_event(current))
            current.clear()

    for obs in observations:
        if not obs.text.strip():
            if current and obs.t - last_hit_t > MAX_FLICKER_GAP_S:
                close()
            continue
        if current and not _same_event(_longest_text(current), obs.text):
            close()
        if current and obs.t - last_hit_t > MAX_FLICKER_GAP_S:
            close()
        current.append(obs)
        last_hit_t = obs.t
    close()
    return events


def _longest_text(observations: list[Observation]) -> str:
    return max((o.text for o in observations), key=len)


def _build_event(observations: list[Observation]) -> CaptionEvent:
    last = observations[-1]
    text = _longest_text(observations)
    all_lines = [ln for o in observations for ln in o.lines]
    word_counts = sorted(len(o.text.split()) for o in observations)
    positions = Counter(
        _position_bucket(ln.y_center) for ln in all_lines
    )
    letters = [c for c in text if c.isalpha()]
    return CaptionEvent(
        text=text,
        start=round(observations[0].t, 3),
        end=round(last.t + last.step, 3),
        position=positions.most_common(1)[0][0] if positions else "center",
        all_caps=bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.9,
        words_visible=max(1, word_counts[len(word_counts) // 2]),
        confidence=round(
            sum(ln.score for ln in all_lines) / len(all_lines), 3
        ) if all_lines else 0.0,
    )


def _position_bucket(y_center: float) -> str:
    if y_center < 0.25:
        return "top"
    if y_center < 0.5:
        return "center"
    if y_center < 0.78:
        return "lower"
    return "bottom"


def sample_schedule(duration: float) -> list[tuple[float, float]]:
    """(time, step) pairs: dense over the format's hook window (3s
    short-form / 30s long-form), sparser after (4 fps / 2 fps)."""
    window = formats.hook_window_s(duration)
    body_step = 1.0 / formats.body_fps(duration)
    times: list[tuple[float, float]] = []
    t = 0.0
    while t < duration:
        step = 1.0 / HOOK_FPS if t < window else body_step
        times.append((round(t, 3), step))
        t += step
    return times


# -- seams that touch heavy deps (tests mock these) -------------------------

def _engine():
    from rapidocr import RapidOCR
    from .caption_models import engine
    reader, version = engine(RapidOCR)
    return reader, version.removeprefix("rapidocr-")


def _iter_frames(
    media_path: Path, duration: float
) -> Iterator[tuple[float, float, Any]]:
    """Decode once, yield (time, step, frame) at the sampling schedule.
    Sequential read (CFR guaranteed by ingest), no per-frame seeking."""
    import cv2

    cap = cv2.VideoCapture(str(media_path))
    if not cap.isOpened():
        raise RuntimeError(f"could not open {media_path.name} for frame reads")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        schedule = sample_schedule(duration)
        want = 0
        frame_index = 0
        while want < len(schedule):
            got, frame = cap.read()
            if not got:
                break
            t = frame_index / fps
            frame_index += 1
            if t + 1e-9 >= schedule[want][0]:
                while want + 1 < len(schedule) and t + 1e-9 >= schedule[want + 1][0]:
                    want += 1
                yield schedule[want][0], schedule[want][1], frame
                want += 1
    finally:
        cap.release()


def _changed(prev, cur) -> bool:
    """Cheap gate: has the frame changed enough to re-OCR? (videocr-family
    pattern: count pixels whose delta exceeds a threshold)."""
    import cv2
    import numpy as np

    a = cv2.cvtColor(cv2.resize(prev, (135, 240)), cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(cv2.resize(cur, (135, 240)), cv2.COLOR_BGR2GRAY)
    delta = cv2.absdiff(a, b)
    return int(np.count_nonzero(delta > 25)) > 60


def _ocr(engine, frame) -> list[Line]:
    """Run rapidocr on one frame -> confident Lines with normalized y.

    Raises OcrNoScores when text came back without a matching confidence
    score per line (F-08): the confidence gate cannot run, and defaulting
    scores to 0.0 would silently drop every caption in the video."""
    out = engine(frame)
    boxes = getattr(out, "boxes", None)
    txts = getattr(out, "txts", None)
    scores = getattr(out, "scores", None)
    if boxes is None or txts is None:
        return []
    boxes, txts = list(boxes), list(txts)
    scores = list(scores) if scores is not None else []
    if txts and len(scores) != len(txts):
        raise OcrNoScores(
            f"{len(txts)} recognized line(s) but {len(scores)} confidence "
            "score(s) - rapidocr result API drift"
        )
    height = frame.shape[0] or 1
    width = frame.shape[1] or 1
    lines: list[Line] = []
    for box, txt, score in zip(boxes, txts, scores):
        score = float(score)
        text = str(txt).strip()
        if not text or score < CONF_THRESHOLD:
            continue
        ys = [pt[1] for pt in box]
        xs = [pt[0] for pt in box]
        lines.append(
            Line(
                text=text,
                score=score,
                y_center=(min(ys) + max(ys)) / 2 / height,
                x_center=(min(xs) + max(xs)) / 2 / width,
                box=(min(xs) / width, min(ys) / height,
                     (max(xs) - min(xs)) / width, (max(ys) - min(ys)) / height),
            )
        )
    return lines
