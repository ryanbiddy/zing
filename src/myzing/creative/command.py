"""Command line for the creative reference library."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from myzing import storage, uoink_bridge

from . import moments, storyboard, taste
from .actions import execute


def _parser():
    p = argparse.ArgumentParser(prog="zing creative", description="Study a video, plan an original shoot and check your takes.")
    actions = p.add_subparsers(dest="command", required=True)
    def action(name, description):
        parser = actions.add_parser(name, help=description, description=description)
        parser.add_argument("--workspace", type=Path, help="Zing workspace, defaults to ZING_HOME or ~/.zing")
        parser.add_argument("--json", action="store_true", help="print machine-readable results")
        return parser
    def metric(parser):
        parser.add_argument("--metric", choices=taste.METRICS, default="hold-3s")
    def vision_options(parser):
        parser.add_argument("--model", type=Path, help="local vision model GGUF")
        parser.add_argument("--projector", type=Path, help="matching multimodal projector GGUF")
        parser.add_argument("--llama", type=Path, help="path to llama-mtmd-cli")
    from .examples import NAMES
    demo = action("example", "start a self-contained shoot without a library, models or downloads")
    demo.add_argument("name", choices=NAMES)
    demo.add_argument("--out", required=True, type=Path, help="new folder for the editable example")
    prep = action("prepare", "prepare for launch with a pickup list, timed rehearsal and optional export check")
    prep.add_argument("plan", type=Path, help="plan.json from example or plan")
    prep.add_argument("--takes", type=Path, help="numbered recordings, defaults to Takes beside the plan")
    prep.add_argument("--start", action="append", type=float, default=[], help="trim seconds per take, as for assemble")
    prep.add_argument("--portrait", action="store_true", help="check against the portrait override in assemble")
    prep.add_argument("--cut", type=Path, help="check the duration, shape and audio track of a local export")
    prep.add_argument("--out", type=Path, help="write a new offline .html rehearsal and pickup list")
    c = action("catalog", "find public Lowkey films without downloading video")
    c.add_argument("query", nargs="?", default="")
    s = action("study", "measure a film, index a cached study or read a Uoink save")
    s.add_argument("source", help="video file, URL, lowkey:company/film, Uoink folder or uoink:item-id")
    s.add_argument("--breakdown", action="store_true", help="source is an existing Zing study slug")
    s.add_argument("--title")
    s.add_argument("--author")
    s.add_argument("--url", help="original source link for attribution only")
    s.add_argument("--suggest", action="store_true", help="also draft visual notes with a local model")
    vision_options(s)
    v = action("suggest", "draft visual notes offline with llama-mtmd-cli, pending review")
    v.add_argument("film")
    vision_options(v)
    v.add_argument("--start", default=0, type=float)
    v.add_argument("--end", type=float)
    v.add_argument("--out", type=Path, help="save a separate draft outside the library index")
    action("list", "list studies and review coverage")
    feeds = action("sources", "list, follow, stop or check a public collection for new films")
    feeds.add_argument("action", choices=("list", "follow", "stop", "check"), default="list", nargs="?")
    feeds.add_argument("feed", nargs="?", help="lowkey or a public channel, playlist or profile URL")
    feeds.add_argument("--mirror", action="store_true", help="also send accepted social links to your Uoink app")
    feeds.add_argument("--limit", type=int, default=2, help="check a batch of 1 to 8 new films")
    feeds.add_argument("--max-seconds", type=int, default=600)
    sync = action("sync", "read new video saves from selected local Uoink shelves")
    sync.add_argument("--shelf", type=Path, action="append", required=True)
    sync.add_argument("--new-only", action="store_true", help="start with saves made after the first scan")
    sync.add_argument("--limit", type=int, default=8)
    sync.add_argument("--max-seconds", type=int, default=600)
    from .live import DEFAULT_PORT
    live = action("live", "open the private library and check new Uoink saves while it is open")
    live.add_argument("--shelf", type=Path, action="append", default=[], help="a Uoink shelf to read, repeatable")
    live.add_argument("--backfill", action="store_true", help="include items already on the selected shelves")
    live.add_argument("--suggest", action="store_true", help="draft notes locally for new saves with pictures")
    live.add_argument("--max-seconds", type=int, default=600)
    live.add_argument("--port", type=int, default=DEFAULT_PORT, help="loopback port, use 0 for an available port")
    live.add_argument("--no-open", action="store_true", help="print a private local link instead of opening the browser")
    audio = action("sound", "detect possible audio cues locally or save a checked sound credit")
    action("sounds", "find audio credits and compare recent use in your library").add_argument("query", nargs="?", default="")
    audio.add_argument("film")
    audio.add_argument("--model", type=Path, help="local YAMNet waveform ONNX file")
    audio.add_argument("--title", help="sound credit from the original post")
    audio.add_argument("--artist")
    audio.add_argument("--url", help="official Instagram audio or TikTok music page")
    ideas = action("brainstorm", "pitch three original shoots from one to three reference films")
    ideas.add_argument("film", nargs="*", help="one to three film IDs")
    ideas.add_argument("--topic")
    ideas.add_argument("--at", type=float, help="exact pin in seconds in the first film, including a gap")
    ideas.add_argument("--until", type=float, help="exclusive end of the selected beat, up to 120 seconds after --at")
    ideas.add_argument("--moment", help="moment ID from creative find, instead of --at and --until")
    ideas.add_argument("--voice", default="", help="your delivery, audience or point of view")
    ideas.add_argument("--resources", default="", help="people, props and locations you can use")
    ideas.add_argument("--format", choices=storyboard.FORMATS[:3], default="sketch")
    ideas.add_argument("--brief", type=Path, help="a request exported by the player")
    ideas.add_argument("--out", type=Path, required=True, help="new folder for the editable pitches")
    ideas.add_argument("--packet-only", action="store_true", help="write the brief and schema for your agent")
    ideas.add_argument("--answer", type=Path, help="import your agent's JSON pitches instead of using a local model")
    vision_options(ideas)
    action("rescan", "retry local screen OCR without changing reviewed notes").add_argument("film")
    d = action("packet", "read the evidence and director instructions as JSON")
    d.add_argument("film")
    d.add_argument("--out", type=Path)
    r = action("review", "validate and save time-coded notes from a person or an agent")
    r.add_argument("film")
    r.add_argument("answer", type=Path)
    edit = r.add_mutually_exclusive_group()
    edit.add_argument("--replace", action="store_true", help="archive and replace existing director notes")
    edit.add_argument("--append", action="store_true", help="add notes, dismiss candidates or apply checked corrections")
    f = action("find", "find moments by craft, phrase or technique")
    f.add_argument("query", nargs="?", default="")
    f.add_argument("--kind", choices=moments.KINDS + moments.TRACKS, default="")
    f.add_argument("--status", choices=("director", "candidate", "measured", "draft"), default="")
    f.add_argument("--tag", default="")
    f.add_argument("--film", default="")
    f.add_argument("--kept", action="store_true")
    metric(f)
    v = action("rate", "remember an editor's keep or skip decision")
    v.add_argument("moment")
    v.add_argument("choice", choices=("keep", "skip", "clear"))
    learn = action("learn", "apply editor choices or an edit result exported by the player")
    learn.add_argument("choices", type=Path)
    report = action("patterns", "compare use, preferences and results across distinct edits")
    metric(report)
    make = action("plan", "make a shot list from director notes and your own brief")
    make.add_argument("product", help="name the new product or edit")
    make.add_argument("--pick", action="append", default=[], help="moment ID, repeat in edit order")
    make.add_argument("--board", type=Path, help="picks or a directed storyboard exported by the player")
    make.add_argument("--direction", action="append", default=[], help="specific direction for each pick")
    timing = make.add_mutually_exclusive_group()
    timing.add_argument("--seconds", type=float, help="fit the chosen proportions to this runtime")
    timing.add_argument("--duration", action="append", type=float, default=[],
                        help="seconds for each shot, in order")
    make.add_argument("--out", type=Path, required=True, help="folder for storyboard.html, plan.json and shot-list.md")
    metric(make)
    a = action("assemble", "bind your local takes to a plan for zing render")
    a.add_argument("plan", type=Path)
    clips = a.add_mutually_exclusive_group(required=True)
    clips.add_argument("--clip", action="append", type=Path, help="one per take, in order")
    clips.add_argument("--takes", type=Path, help="numbered takes, such as 01.mp4 and 02.mov")
    a.add_argument("--order", help="confirmed recording order from the Prepare report for a detached shoot")
    a.add_argument("--start", action="append", type=float, default=[], help="trim in seconds, one per clip")
    a.add_argument("--portrait", action="store_true")
    a.add_argument("--music", type=Path, help="optional local soundtrack you have rights to use")
    a.add_argument("--out", type=Path, required=True, help="write this edit decision list")
    o = action("outcome", "compare one of your edits with a matching baseline in percent")
    o.add_argument("plan", type=Path)
    metric(o)
    o.add_argument("--actual", type=float, required=True)
    o.add_argument("--baseline", type=float, required=True)
    action("library", "refresh the playable offline library and print its path")
    return p



def _print(a, result):
    if a.json or a.command == "packet" and not a.out:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    elif a.command == "prepare":
        print(f"{result['product']} · {result['duration']:.2f}s · {result['aspect']}")
        print("Ready to assemble." if result["ready_to_assemble"] else
              result.get("order_advice") or "Check takes " + ", ".join(f"{i:02}" for i in result["pickups"]) + ".")
        for row in result["takes"]:
            print(f"{row['take']:02}  {row['beats'][0]['title']}  {', '.join(row['places'])}  "
                  f"{row['state']}  {row['action']}")
            for warning in row["warnings"]:
                print("    " + warning)
        if cut := result["cut"]:
            print("Export", cut["state"], *cut["issues"], *cut["warnings"])
        if "report" in result:
            print(result["report"])
    elif a.command == "patterns":
        print(result["metric"], result["rubric"])
        for t in result["techniques"]:
            print(f"{t['tag']}  {t['films']} films  {t['keep']} kept  {t['skip']} skipped  "
                  f"{t['above']}/{t['edits']} above baseline  score {t['score']:g}"
                  + (f"  mean {t['mean_delta']:+g} percentage points" if t["edits"] else ""))
    elif isinstance(result, list):
        if not result:
            print("No matches.")
        for row in result:
            if a.command == "find":
                print(f"{row['id']}  {row['author']} {row['film_title']}  {row['start']:.2f}-{row['end']:.2f}s"
                      f"  [{row['status']}] {row['title']}\n  {row['what']}\n  {row['jump']}")
            elif a.command == "sounds":
                credit, usage = row["credit"], row["use"]
                print(row["film"], row["film_title"], credit.get("title") or "Unknown track",
                      credit.get("artist", ""), credit.get("url", ""), f'{row["possible_cues"]} possible cues')
                if usage:
                    print(f'  Creators in this library in the past 7 days: {usage["week"]}, previous 7: {usage["previous"]}')
            elif a.command == "list":
                print(f"{row['id']}  {row['author']} {row['title']}  {row['mode']}  {row['director_notes']} notes")
            else:
                print(f"{row['ref']}  {row['company']}  {row['title']}")
    else:
        for key, value in result.items():
            if key == "warnings":
                for warning in value:
                    print("Note:", warning)
            elif value is not None and value != "":
                print(key, value)


def run(argv):
    try:
        a = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        with storage.use_workspace(storage.resolve_workspace(a.workspace)):
            _print(a, execute(a))
        return 0
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        message = uoink_bridge.redact(str(exc))
        if a.json:
            print(json.dumps({"error": message, "ok": False}))
        else:
            print("zing creative:", message, file=sys.stderr)
        return 1
