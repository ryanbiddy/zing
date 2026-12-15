"""Read local ffprobe metadata without normalizing or downloading media."""

from __future__ import annotations

import json
import math
import re
from fractions import Fraction
from pathlib import Path

from myzing.study import proc
from .models import Probe, Rational


MEDIA_EXTENSIONS = frozenset({
    ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mpg", ".mpeg",
    ".m2v", ".mts", ".m2ts", ".ts", ".vob", ".wmv", ".asf", ".flv",
    ".3gp", ".3g2", ".ogv", ".ogg", ".mxf", ".mp3", ".wav", ".m4a",
    ".aac", ".flac", ".opus", ".aif", ".aiff", ".wma",
})
STILL_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif", ".gif"})


def skipped_stills_notice(count):
    return f"Skipped {count} still {'image' if count == 1 else 'images'}; Studio cuts video clips."


# Exclude reference-following formats (concat, HLS, DASH, SDP, image2, ...),
# even when a playlist has been renamed to an allowed media extension.
MEDIA_DEMUXERS = (
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegvideo,mpegts,"
    "asf,flv,ogg,mxf,mp3,wav,aac,flac,aiff"
)


def unsupported_extension(path: Path) -> str | None:
    if path.suffix.lower() not in MEDIA_EXTENSIONS:
        return f"Unsupported media extension {path.suffix or '(none)'!r}; file was not probed."
    return None


def _number(value) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (ValueError, TypeError):
        return None


def _rate(value) -> Fraction | None:
    try:
        rate = Fraction(str(value))
        return rate if rate > 0 else None
    except (ValueError, ZeroDivisionError):
        return None


def parse_probe(data: dict) -> Probe:
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    width, height = video.get("width"), video.get("height")
    rotation = _number(video.get("tags", {}).get("rotate")) or 0.0
    for side in video.get("side_data_list", []):
        angle = _number(side.get("rotation"))
        if angle is not None:
            rotation = angle
            break
    display_width, display_height = width, height
    if abs(rotation) % 180 == 90:
        display_width, display_height = height, width
    orientation = None
    if display_width and display_height:
        orientation = ("square" if display_width == display_height else
                       "landscape" if display_width > display_height else "portrait")
    avg = _rate(video.get("avg_frame_rate"))
    nominal = _rate(video.get("r_frame_rate"))
    rate = avg or nominal
    duration = video_duration(video, fmt)
    flags, notes = [], []
    if not video or not width or not height:
        flags.append("no_video")
    if duration is None or duration <= 0:
        flags.append("unknown_duration")
    if rate is None:
        flags.append("unknown_fps")
    if avg and nominal and abs(avg - nominal) / nominal > Fraction(1, 100):
        flags.append("vfr_suspected")
        notes.append("Average and nominal frame rates differ; frame timestamps have not been checked.")
    else:
        notes.append("Stream metadata alone does not establish constant frame rate.")
    # Inspect every video stream; a secondary HDR stream must not disappear.
    for stream in streams:
        if stream.get("codec_type") != "video":
            continue
        transfer = str(stream.get("color_transfer", "")).lower()
        side_types = " ".join(str(s.get("side_data_type", "")).lower()
                              for s in stream.get("side_data_list", []))
        if (transfer in {"smpte2084", "arib-std-b67"}
                or any(s in side_types for s in ("mastering display", "content light", "dovi"))):
            flags.append("hdr")
        tags = {**fmt.get("tags", {}), **stream.get("tags", {})}
        # Only explicit metadata, never a guess from the image or bit depth.
        profiles = " ".join(str(v).lower() for k, v in tags.items()
                            if any(word in k.lower() for word in ("gamma", "transfer", "profile", "log")))
        if transfer in {"log", "log_sqrt"} or "log" in profiles:
            flags.append("log")
    if not any(flag in flags for flag in ("hdr", "log")):
        notes.append("No explicit LOG/HDR tag found; untagged camera profiles remain unknown.")
    # ffprobe's input filename is redundant and would defeat project portability.
    fmt = {k: v for k, v in fmt.items() if k != "filename"}
    return Probe(
        duration=duration, streams=streams, format=fmt, width=width, height=height,
        rotation=rotation, fps=Rational(rate.numerator, rate.denominator) if rate else None,
        has_audio=any(s.get("codec_type") == "audio" for s in streams),
        orientation=orientation, flags=sorted(set(flags)), notes=notes,
    )


def video_duration(video, fmt):
    """Picture duration, excluding audio/container padding at the tail."""
    ticks, base = _number(video.get("duration_ts")), _rate(video.get("time_base"))
    frames, rate = _number(video.get("nb_frames")), _rate(video.get("avg_frame_rate"))
    # A broken muxer can report one time-base tick for many full frames.
    if ticks is not None and ticks > 0 and base and (not rate or ticks * base >= 1 / rate):
        return float(ticks * base)
    if frames is not None and frames > 0 and rate:
        return float(frames / rate)
    if (duration := _number(video.get("duration"))) is not None and duration > 0:
        return duration
    # Matroska and WebM often expose only a per-track clock tag. The
    # container clock can continue well after the last picture.
    tags = video.get("tags", {})
    stamp = tags.get("DURATION", tags.get("duration"))
    if isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,6}:[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,12})?", stamp):
        h, m, s = stamp.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    return _number(fmt.get("duration"))


def probe_file(path: Path) -> Probe:
    unsupported = unsupported_extension(path)
    if unsupported:
        raise proc.MediaError(unsupported)
    result = proc.run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file",
        "-format_whitelist", MEDIA_DEMUXERS,
        "-enable_drefs", "0", "-use_absolute_path", "0",
        "-show_streams", "-show_format", "-of", "json", str(path),
    ], timeout=120)
    if result.returncode:
        raise proc.MediaError(f"Cannot probe {path}: {proc.tail(result.stderr)}")
    try:
        return parse_probe(json.loads(result.stdout))
    except (ValueError, TypeError, AttributeError) as exc:
        raise proc.MediaError(f"Invalid ffprobe metadata for {path}: {exc}") from exc
