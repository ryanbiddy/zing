"""Sound with no words in the transcript is reported, never passed over in silence."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from myzing.factory import pipeline, source, transcript_sync, wordless
from myzing.factory.judge import Judge

LINE = {"s": 0.0, "e": 5.0, "text": "Thanks for listening."}


def heard(monkeypatch, sounds=(), duration=100.0):
    """Stand in for FFmpeg: loud between each pair of ``sounds`` (episode seconds), quiet elsewhere."""
    calls = []

    def run(*argv, **kwargs):
        argv = [str(a) for a in argv]
        calls.append(argv)
        start, length = (float(argv[argv.index(k) + 1]) for k in ("-ss", "-t"))
        rows = []
        for n in range(int(length / wordless.STEP_S)):
            at = n * wordless.STEP_S
            level = "-12.5" if any(a <= start + at < b for a, b in sounds) else "-inf" if n % 2 else "-61.0"
            rows.append(f"frame:{n}    pts:{n}      pts_time:{at:g}\nlavfi.astats.Overall.Peak_level={level}\n")
        return SimpleNamespace(stdout="".join(rows))
    monkeypatch.setattr(wordless, "run", run)
    monkeypatch.setattr(wordless, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(wordless, "probe_file", lambda media: SimpleNamespace(has_audio=True))
    monkeypatch.setattr(transcript_sync, "duration", lambda media: duration)
    return calls


def test_gaps_cover_the_start_the_middle_and_the_end():
    rows = [{"s": 12, "e": 20}, {"s": 25, "e": 30}, {"s": 28, "e": 29}, {"s": 41, "e": 50}]
    assert wordless.gaps(rows, 60) == [(0.0, 12), (30, 41), (50, 60)]
    assert wordless.gaps([{"s": 0, "e": 51}], 60) == []            # nine seconds is a pause
    assert wordless.gaps([{"s": 0, "e": 70}], 60) == []            # a caption may end after the file
    assert wordless.gaps([], 60) == [(0.0, 60)]


def test_lines_without_words_or_times_do_not_hide_a_gap():
    rows = [{"s": 30, "e": 10}, {"s": 0, "e": 60, "text": " "}, {"s": float("nan"), "e": 5}, {"s": 0, "text": "no end"}, "no",
            {"s": 0, "e": 60, "text": None}]
    assert wordless.gaps(rows, 60) == [(0.0, 60)]
    assert wordless.key(rows) == wordless.key([])


def test_the_outro_after_the_sign_off_is_named(monkeypatch, tmp_path):
    # The shape of the real episode in verify.md: silence, 28 s of outro, a short dip, 49 s more, silence.
    calls = heard(monkeypatch, [(3792.4, 3820.4), (3822.9, 3871.9)], duration=3901.4)
    record = wordless.check(tmp_path / "ep.mp4", [{"s": 0, "e": 3747.4}])
    assert record["stretches"] == [{"start": 3792.4, "end": 3871.9}]
    assert "1:03:12 to 1:04:31" in wordless.message(record)
    assert len(calls) == 1 and calls[0][calls[0].index("-ss") + 1] == "3747.400"      # only the gap is decoded


@pytest.mark.parametrize("sounds,expected", [
    ([(5, 100)], [{"start": 5.0, "end": 100.0}]),
    ([], []),
    ([(95, 97.5)], []),                                                                # a cough
    ([(0, 15), (35, 100)], [{"start": 5.0, "end": 15.0}, {"start": 35.0, "end": 100.0}]),
])
def test_only_sound_is_reported(monkeypatch, tmp_path, sounds, expected):
    heard(monkeypatch, sounds)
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
    calls = heard(monkeypatch, [(5, 100)])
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


def make(path, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:size=64x64:rate=5:duration=70",
                    *args, str(path)], check=True)
    return path


def tone(seconds, silent="0"):
    return ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds},volume=0:enable='{silent}'"]


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg not installed")
@pytest.mark.parametrize("name,args,rows,expected", [
    ("ep.mp4", tone(70, "between(t,20,40)+gte(t,55)"), [{"s": 0, "e": 19.8}], (40, 55)),
    ("ends-early.mp4", tone(15), [{"s": 0, "e": 15}], None),
    ("ends-quiet.mp4", tone(25, "gte(t,10)"), [{"s": 0, "e": 10}], None),
    ("starts-late.mp4", ["-itsoffset", "20", *tone(50)], [{"s": 20, "e": 70}], None),
    ("offset.mkv", [*tone(70, "lt(t,15)+gte(t,30)"), "-output_ts_offset", "50"], [], (15, 30)),
    ("title.mp4", [*tone(70), "-metadata", "title=silence_start: 0", "-metadata", "comment=Peak_level=-90"], [], (0, 70)),
    ("mute.mp4", ["-an"], [{"s": 0, "e": 5}], None),
])
def test_real_files(tmp_path, name, args, rows, expected):
    found = wordless.check(make(tmp_path / name, *args), rows)["stretches"]
    if expected is None:
        assert found == []
    else:
        assert len(found) == 1
        assert (found[0]["start"], found[0]["end"]) == pytest.approx(expected, abs=.6)


def test_a_missing_file_is_a_failed_scan(tmp_path):
    assert "error" in wordless.check(tmp_path / "missing.mp4", [LINE])


def test_a_failed_scan_never_stops_the_run_and_is_tried_again(monkeypatch, tmp_path):
    d, said = project(tmp_path), []
    monkeypatch.setattr(transcript_sync, "duration", lambda media: 1 / 0)
    assert pipeline.run(d, Judge(d), say=said.append)["state"] == "waiting"
    assert "could not check" in said[-1] and pipeline.status(d)["warnings"] == [said[-1]]
    heard(monkeypatch)
    pipeline.run(d, Judge(d), say=said.append)
    assert pipeline.status(d)["warnings"] == []


def test_a_failed_scan_is_tried_again_after_the_scout(monkeypatch, tmp_path):
    d, said = project(tmp_path), []
    monkeypatch.setattr(transcript_sync, "duration", lambda media: 1 / 0)
    pipeline.run(d, Judge(d), say=said.append)
    pipeline._write(d / "moments.json", {"moments": [], "scouted": True})
    calls = heard(monkeypatch, [(50, 70)])
    good = (d / "transcript.json").read_text(encoding="utf-8")
    for text in ("{corrupt", "7"):                        # nothing to compare with: leave the old note, never stop
        (d / "transcript.json").write_text(text, encoding="utf-8")
        assert pipeline._moments(d, Judge(d), tmp_path / "ep.mp4", pipeline._read(d / "factory.json"), said.append) == []
    (d / "transcript.json").write_text(good, encoding="utf-8")
    assert not calls
    pipeline._moments(d, Judge(d), tmp_path / "ep.mp4", pipeline._read(d / "factory.json"), said.append)
    assert len(calls) == 1 and "0:50 to 1:10" in said[-1] and pipeline.status(d)["warnings"] == [said[-1]]
    (d / "wordless.json").unlink()                        # a project scouted before this check has no record
    pipeline._moments(d, Judge(d), tmp_path / "ep.mp4", pipeline._read(d / "factory.json"), said.append)
    assert len(calls) == 1


@pytest.mark.parametrize("text", ["{corrupt", '"hi"', "[]", '{"stretches": 5}', '{"stretches": [{"start": 1}]}'])
def test_a_damaged_record_stops_nothing(monkeypatch, tmp_path, text):
    heard(monkeypatch, [(50, 70)])
    d = project(tmp_path)
    pipeline.run(d, Judge(d), say=lambda line: None)
    row = json.loads((d / "wordless.json").read_text(encoding="utf-8"))
    if text.startswith("{\"s"):
        text = json.dumps({**row, **json.loads(text)})
    (d / "wordless.json").write_text(text, encoding="utf-8")
    assert pipeline.status(d)["warnings"] == []
    assert pipeline.run(d, Judge(d), say=lambda line: None)["state"] == "waiting"
    assert "0:50 to 1:10" in pipeline.status(d)["warnings"][0]       # scanned again


def test_a_damaged_transcript_does_not_break_status(monkeypatch, tmp_path):
    heard(monkeypatch, [(50, 70)])
    d = project(tmp_path)
    pipeline.run(d, Judge(d), say=lambda line: None)
    for text in ("{corrupt", '["hello"]', '[{"s": 0}]', "7"):
        (d / "transcript.json").write_text(text, encoding="utf-8")
        assert pipeline.status(d)["warnings"] == []


def test_agents_and_the_dashboard_get_the_warning(monkeypatch, tmp_path):
    from myzing import mcp_server
    from myzing.factory import serve
    heard(monkeypatch, [(50, 70)])
    d, said = project(tmp_path), []
    pipeline.run(d, Judge(d), say=said.append)
    assert said and mcp_server.h_factory_status(str(d))["warnings"] == said
    assert serve.Studio(d).state()["warnings"] == said


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg not installed")
def test_the_scan_never_follows_a_playlist_to_another_file(tmp_path):
    make(tmp_path / "clip.mp4", *tone(70))
    fake = tmp_path / "ep.mp4"
    fake.write_text("ffconcat version 1.0\nfile clip.mp4\n", encoding="utf-8")
    with pytest.raises(subprocess.CalledProcessError):
        wordless.sound(fake, 0, 70)
