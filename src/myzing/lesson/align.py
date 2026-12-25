"""Align a single local recording, interpolating missed words between their neighbours."""

import difflib
import json
import os
import re
import tempfile
import wave
from pathlib import Path

from myzing.factory.tools import ffmpeg, run
from myzing.study.proc import MEDIA_DEMUXERS
from . import LessonError


def align(directory, lesson, recording, human):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise LessonError(
            "Take alignment needs faster-whisper. Install myzing[study] or supply line WAVs."
        ) from exc
    with tempfile.TemporaryDirectory(dir=directory, prefix=".lesson-take-") as tmp:
        d = Path(tmp)
        wav = d / "narration.wav"
        run(
            ffmpeg(),
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-format_whitelist",
            MEDIA_DEMUXERS,
            "-i",
            Path(recording).resolve(),
            "-ac",
            1,
            "-ar",
            48000,
            "-af",
            "highpass=f=70,afftdn=nr=10:nf=-45,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-c:a",
            "pcm_s16le",
            wav,
            capture_output=True,
        )
        with wave.open(str(wav)) as audio:
            dur = audio.getnframes() / audio.getframerate()

        def norm(w):
            return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'"))

        try:
            model = WhisperModel(
                os.environ.get("ZING_WHISPER_MODEL", "small.en"),
                device="cpu",
                compute_type="int8",
                local_files_only=True,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise LessonError(
                "Alignment needs a local Whisper model. Set ZING_WHISPER_MODEL to its directory."
            ) from exc
        segs, _ = model.transcribe(str(d / "narration.wav"), word_timestamps=True, vad_filter=False)
        heard = [(norm(w.word), w.start, w.end) for s in segs for w in (s.words or []) if norm(w.word)]

        script = []  # (beat index, line index, word index, normalized word)
        for bi, b in enumerate(lesson["beats"]):
            for li, line in enumerate(b["lines"]):
                for wi, w in enumerate(line["text"].split()):
                    script.append((bi, li, wi, norm(w)))
        times = [None] * len(script)
        sm = difflib.SequenceMatcher(a=[s[3] for s in script], b=[h[0] for h in heard], autojunk=False)
        for blk in sm.get_matching_blocks():
            for k in range(blk.size):
                times[blk.a + k] = (heard[blk.b + k][1], heard[blk.b + k][2])
        matched = sum(t is not None for t in times)
        # fill the gaps evenly between the known neighbours
        i = 0
        while i < len(times):
            if times[i] is None:
                j = i
                while j < len(times) and times[j] is None:
                    j += 1
                lo = times[i - 1][1] if i else 0.0
                hi = times[j][0] if j < len(times) else dur
                step = (hi - lo) / (j - i)
                for k in range(i, j):
                    times[k] = (lo + step * (k - i), lo + step * (k - i + 1))
                i = j
            else:
                i += 1

        beats, n = [], 0
        for bi, b in enumerate(lesson["beats"]):
            lines = []
            for li, line in enumerate(b["lines"]):
                ws = line["text"].split()
                tw = times[n : n + len(ws)]
                n += len(ws)
                lines.append(
                    {
                        "text": line["text"],
                        "start": round(tw[0][0], 3),
                        "end": round(tw[-1][1], 3),
                        "words": [{"w": w, "s": round(s, 3), "e": round(e, 3)} for w, (s, e) in zip(ws, tw)],
                    }
                )
            beats.append({"id": b["id"], "start": lines[0]["start"], "lines": lines})
        for x, y in zip(beats, beats[1:]):
            x["end"] = y["start"]
        beats[-1]["end"] = beats[-1]["lines"][-1]["end"]

        if not matched:
            raise LessonError("No script words matched the recording. Check the take against the script.")
        outro = lesson.get("outro", 5)
        run(
            ffmpeg(),
            "-v",
            "error",
            "-i",
            wav,
            "-af",
            f"apad=pad_dur={outro}",
            d / "padded.wav",
            capture_output=True,
        )
        timings = {
            "duration": round(dur + outro, 3),
            "outro_start": beats[-1]["end"],
            "beats": beats,
            "provider": "take",
            "synthetic": not human,
            "matched_words": matched,
            "script_words": len(script),
        }
        if matched / len(script) < 0.85:
            timings["notes"] = ["Under 85% of words matched. Review the timing against the take."]
        (d / "timings.json").write_text(json.dumps(timings, indent=1), encoding="utf-8")
        (d / "padded.wav").replace(directory / "narration.wav")
        (d / "timings.json").replace(directory / "timings.json")
        return timings
