"""Exercise versioned plans and the same user entry points that authors use."""

import json
import time
import wave

import pytest

from myzing import mcp_server
from myzing.lesson import LessonError, command, contract, jobs, kit, render, voice


def save(directory, name, obj):
    (directory / (name + ".json")).write_text(json.dumps(obj), encoding="utf-8")


def example():
    plan = dict(
        version=1,
        question="Why use a cart?",
        viewer="A shopper",
        needs_first="Bags have weight.",
        simplest_version="You can lift a bag.",
        everyday="Carry a bag at the shop.",
        everyday_words="bag shop",
        why_care="Get the food home.",
        wrong_fix="One big bag.",
        payoff="Push the load.",
        sources=[
            {"fact": "Bags hold food.", "source": "Shop notes"},
            {"fact": "A cart rolls.", "source": "Shop notes"},
        ],
        ladder=[
            dict(fails="Full bag", fix="Split the load", name="BAGS"),
            dict(fails="Too much to lift", fix="Push the cart", name="CART"),
        ],
    )
    stage = '<g id="scShop" data-o="1"><rect id="cart" x="60" y="310" width="960" height="1230" fill="#002C9B"/></g>'
    beats = [
        dict(
            id="hook",
            role="hook",
            lines=[dict(text="Can you lift the bag at the shop?", ops=[dict(do="pulse", el="cart")])],
        )
    ]
    for i, rung in enumerate(plan["ladder"]):
        beats.append(
            dict(
                id=f"r{i}",
                role="rung",
                lines=[
                    dict(text="The load is too big.", ops=[dict(do="tint")]),
                    dict(text="Try this.", gap=0.9, ops=[dict(do="term", text=rung["name"])]),
                ],
            )
        )
    beats.append(
        dict(
            id="payoff",
            role="payoff",
            lines=[dict(text="You can push it home.", ops=[dict(do="pulse", el="cart")])],
        )
    )
    return plan, dict(
        version=1,
        title="The cart",
        topic=plan["question"],
        terms=["BAGS", "CART"],
        stage=stage,
        beats=beats,
        outro=3,
    )


def skit():
    _, lesson = example()
    plan = dict(
        version=1,
        kind="skit",
        premise="A bag asks for a cart.",
        riding="The shop queue.",
        turn="The cart is full.",
        button="The cart needs a lift.",
        real_people="none",
        sources=[dict(fact="A drawn shop", source="Original fiction")],
    )
    lesson["terms"] = []
    lesson["beats"] = [lesson["beats"][0], lesson["beats"][-1]]
    lesson["beats"][-1]["role"] = "button"
    return plan, lesson


def setup_files(root, pair=None):
    plan, lesson = pair or example()
    save(root, "plan", plan)
    save(root, "lesson", lesson)
    return plan, lesson


def line_files(root, lesson, seconds):
    lines = root / "lines"
    lines.mkdir(exist_ok=True)
    for b in lesson["beats"]:
        for i in range(len(b["lines"])):
            with wave.open(str(lines / f"{b['id']}-{i}.wav"), "wb") as dest:
                dest.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                dest.writeframes(b"\0\0" * round(8000 * seconds))
    return lines


@pytest.mark.parametrize(
    "key",
    [
        "question",
        "viewer",
        "needs_first",
        "simplest_version",
        "ladder",
        "wrong_fix",
        "payoff",
        "sources",
        "why_care",
        "everyday",
        "everyday_words",
    ],
)
def test_plan_checked_before_drawing(tmp_path, key):
    plan, _ = example()
    save(tmp_path, "plan", plan)
    assert contract.check(tmp_path, plan_only=True)["valid"]
    del plan[key]
    save(tmp_path, "plan", plan)
    result = contract.check(tmp_path)
    assert not result["valid"] and any(key in msg for msg in result["problems"])
    assert "lesson.json" not in str(result["problems"])


@pytest.mark.parametrize(
    "change,match",
    [
        (lambda p: p.update(question="No question"), "question"),
        (lambda p: p.update(ladder=p["ladder"][:1]), "2 to 6"),
        (lambda p: p.update(ladder=p["ladder"] * 4), "2 to 6"),
        (lambda p: p["ladder"][1].pop("fails"), "fails"),
        (lambda p: p["ladder"][1].pop("fix"), "fix"),
        (lambda p: p["ladder"][1].pop("name"), "name"),
        (lambda p: p["sources"].pop(), "fewer sources"),
        (lambda p: p["sources"][0].pop("source"), "source"),
        (lambda p: p["sources"][0].pop("fact"), "fact"),
    ],
)
def test_plan_details(change, match):
    plan, _ = example()
    assert contract.plan_errors(plan) == []
    change(plan)
    assert match in str(contract.plan_errors(plan))


@pytest.mark.parametrize("field", ["premise", "riding", "turn", "button", "real_people", "sources"])
def test_skit_plan(tmp_path, field):
    plan, lesson = setup_files(tmp_path, skit())
    assert contract.check(tmp_path)["valid"]
    del plan[field]
    save(tmp_path, "plan", plan)
    assert field in str(contract.check(tmp_path)["problems"])


@pytest.mark.parametrize(
    "change,match",
    [
        (lambda l: l.update(terms=["CART", "BAGS"]), "terms"),
        (lambda l: l.update(topic="x" * 41), "topic"),
        (lambda l: l.update(topic="  "), "topic"),
        (lambda l: l.update(version=7), "version"),
        (lambda l: l.update(ratio="16:9"), "9:16"),
        (lambda l: l["beats"][0].update(role="rung"), "first beat"),
        (lambda l: l["beats"][-1].update(role="hook"), "last beat"),
        (lambda l: l["beats"].pop(1), "rung beats"),
        (lambda l: l["beats"][1]["lines"].pop(0), "failure"),
        (lambda l: l["beats"][1]["lines"].pop(1), "named"),
        (lambda l: l["beats"][1]["lines"].reverse(), "before"),
        (lambda l: l["beats"][1]["lines"][1].update(gap=0.89), "gap"),
        (lambda l: l["beats"][1]["lines"][1]["ops"][0].update(text="CART"), "term"),
        (lambda l: l["beats"][0]["lines"][0]["ops"][0].update(at="cloud"), "anchor"),
        (lambda l: l["beats"][0]["lines"][0]["ops"][0].update(el="missing"), "stage"),
        (lambda l: l["beats"][0]["lines"][0]["ops"][0].update(do="flick"), "operation"),
        (lambda l: l["beats"][0]["lines"][0].update(text=" ".join(["bag"] * 15) + "."), "first line"),
        (lambda l: l["beats"][-1]["lines"][0].update(text=" ".join(["it"] * 19) + "."), "18"),
        (lambda l: l["beats"][0]["lines"][0].update(text="Go!"), "comparison"),
    ],
)
def test_script_rules(tmp_path, change, match):
    _, lesson = setup_files(tmp_path)
    assert contract.check(tmp_path)["valid"]
    change(lesson)
    save(tmp_path, "lesson", lesson)
    assert match in str(contract.check(tmp_path)["problems"])


def test_plain_words_and_grade(tmp_path):
    plan, lesson = setup_files(tmp_path)
    line = lesson["beats"][-1]["lines"][0]
    line["text"] = "Metabolism."
    save(tmp_path, "lesson", lesson)
    assert "metabolism" in str(contract.check(tmp_path)["problems"])
    plan["plain_ok"] = ["metabolism"]
    save(tmp_path, "plan", plan)
    assert contract.check(tmp_path)["valid"]
    line["text"] = " ".join(["metabolism"] * 16) + "."
    save(tmp_path, "lesson", lesson)
    assert "grade" in str(contract.check(tmp_path)["problems"])


@pytest.mark.parametrize("kind,lo,hi", [("lesson", 40, 180), ("skit", 12, 45)])
def test_measured_pacing(tmp_path, kind, lo, hi):
    plan, lesson = setup_files(tmp_path, skit() if kind == "skit" else example())
    lines = line_files(tmp_path, lesson, 1)
    t = voice.generate(tmp_path, lines_dir=lines)
    for duration, valid in ((lo - 1, False), (lo, True), (hi, True), (hi + 1, False)):
        t["duration"] = duration
        save(tmp_path, "timings", t)
        assert contract.check(tmp_path)["valid"] is valid
    t["beats"][0]["lines"][0]["text"] = "Old script."
    save(tmp_path, "timings", t)
    assert "text changed" in str(contract.check(tmp_path)["problems"])


def test_warnings_and_recording_credit(tmp_path):
    _, lesson = setup_files(tmp_path, skit())
    lesson["beats"][0]["lines"][0]["ops"] = []
    save(tmp_path, "lesson", lesson)
    lines = line_files(tmp_path, lesson, 6)
    assert voice.generate(tmp_path, lines_dir=lines)["synthetic"] is True
    assert voice.generate(tmp_path, lines_dir=lines, human=True)["synthetic"] is False
    assert "nothing changes" in str(contract.check(tmp_path)["warnings"])
    with pytest.raises(LessonError, match="human"):
        voice.generate(tmp_path, provider="kokoro", human=True)


def test_kit_size_and_height_errors():
    stage = kit.Stage()
    stage.tile("fits", 0, 0, 400, 100, "CART")
    with pytest.raises(ValueError, match="wide"):
        stage.tile("small", 0, 0, 20, 100, "CART")
    with pytest.raises(ValueError, match="wide"):
        stage.card("small", 0, 0, 20, 300, [("CART", kit.BODY, kit.INK, True)])
    with pytest.raises(ValueError, match="tall"):
        stage.card("short", 0, 0, 400, 10, [("CART", kit.BODY, kit.INK, True)])


def test_cli_json(tmp_path, capsys):
    def call(*args):
        code = command.run([*map(str, args), "--json"])
        return code, json.loads(capsys.readouterr().out)

    assert call("new", tmp_path, "--topic", "The cart")[1]["ok"]
    assert call("status", tmp_path)[1]["state"] == "draft"
    assert call("check", tmp_path)[0] == 1
    assert "plan-only" in call("prompt")[1]["prompt"]
    setup_files(tmp_path, skit())
    lines = line_files(tmp_path, skit()[1], 5)
    assert call("voice", tmp_path, "--lines-dir", lines)[1]["provider"] == "lines"
    assert call("check", tmp_path)[1]["valid"]
    for cmd in ("tight", "render", "build"):
        code, result = call(cmd, tmp_path, "--ratio", "1:1")
        assert code and "9:16" in result["error"]


def test_mcp_job(tmp_path, monkeypatch):
    import threading

    assert mcp_server.h_lesson_new(str(tmp_path), "The cart")["ok"]
    assert not mcp_server.h_lesson_check(str(tmp_path))["valid"]
    assert not mcp_server.h_lesson_build(str(tmp_path))["ok"]
    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)
    entered, release = threading.Event(), threading.Event()

    def finish(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return {"rendered": "lesson.mp4", "receipt": "lesson-receipt.json"}

    monkeypatch.setattr(render, "render", finish)
    assert mcp_server.h_lesson_check(str(tmp_path), True)["valid"]
    assert mcp_server.h_lesson_build(str(tmp_path), lines_dir=str(lines))["status"] == "started"
    assert entered.wait(10)
    worker = jobs._JOBS[str(tmp_path.resolve())]
    assert mcp_server.h_lesson_status(str(tmp_path))["running"]
    assert mcp_server.h_lesson_build(str(tmp_path), lines_dir=str(lines))["status"] == "already_running"
    release.set()
    for _ in range(100):
        result = mcp_server.h_lesson_status(str(tmp_path))
        if not result["running"]:
            break
        time.sleep(0.03)
    assert result["state"] == "done" and result["receipt"] == "lesson-receipt.json"
    worker.join(10)                       # it saves "done" just before it leaves the list of running builds
    assert not worker.is_alive()
    save(tmp_path, "lesson-status", {"state": "running", "pid": -1})
    assert jobs.status(tmp_path)["state"] == "interrupted"


def test_take_missing_aligner_and_qwen_missing_model(tmp_path, monkeypatch):
    import sys

    setup_files(tmp_path, skit())
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(LessonError, match="study"):
        voice.generate(tmp_path, take=tmp_path / "take.wav")
    monkeypatch.delenv("ZING_QWEN_MODEL", raising=False)
    with pytest.raises(LessonError, match="ZING_QWEN_MODEL"):
        voice.generate(tmp_path, provider="qwen")


def test_grid_pads_lines_without_changing_supplied_audio(tmp_path, monkeypatch):
    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)
    grid = {"period": 0.6, "offset": 0.15}
    monkeypatch.setattr(voice, "beat_grid", lambda path: (grid, None))
    timings = voice.generate(tmp_path, lines_dir=lines, music=tmp_path / "bed.mp3")
    assert timings["grid"] == grid
    for beat in timings["beats"]:
        for line in beat["lines"]:
            elapsed = (line["start"] - grid["offset"]) / grid["period"]
            assert elapsed == pytest.approx(round(elapsed), abs=0.002)
            assert line["end"] - line["start"] == pytest.approx(5)


def test_missing_librosa_leaves_bed_available(tmp_path, monkeypatch):
    import sys

    music = tmp_path / "bed.wav"
    music.write_bytes(b"")
    monkeypatch.setitem(sys.modules, "librosa", None)
    grid, note = voice.beat_grid(music)
    assert grid is None and "skipped" in note


def test_revoiced_lines_repair_stale_timings(tmp_path):
    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)
    voice.generate(tmp_path, lines_dir=lines)
    lesson["beats"][1]["lines"][0]["text"] = "We made it home."
    save(tmp_path, "lesson", lesson)
    assert not contract.check(tmp_path)["valid"]
    voice.generate(tmp_path, lines_dir=lines)
    assert contract.check(tmp_path)["valid"]


def test_pacing_reports_still_hold_and_expected_wrong_fix(tmp_path):
    _, lesson = setup_files(tmp_path)
    lines = line_files(tmp_path, lesson, 7)
    voice.generate(tmp_path, lines_dir=lines)
    report = contract.check(tmp_path)
    assert (
        report["valid"]
        and "holds still" in str(report["warnings"])
        and "wrong fix" in str(report["warnings"])
    )


def test_failed_script_prevents_voice_and_render(tmp_path, monkeypatch):
    command.new(tmp_path, topic="The cart")

    def unexpected(*args, **kwargs):
        pytest.fail("media work started with an empty plan")

    monkeypatch.setattr(voice, "generate", unexpected)
    monkeypatch.setattr(render, "render", unexpected)
    with pytest.raises(LessonError):
        jobs.build(tmp_path)
    assert jobs.status(tmp_path)["state"] == "failed"


def test_json_argument_errors_and_group_option(capsys):
    assert command.run(["--json", "prompt"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert command.run(["voice", "example", "--provider", "bad", "--json"]) == 2
    assert "provider" in json.loads(capsys.readouterr().out)["error"]


def test_qwen_worker_uses_local_model_and_preserves_credit(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path

    _, lesson = setup_files(tmp_path, skit())
    lines = line_files(tmp_path, lesson, 5)
    model = tmp_path / "custom-voice"
    model.mkdir()
    monkeypatch.setenv("ZING_QWEN_MODEL", str(model))
    monkeypatch.setenv("ZING_QWEN_PYTHON", "local-qwen-python")

    def external(args, **options):
        assert args[0] == "local-qwen-python"
        assert args[-2:] == [str(model), "Aiden"]
        assert options["env"]["HF_HUB_OFFLINE"] == "1"
        for clip in lines.glob("*.wav"):
            shutil.copyfile(clip, Path(args[3]) / clip.name)

    monkeypatch.setattr(voice.subprocess, "run", external)
    timings = voice.generate(tmp_path, provider="qwen")
    assert timings["provider"] == "qwen" and timings["synthetic"] is True
    assert contract.check(tmp_path)["valid"]


def test_new_preserves_existing_work(tmp_path):
    command.new(tmp_path, topic="Bread")
    before = (tmp_path / "plan.json").read_bytes()
    with pytest.raises(LessonError, match="empty"):
        command.new(tmp_path, topic="Soup")
    assert before == (tmp_path / "plan.json").read_bytes()


def test_theme_rejects_missing_font(tmp_path):
    from myzing.lesson import theme

    custom = tmp_path / "theme.json"
    custom.write_text(json.dumps({"fonts": {"body": "missing.ttf"}}), encoding="utf-8")
    with pytest.raises(LessonError, match="local font"):
        theme.load(custom)


def test_versioned_files_preserve_author_fields():
    from myzing.lesson.models import LessonPlan, LessonScript

    for plan, script in (example(), skit()):
        plan["author_notes"] = {"numbers_are_illustrative": True}
        script["author_notes"] = "First draft"
        assert LessonPlan.from_dict(plan).to_dict() == plan
        assert LessonScript.from_dict(script).to_dict() == script
    with pytest.raises(LessonError, match="version"):
        LessonPlan.from_dict({"version": 2, "sources": []})
