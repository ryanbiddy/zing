"""Plan a concept lesson, then check and render each spoken line."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from myzing.factory.tools import FactoryError
from myzing.rights import RIGHTS
from . import LessonError, TightError, contract, data_path, jobs
from .models import LessonPlan, LessonScript


def new(directory, *, topic):
    directory = Path(directory).expanduser().resolve()
    topic = topic.strip()
    if not 1 <= len(topic) <= 40:
        raise LessonError("Give the on-screen topic in 1 to 40 characters")
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise LessonError("Choose an empty folder for the new lesson")
    intent = {
        "question": "",
        "viewer": "",
        "needs_first": "",
        "simplest_version": "",
        "everyday": "",
        "everyday_words": "",
        "why_care": "",
        "ladder": [],
        "wrong_fix": "",
        "payoff": "",
    }
    plan = LessonPlan(sources=[], intent=intent).to_dict()
    lesson = LessonScript(
        topic=topic,
        stage="",
        beats=[],
        settings={"title": topic, "ground": "paper", "terms": [], "outro": 5},
    ).to_dict()
    for name, value in (("plan", plan), ("lesson", lesson)):
        with (directory / (name + ".json")).open("x", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    return {
        "directory": str(directory),
        "plan": str(directory / "plan.json"),
        "lesson": str(directory / "lesson.json"),
    }


def run(argv):
    class LessonParser(argparse.ArgumentParser):
        def error(self, message):
            if "--json" in argv:
                raise LessonError(message)
            super().error(message)

    parser = LessonParser(prog="zing lesson", description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit a JSON object")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("new", "prompt", "check", "voice", "tight", "render", "build", "status"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="emit a JSON object")
        if name != "prompt":
            cmd.add_argument("directory", type=Path)
        if name == "new":
            cmd.add_argument("--topic", required=True)
        if name == "check":
            cmd.add_argument("--plan-only", action="store_true")
        if name in ("voice", "build"):
            cmd.add_argument("--provider", choices=("kokoro", "elevenlabs", "lines", "qwen"))
            cmd.add_argument("--voice")
            cmd.add_argument("--speed", type=float, default=1)
            cmd.add_argument("--lines-dir", type=Path)
            cmd.add_argument("--take", type=Path)
            cmd.add_argument(
                "--human", action="store_true", help="declare that a supplied recording is human"
            )
        if name in ("voice", "render", "build"):
            cmd.add_argument("--music", type=Path)
        if name in ("render", "build"):
            cmd.add_argument("--music-credit")
            cmd.add_argument("--music-rights", choices=RIGHTS, help="who holds the rights when no license is named")
            cmd.add_argument("--music-permission", metavar="TEXT", help="who let you use an NC or ND track, and when")
            cmd.add_argument("--out", type=Path)
        if name in ("tight", "render", "build"):
            cmd.add_argument("--look", type=Path, help="local theme JSON")
            cmd.add_argument("--sheet", action="store_true")
            cmd.add_argument("--ratio", default="9:16")
    try:
        opts = vars(parser.parse_args(argv))
    except LessonError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    name = opts.pop("command")
    as_json = opts.pop("json")
    directory = opts.pop("directory", Path(".")).expanduser().resolve()
    try:
        if opts.pop("ratio", "9:16") != "9:16":
            raise LessonError("Use 9:16. The lesson stage measures a portrait frame of 1080 by 1920.")
        if name == "prompt":
            result = {"prompt": data_path("prompts", "lesson.md").read_text(encoding="utf-8")}
            if not as_json:
                print(result["prompt"], end="")
                return 0
        elif name == "new":
            result = new(directory, **opts)
        elif name == "check":
            result = contract.check(directory, **opts)
        elif name == "build":
            result = jobs.build(directory, **opts)
        elif name == "status":
            result = jobs.status(directory)
        else:
            from . import render, voice

            if not directory.is_dir():
                raise LessonError("Choose a lesson directory containing plan.json and lesson.json")
            action = {"voice": voice.generate, "tight": render.tight, "render": render.render}[name]
            with jobs.lease(directory):
                result = action(directory, **opts)
        failed = bool(result.get("problems") or result.get("state") == "failed")
        print(json.dumps({"ok": not failed, **result}, indent=2, ensure_ascii=False))
        return int(failed)
    except (FactoryError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        error = str(exc)
        details = exc.report if isinstance(exc, TightError) else {}
        print(
            json.dumps({"ok": False, "error": error, **details}) if as_json else f"zing lesson: {error}",
            file=sys.stdout if as_json else sys.stderr,
        )
        return 2
