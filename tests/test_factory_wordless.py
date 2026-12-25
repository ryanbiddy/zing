"""Sound with no words in the transcript is reported, never passed over in silence."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from myzing.factory import pipeline, source, transcript_sync, wordless
from myzing.factory.judge import Judge

LINE = {"s": 0.0, "e": 5.0, "text": "Thanks for listening."}


def heard(monkeypatch, log="", duration=100.0):
    calls = []

    def run(*argv, **kwargs):
        calls.append([str(a) for a in argv])
        return SimpleNamespace(stderr=log)
    monkeypatch.setattr(wordless, "run", run)
    monkeypatch.setattr(wordless, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(transcript_sync, "duration", lambda media: duration)
    return calls


def test_gaps_cover_the_start_the_middle_and_the_end():
    rows = [{"s": 12, "e": 20}, {"s": 25, "e": 30}, {"s": 28, "e": 29}, {"s": 41, "e": 50}]
    assert wordless.gaps(rows, 60) == [(0.0, 12), (30, 41), (50, 60)]
    assert wordless.gaps([{"s": 0, "e": 51}], 60) == []            # nine seconds is a pause
    assert wordless.gaps([{"s": 0, "e": 70}], 60) == []            # a caption may end after the file
    assert wordless.gaps([], 60) == [(0.0, 60)]


def test_the_outro_after_the_sign_off_is_named(monkeypatch, tmp_path):
    # The levels of the real episode in verify.md: silence, 28 s of outro, a short dip, 49 s more, silence.
    log = ("silence_start: 0\nsilence_end: 44.7 | silence_duration: 44.7\nsilence_start: 72.8\n"
           "silence_end: 75.5 | silence_duration: 2.7\nsilence_start: 124.6\nsilence_end: 154.0 | silence_duration: 29.4\n")
    calls = heard(monkeypatch, log, duration=3901.4)
    record = wordless.check(tmp_path / "ep.mp4", [{"s": 0, "e": 3747.4}])
    assert record["stretches"] == [{"start": 3792.1, "end": 3872.0}]
    assert "1:03:12 to 1:04:32" in wordless.message(record)
    assert len(calls) == 1 and calls[0][calls[0].index("-ss") + 1] == "3747.400"      # only the gap is decoded


@pytest.mark.parametrize("log,expected", [
    ("", [{"start": 5.0, "end": 100.0}]),                                              # never silent
    ("silence_start: 0\nsilence_end: 95\n", []),
    ("silence_start: 0\n", []),                                                        # silent to the end, no closing mark
    ("silence_start: -0.01\nsilence_end: 90\nsilence_start: 92.9\n", []),              # 2.9 s of sound
    ("silence_start: 10\nsilence_end: 30\n", [{"start": 5.0, "end": 15.0}, {"start": 35.0, "end": 100.0}]),
])
def test_only_sound_is_reported(monkeypatch, tmp_path, log, expected):
    heard(monkeypatch, log)
    assert wordless.check(tmp_path / "ep.mp4", [LINE])["stretches"] == expected


def test_a_scan_that_fails_is_not_a_clean_result(monkeypatch, tmp_path):
    heard(monkeypatch)

    def broken(*argv, **kwargs):
        raise subprocess.CalledProcessError(1, "ffmpeg", stderr="matches no streams")
    monkeypatch.setattr(wordless, "run", broken)
    record = wordless.check(tmp_path / "ep.mp4", [LINE])
    assert "stretches" not in record and "no streams" in record["error"]
    assert "could not check" in wordless.message(record)


def test_a_long_list_is_counted_not_cut_off():
    rows = [{"start": i * 60.0, "end": i * 60 + 20.0} for i in range(7)]
    assert "3:00 to 3:20 and 3 more." in wordless.message({"stretches": rows})
    assert wordless.message({"stretches": []}) is None


def test_one_line_never_spans_a_long_pause():
    words = [{"w": "Thanks", "s": 0, "e": 1}, {"w": "all", "s": 1, "e": 2}, {"w": "Welcome", "s": 80, "e": 81},
             {"w": "back.", "s": 81, "e": 82}]
    assert source.segments_from_words(words) == [{"s": 0, "e": 2, "text": "Thanks all"},
                                                {"s": 80, "e": 82, "text": "Welcome back."}]


def project(tmp_path):
    media = tmp_path / "ep.mp4"
    media.write_bytes(b"video")
    captions = tmp_path / "ep.srt"
    captions.write_text("1\n00:00:00,000 --> 00:00:05,000\nThanks for listening.\n", encoding="utf-8")
    d = tmp_path / "ep"
    pipeline.init(d, media, transcript=captions, name="Ep", no_sync_check=True)
    return d


def test_run_says_it_once_and_status_keeps_it(monkeypatch, tmp_path):
    calls = heard(monkeypatch)
    d, said = project(tmp_path), []
    assert pipeline.status(d)["warnings"] == []
    for _ in range(2):                                    # the run stops for the scout's answer, then is resumed
        assert pipeline.run(d, Judge(d), say=said.append)["state"] == "waiting"
    notes = [s for s in said if "no words" in s]
    assert len(notes) == 1 and "0:05 to 1:40" in notes[0] and len(calls) == 1
    assert pipeline.status(d)["warnings"] == notes

    # Another transcript, with a line there: the old warning is not repeated.
    rows = [LINE, {"s": 6.0, "e": 99.0, "text": "Welcome to space."}]
    (d / "transcript.json").write_text(json.dumps(rows), encoding="utf-8")
    assert pipeline.status(d)["warnings"] == []


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg not installed")
def test_real_audio_after_the_last_line(tmp_path):
    media = tmp_path / "ep.mp4"                           # 0-20 tone, 20-40 silence, 40-55 tone, 55-70 silence
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:size=64x64:rate=5:duration=70",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=70",
                    "-af", "volume=0:enable='between(t,20,40)+gte(t,55)'", "-shortest", str(media)], check=True)
    found = wordless.check(media, [{"s": 0, "e": 19.8, "text": "Goodbye."}])["stretches"]
    assert len(found) == 1
    assert found[0]["start"] == pytest.approx(40, abs=.3) and found[0]["end"] == pytest.approx(55, abs=.3)
    assert "error" in wordless.check(tmp_path / "missing.mp4", [LINE])


def test_a_failed_scan_never_stops_the_run_and_is_tried_again(monkeypatch, tmp_path):
    d, said = project(tmp_path), []
    monkeypatch.setattr(transcript_sync, "duration", lambda media: 1 / 0)
    assert pipeline.run(d, Judge(d), say=said.append)["state"] == "waiting"
    assert "could not check" in said[-1] and pipeline.status(d)["warnings"] == [said[-1]]
    heard(monkeypatch, "silence_start: 0\n")
    pipeline.run(d, Judge(d), say=said.append)
    assert pipeline.status(d)["warnings"] == []
