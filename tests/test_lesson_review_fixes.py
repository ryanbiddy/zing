"""Regressions from the independent review of zing lesson (pass 2)."""

import json
import os
import sys
import threading
import time
import types
import wave
from pathlib import Path

import pytest

from myzing import mcp_server
from myzing.lesson import LessonError, align, contract, jobs, render, theme, voice
from test_lesson import example, line_files, save, setup_files, skit


def problems(directory):
    return str(contract.check(directory)["problems"])


def payoff(lesson):
    return lesson["beats"][-1]["lines"][0]


# 1. `say` is what the viewer hears, so the plain-words rules read it.


def test_say_that_changes_the_words_fails(tmp_path):
    _, lesson = setup_files(tmp_path)
    payoff(lesson).update(
        text="Push the cart.", say="Antidisestablishmentarianism metabolizes the epistemological paradigm."
    )
    save(tmp_path, "lesson", lesson)
    found = problems(tmp_path)
    assert "say" in found and "antidisestablishmentarianism" in found


def test_say_hard_words_and_sentence_length_are_checked(tmp_path):
    plan, lesson = setup_files(tmp_path)
    payoff(lesson).update(text="You push the 3D cart home.", say="You push the three dimensional cart home.")
    save(tmp_path, "lesson", lesson)
    assert "dimensional" in problems(tmp_path)
    plan["plain_ok"] = ["dimensional"]
    save(tmp_path, "plan", plan)
    assert contract.check(tmp_path)["valid"]
    payoff(lesson).update(
        text="Chip makers need 18 times the researchers they did in the 1970s, just to keep the same pace.",
        say="Chip makers need eighteen times the researchers they did in the nineteen seventies, just to keep "
        "the same pace.",
    )
    save(tmp_path, "lesson", lesson)
    assert "19-word sentence" in problems(tmp_path)


def test_say_sets_the_reading_grade(tmp_path):
    _, lesson = setup_files(tmp_path)
    payoff(lesson)["text"] = "You can push it home in 2025."
    save(tmp_path, "lesson", lesson)
    written = contract.check(tmp_path)["metrics"]["reading_grade"]
    payoff(lesson)["say"] = "You can push it home in twenty twenty-five."
    save(tmp_path, "lesson", lesson)
    assert contract.check(tmp_path)["metrics"]["reading_grade"] > written


@pytest.mark.parametrize(
    "text,say",
    [
        ("OpenAI's cheaper AI, Sol, costs $2 per million.", "Open A I's cheaper A I, Sol, costs two dollars per million."),
        ("Hackers got into 1Password, a big password app.", "Hackers got into One Password, a big password app."),
        ("A math expert, I. J. Good, named it in 1965.", "A math expert, I J Good, named it in nineteen sixty-five."),
        ("Apple made a deal with the BBC.", "Apple made a deal with the B B C."),
        ("The cat sat on the same.", "The cat sat on the, same."),
    ],
)
def test_say_may_spell_out_numbers_and_names(tmp_path, text, say):
    plan, lesson = setup_files(tmp_path)
    plan["plain_ok"] = ["million"]
    save(tmp_path, "plan", plan)
    payoff(lesson).update(text=text, say=say)
    save(tmp_path, "lesson", lesson)
    assert contract.check(tmp_path)["valid"], problems(tmp_path)


@pytest.mark.parametrize(
    "say",
    [
        "You can pull it home.",  # a different word
        "You can it push home.",  # a different order
        "You can push it home to the big red shop.",  # more than two added words
        "You can push it.",  # a dropped word
    ],
)
def test_say_must_keep_the_caption_words(tmp_path, say):
    _, lesson = setup_files(tmp_path)
    payoff(lesson)["say"] = say
    save(tmp_path, "lesson", lesson)
    assert "say" in problems(tmp_path)


# 2. Everyday words are whole words, at least two of three or more letters.


def test_everyday_words_match_whole_words(tmp_path):
    plan, lesson = setup_files(tmp_path)
    lesson["beats"][0]["lines"][0]["text"] = "Can you lift the baggage at the workshop?"
    save(tmp_path, "lesson", lesson)
    found = problems(tmp_path)
    assert "never says" in found and "bag" in found and "shop" in found


@pytest.mark.parametrize("words", ["a", "bag a", "to of"])
def test_everyday_words_need_two_real_words(words):
    plan, _ = example()
    plan["everyday_words"] = words
    assert "everyday_words" in str(contract.plan_errors(plan))


# 3. Combining marks, ladder names before their term, and the kept topic exemption.


def test_combining_marks_do_not_split_hard_words(tmp_path):
    _, lesson = setup_files(tmp_path)
    payoff(lesson)["text"] = "You can push the informátion home."
    save(tmp_path, "lesson", lesson)
    assert "information" in problems(tmp_path)


def escalator(tmp_path):
    plan, lesson = example()
    plan["ladder"][1]["name"] = "ESCALATOR"
    lesson["terms"] = ["BAGS", "ESCALATOR"]
    term = lesson["beats"][2]["lines"][1]
    term.update(text="That is the escalator.")
    term["ops"][0]["text"] = "ESCALATOR"
    setup_files(tmp_path, (plan, lesson))
    return lesson


def test_ladder_name_is_plain_only_from_its_term(tmp_path):
    lesson = escalator(tmp_path)
    payoff(lesson)["text"] = "You can ride the escalator home."
    save(tmp_path, "lesson", lesson)
    assert contract.check(tmp_path)["valid"], problems(tmp_path)
    lesson["beats"][0]["lines"][0]["text"] = "Can you lift the bag up the escalator at the shop?"
    save(tmp_path, "lesson", lesson)
    assert "escalator" in problems(tmp_path)


def test_topic_words_stay_plain_everywhere(tmp_path):
    _, lesson = setup_files(tmp_path)
    lesson["topic"] = "Metabolism"
    lesson["beats"][0]["lines"][0]["text"] = "Can metabolism lift the bag at the shop?"
    save(tmp_path, "lesson", lesson)
    assert contract.check(tmp_path)["valid"], problems(tmp_path)


# 4. The limit stays 6.5 and the message says so.


def test_reading_grade_limit_is_six_and_a_half(tmp_path):
    plan, lesson = setup_files(tmp_path)
    payoff(lesson)["text"] = "Open paper after under better dogs run to the bed."
    save(tmp_path, "lesson", lesson)
    assert contract.check(tmp_path)["valid"]
    plan["plain_ok"] = ["metabolism"]
    save(tmp_path, "plan", plan)
    payoff(lesson)["text"] = " ".join(["metabolism"] * 16) + "."
    save(tmp_path, "lesson", lesson)
    found = problems(tmp_path)
    assert "6.5 or lower" in found and "6 or lower" not in found


# 6. After timings exist, the line after a term starts 0.9 s after it ends.


def term_gap_lesson(tmp_path):
    _, lesson = setup_files(tmp_path)
    voice.generate(tmp_path, lines_dir=line_files(tmp_path, lesson, 7))
    assert contract.check(tmp_path)["valid"]
    return json.loads((tmp_path / "timings.json").read_text(encoding="utf-8"))


def test_measured_term_gap(tmp_path):
    t = term_gap_lesson(tmp_path)
    term_line, after = t["beats"][1]["lines"][1], t["beats"][2]["lines"][0]
    assert after["start"] - term_line["end"] >= 0.9
    term_line["end"] = round(after["start"] - 0.1, 3)
    save(tmp_path, "timings", t)
    assert "0.9" in problems(tmp_path) and "r0 line 2" in problems(tmp_path)


# 7. Only an explicit --human run can remove the AI-voice credit.


def voiced(tmp_path, **options):
    _, lesson = setup_files(tmp_path, skit())
    voice.generate(tmp_path, lines_dir=line_files(tmp_path, lesson, 5), **options)
    return json.loads((tmp_path / "timings.json").read_text(encoding="utf-8"))


def test_hand_edited_synthetic_keeps_ai_credit(tmp_path):
    t = voiced(tmp_path)
    t["synthetic"] = False
    save(tmp_path, "timings", t)
    report = contract.check(tmp_path)
    assert report["valid"] and "AI" in str(report["warnings"])
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is False


def test_human_flag_marker_follows_the_narration(tmp_path):
    voiced(tmp_path, human=True)
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is True
    with wave.open(str(tmp_path / "narration.wav"), "rb") as audio:
        params, frames = audio.getparams(), bytearray(audio.readframes(audio.getnframes()))
    frames[0] ^= 1
    with wave.open(str(tmp_path / "narration.wav"), "wb") as audio:
        audio.setparams(params)
        audio.writeframes(bytes(frames))
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is False
    voiced(tmp_path, human=True)
    voiced(tmp_path)
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is False
    assert not (tmp_path / voice.HUMAN_MARKER).exists()


def test_stage_defaults_to_the_ai_credit():
    from myzing.lesson import data_path

    page = data_path("lesson.html").read_text(encoding="utf-8")
    assert "timings.human_voice === true" in page and "timings.synthetic !== false" not in page


# 8. Theme fonts stay under the theme folder, below 10 MB.


@pytest.mark.parametrize("where", ["absolute", "parent"])
def test_theme_fonts_stay_beside_the_theme(tmp_path, where):
    folder = tmp_path / "theme"
    folder.mkdir()
    outside = tmp_path / "secret.ttf"
    outside.write_bytes(b"\0" * 64)
    value = str(outside) if where == "absolute" else "../secret.ttf"
    (folder / "theme.json").write_text(json.dumps({"fonts": {"display": value}}), encoding="utf-8")
    with pytest.raises(LessonError, match="inside the theme folder"):
        theme.load(folder / "theme.json")


def test_theme_font_size_cap(tmp_path):
    (tmp_path / "fonts").mkdir()
    with (tmp_path / "fonts" / "huge.ttf").open("wb") as handle:
        handle.truncate(10 * 1024 * 1024 + 1)
    (tmp_path / "theme.json").write_text(json.dumps({"fonts": {"body": "fonts/huge.ttf"}}), encoding="utf-8")
    with pytest.raises(LessonError, match="10 MB"):
        theme.load(tmp_path / "theme.json")
    anton = theme.data_path().parent / "fonts" / "Anton-Regular.ttf"
    (tmp_path / "fonts" / "huge.ttf").write_bytes(anton.read_bytes())
    assert theme.load(tmp_path / "theme.json")["fonts"]["body"].startswith("data:font/ttf;base64,")


# 9. Gaps and the outro have caps; arithmetic failures become lesson errors.


@pytest.mark.parametrize(
    "change,match",
    [
        (lambda l: l["beats"][0]["lines"][0].update(gap=5.01), "line gap"),
        (lambda l: l["beats"][0].update(gap=1000000), "beat gap"),
        (lambda l: l.update(outro=30.5), "outro"),
        (lambda l: l.update(outro=1e308), "outro"),
    ],
)
def test_gap_and_outro_caps(tmp_path, change, match):
    _, lesson = setup_files(tmp_path)
    change(lesson)
    save(tmp_path, "lesson", lesson)
    assert match in problems(tmp_path)


@pytest.mark.parametrize("error", [OverflowError, MemoryError])
def test_voice_arithmetic_errors_are_lesson_errors(tmp_path, monkeypatch, error):
    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)

    def fail(*args, **kwargs):
        raise error("too large")

    monkeypatch.setattr(voice, "narrate", fail)
    with pytest.raises(LessonError, match="pause"):
        voice.generate(tmp_path, lines_dir=lines)


# 10. A running status without a live worker or a held lock is interrupted.


def wait_until_stopped(directory):
    for _ in range(200):
        result = jobs.status(directory)
        if not result["running"]:
            return result
        time.sleep(0.03)
    return result


def test_worker_that_cannot_save_reports_interrupted(tmp_path, monkeypatch):
    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)
    original = jobs._write

    def write(directory, state, **values):
        if state in ("done", "failed"):
            raise PermissionError("lesson-status.json is read-only")
        original(directory, state, **values)

    monkeypatch.setattr(jobs, "_write", write)
    monkeypatch.setattr(render, "render", lambda *a, **k: {"rendered": "lesson.mp4"})
    assert jobs.build(tmp_path, background=True, lines_dir=lines)["status"] == "started"
    assert wait_until_stopped(tmp_path)["state"] == "interrupted"


def test_running_status_checks_the_run_lock(tmp_path):
    setup_files(tmp_path, skit())
    save(tmp_path, "lesson-status", {"state": "running", "pid": os.getppid()})
    assert jobs.status(tmp_path)["state"] == "interrupted"
    with jobs.lease(tmp_path):
        assert jobs.status(tmp_path)["state"] == "running"
    save(tmp_path, "lesson-status", {"state": "running", "pid": os.getpid()})
    assert jobs.status(tmp_path)["state"] == "interrupted"


@pytest.mark.parametrize("pid", [None, "not a pid", True, 2**64])
def test_invalid_saved_pid_does_not_crash_the_status_reader(tmp_path, pid):
    setup_files(tmp_path, skit())
    save(tmp_path, "lesson-status", {"state": "running", "pid": pid})
    assert jobs.status(tmp_path)["state"] == "interrupted"


@pytest.mark.parametrize("local", [True, False])
@pytest.mark.parametrize("outcome", [
    {"state": "done", "receipt": "lesson-receipt.json"},
    {"state": "failed", "error": "Could not save the lesson"},
])
def test_lesson_finishes_during_status_read(tmp_path, monkeypatch, local, outcome):
    setup_files(tmp_path, skit())
    save(tmp_path, "lesson-status", {"state": "running", "pid": os.getpid() if local else os.getppid()})
    read = jobs.read_status_at

    def finish_after_read(directory, *, filename):
        snapshot = read(directory, filename=filename)
        if snapshot["state"] == "running":
            save(directory, "lesson-status", outcome)
        return snapshot

    monkeypatch.setattr(jobs, "read_status_at", finish_after_read)
    result = mcp_server.h_lesson_status(str(tmp_path))
    assert result["running"] is False
    assert result["ok"] is (outcome["state"] == "done")
    assert {key: result[key] for key in outcome} == outcome
    assert read(tmp_path, filename=jobs.STATUS) == outcome


# 11. A failed status without an error message.


def test_mcp_status_failed_without_error(tmp_path):
    setup_files(tmp_path, skit())
    save(tmp_path, "lesson-status", {"state": "failed"})
    result = mcp_server.h_lesson_status(str(tmp_path))
    assert result["ok"] is False and result["error"] == "Lesson build failed"


# 12. MCP builds write inside the lesson folder and read only real inputs.


@pytest.fixture
def mcp_folder(tmp_path, monkeypatch):
    lesson_dir = tmp_path / "lesson"
    lesson_dir.mkdir()
    _, lesson = setup_files(lesson_dir, skit())
    lines = line_files(lesson_dir, lesson, 5)
    calls = []
    monkeypatch.setattr(jobs, "build", lambda directory, **kw: calls.append(kw) or {"status": "started"})
    return lesson_dir, lines, calls


@pytest.mark.parametrize(
    "option,value,match",
    [
        ("out", "{outside}/lesson.mp4", "inside the lesson folder"),
        ("out", "../lesson.mp4", "inside the lesson folder"),
        ("out", "video.mov", ".mp4"),
        ("look", "{lesson}/missing.json", "look"),
        ("look", "{lesson}/plan.txt", "look"),
        ("lines_dir", "{lesson}/plan.json", "lines_dir"),
        ("take", "{lesson}/plan.json", "take"),
        ("take", "{lesson}/missing.wav", "take"),
        ("music", "{lesson}/lines", "music"),
        ("music", "{lesson}/plan.json", "music"),
    ],
)
def test_mcp_build_paths(mcp_folder, tmp_path, option, value, match):
    lesson_dir, _, calls = mcp_folder
    (lesson_dir / "plan.txt").write_text("{}", encoding="utf-8")
    value = value.format(outside=tmp_path, lesson=lesson_dir)
    result = mcp_server.h_lesson_build(str(lesson_dir), **{option: value})
    assert result["ok"] is False and match in result["error"] and not calls


def test_mcp_build_accepts_inputs_and_relative_out(mcp_folder):
    lesson_dir, lines, calls = mcp_folder
    music = lesson_dir / "bed.wav"
    music.write_bytes((lines / "hook-0.wav").read_bytes())
    look = lesson_dir / "look.json"
    look.write_text("{}", encoding="utf-8")
    result = mcp_server.h_lesson_build(
        str(lesson_dir), lines_dir=str(lines), music=str(music), look=str(look), out="renders/final.mp4"
    )
    assert result["ok"], result
    assert calls[0]["out"] == (lesson_dir / "renders" / "final.mp4").resolve()
    assert calls[0]["lines_dir"] == lines.resolve() and calls[0]["music"] == music.resolve()


# Missing version means version 1.


def test_missing_version_reads_as_one(tmp_path):
    from myzing.lesson.models import LessonPlan, LessonScript

    plan, lesson = example()
    del plan["version"], lesson["version"]
    setup_files(tmp_path, (plan, lesson))
    assert contract.check(tmp_path)["valid"], problems(tmp_path)
    assert LessonPlan.from_dict(plan).version == 1 and LessonScript.from_dict(lesson).version == 1
    plan["version"] = 2
    save(tmp_path, "plan", plan)
    assert "plan.version must be 1" in problems(tmp_path)


# Take alignment, with a stub aligner and a stub FFmpeg that copies audio.


def write_wav(path, seconds, rate=8000):
    with wave.open(str(path), "wb") as dest:
        dest.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        dest.writeframes(b"\0\0" * round(rate * seconds))


def fake_ffmpeg(*argv, **kwargs):
    argv = [str(a) for a in argv]
    source, output = Path(argv[argv.index("-i") + 1]), Path(argv[-1])
    with wave.open(str(source), "rb") as audio:
        params, frames = audio.getparams(), audio.readframes(audio.getnframes())
    pad = next((a for a in argv if a.startswith("apad=pad_dur=")), None)
    if pad:
        frames += b"\0\0" * round(params.framerate * float(pad.split("=")[-1]))
    with wave.open(str(output), "wb") as dest:
        dest.setparams(params)
        dest.writeframes(frames)


def stub_aligner(monkeypatch, lesson, pause_after=None, line_seconds=3.0, pause=1.2):
    """Hear every script word in order; each line takes line_seconds, then a pause."""
    words, t = [], 0.5
    for beat in lesson["beats"]:
        for line in beat["lines"]:
            tokens = line["text"].split()
            step = line_seconds / len(tokens)
            for i, w in enumerate(tokens):
                words.append(types.SimpleNamespace(word=" " + w, start=t + i * step, end=t + (i + 1) * step))
            t += line_seconds + (0.1 if pause_after == line["text"] else pause)

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, *args, **kwargs):
            return [types.SimpleNamespace(words=words)], None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(align, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(align, "run", fake_ffmpeg)
    return t


def test_retake_can_repair_stale_timings(tmp_path, monkeypatch):
    _, lesson = setup_files(tmp_path, skit())
    voice.generate(tmp_path, lines_dir=line_files(tmp_path, lesson, 5))
    lesson["beats"][1]["lines"][0]["text"] = "We made it home."
    save(tmp_path, "lesson", lesson)
    assert "text changed" in problems(tmp_path)
    take = tmp_path / "take.wav"
    write_wav(take, stub_aligner(monkeypatch, lesson, line_seconds=5) + 1)
    timings = voice.generate(tmp_path, take=take)
    assert timings["provider"] == "take" and timings["matched_words"] == timings["script_words"]
    assert timings["beats"][1]["lines"][0]["text"] == "We made it home."
    assert contract.check(tmp_path)["valid"], problems(tmp_path)
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is False
    voice.generate(tmp_path, take=take, human=True)
    assert render._payload(tmp_path, None)["timings"]["human_voice"] is True


def test_take_needs_a_pause_after_each_term(tmp_path, monkeypatch):
    _, lesson = setup_files(tmp_path)
    take = tmp_path / "take.wav"
    write_wav(take, stub_aligner(monkeypatch, lesson, pause_after="Try this.", line_seconds=6) + 1)
    voice.generate(tmp_path, take=take)
    found = problems(tmp_path)
    assert "r0 line 2" in found and "0.9" in found


@pytest.mark.parametrize("name, options", [
    ("narration.wav", {}), ("lesson.mp4", {}), ("renders/take.mp4", {"out": "renders/take.mp4"}),
])
def test_build_never_overwrites_the_supplied_take(tmp_path, monkeypatch, name, options):
    _, lesson = setup_files(tmp_path)
    take = tmp_path / name
    take.parent.mkdir(exist_ok=True)
    write_wav(take, stub_aligner(monkeypatch, lesson, line_seconds=6) + 1)
    original = take.read_bytes()
    options = {key: tmp_path / value for key, value in options.items()}

    def fake_render(directory, *, out=None):
        output = Path(out or directory / "lesson.mp4")
        output.write_bytes(b"video")
        return {"rendered": str(output)}
    monkeypatch.setattr(render, "render", fake_render)
    try:
        jobs.build(tmp_path, take=take, **options)
    except LessonError as exc:
        error = str(exc)
    assert take.read_bytes() == original
    assert "Rename" in error or "different from the take" in error
