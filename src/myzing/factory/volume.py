"""Bring a clip's sound to the level social video usually plays at."""
from __future__ import annotations

import subprocess
from pathlib import Path

from myzing.audio.loudness import parse_ebur128, recommend_gain
from myzing.audio.media import AudioError
from myzing.audio.models import Loudness

from .tools import FactoryError, ffmpeg, run

TARGET = -14.0      # LUFS over the whole clip
PEAK = -1.5         # dBTP before AAC, which can add a little
MOST = 20.0         # dB; more than this mostly lifts the room's noise
CLOSE = .5          # LU from the target that nobody hears


def measure(source: Path, chain: str, duration: float) -> Loudness:
    """How loud ``source`` is after ``chain``."""
    try:
        done = run(ffmpeg(), "-nostdin", "-hide_banner", "-nostats", "-i", source, "-map", "0:a:0", "-vn", "-af",
                   f"{chain},atrim=end={duration:.3f},ebur128=peak=true:framelog=verbose", "-f", "null", "-", capture_output=True)
        return parse_ebur128(done.stderr.decode("utf-8", errors="replace"))
    except subprocess.CalledProcessError as exc:
        reason = (exc.stderr or b"").decode("utf-8", errors="replace").strip()[-600:]
    except AudioError as exc:
        reason = str(exc)
    raise FactoryError(f"could not measure the sound of {source.parent.name}/{source.name}; "
                       f"check that the episode has sound there\n{reason}")


def level(source: Path, chain: str, duration: float) -> str:
    """``chain`` with the gain, and a limiter if peaks need one, that bring it to TARGET.

    Limiting lowers the loudness, so the result is measured and the gain raised
    again, by 3 dB at most: a clip a little under the target sounds better than
    a flattened one. A silent clip is left alone."""
    start = measure(source, chain, duration)
    if start.integrated_lufs is None or start.true_peak_dbtp is None:
        return chain
    if abs(TARGET - start.integrated_lufs) <= CLOSE and start.true_peak_dbtp <= PEAK:
        return chain
    first = gain = min(MOST, TARGET - start.integrated_lufs)
    while True:
        leveled = f"{chain},{recommend_gain(start, target_lufs=min(-5, start.integrated_lufs + gain), target_dbtp=PEAK).ffmpeg_filter}"
        now = measure(source, leveled, duration).integrated_lufs
        if now is None or TARGET - now <= CLOSE or gain >= min(MOST, first + 3):
            return leveled
        gain = min(MOST, first + 3, gain + TARGET - now)
