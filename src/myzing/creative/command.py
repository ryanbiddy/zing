"""Command line for the creative reference library."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from myzing import storage, uoink_bridge

from . import catalog, director, evidence, library, moments, plan, taste


def _parser():
    p = argparse.ArgumentParser(prog="zing creative", description="Study a launch and find choices to try in your next cut.")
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
    make.add_argument("--board", type=Path, help="ordered selections exported by the offline player")
    make.add_argument("--direction", action="append", default=[], help="specific direction for each pick")
    timing = make.add_mutually_exclusive_group()
    timing.add_argument("--seconds", type=float, help="fit the chosen proportions to this runtime")
    timing.add_argument("--duration", action="append", type=float, default=[],
                        help="seconds for each shot, in order")
    make.add_argument("--out", type=Path, required=True, help="folder for plan.json and shot-list.md")
    metric(make)
    a = action("assemble", "bind your local takes to a plan for zing render")
    a.add_argument("plan", type=Path)
    a.add_argument("--clip", action="append", type=Path, required=True, help="one per shot, in order")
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


def _output(data, path, *, internal=False):
    path = path.resolve() if internal else library.export_path(path)
    if path.exists() and evidence.read(path) != data:
        raise ValueError(f"{path.name} already exists. Choose a new file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    evidence.save(path, data)
    return {"file": str(path)}


def _refresh():
    from .viewer import build
    return str(build())


def _suggest(f, a):
    from . import vision
    out = getattr(a, "out", None)
    path = library.export_path(out) if out else library.film_dir(f["id"]) / "draft.json"
    if path.exists():
        raise ValueError("A draft already exists. Preserve your edits by choosing a new --out file.")
    data, warnings = vision.suggest(f, model=a.model, projector=a.projector, llama=a.llama,
                                    start=getattr(a, "start", 0), end=getattr(a, "end", None))
    with library.lock():
        saved = _output(data, path, internal=out is None)
    return {"draft": saved["file"], "suggestions": len(data["moments"]),
            "warnings": f["warnings"] + warnings,
            "next": f'Check the draft and footage, then run zing creative review {f["id"]} "{saved["file"]}"'}


def execute(a):
    cmd = a.command
    if cmd == "catalog":
        return [{k: row[k] for k in ("ref", "title", "company", "url")} for row in catalog.gallery()
                if a.query.casefold() in " ".join([row["title"], row["company"], row["ref"]]).casefold()]
    if cmd == "study":
        f, made = library.capture(a.source, breakdown=a.breakdown, title=a.title, author=a.author, url=a.url)
        info = {**library.summary(f), "created": made, "library": _refresh(),
                "review": "zing creative packet " + f["id"]}
        if a.suggest and not f["director"].get("moments") and not f.get("draft"):
            try:
                info.update(_suggest(f, a))
            except (OSError, ValueError, RuntimeError, ImportError) as exc:
                raise ValueError(f'Study saved as {f["id"]}. Vision draft failed. {exc}') from exc
            info.update(library.summary(library.load(f["id"])) | {"warnings": info["warnings"], "library": _refresh()})
        return info
    if cmd == "suggest":
        result = _suggest(library.load(a.film), a)
        if not a.out:
            result["library"] = _refresh()
        return result
    if cmd == "list":
        return [library.summary(f) for f in library.films()]
    if cmd == "rescan":
        f = library.rescan(a.film)
        return {**library.summary(f), "screen_samples": len(f["screen"]), "library": _refresh()}
    if cmd == "packet":
        packet = library.packet(library.load(a.film))
        return _output(packet, a.out) if a.out else packet
    if cmd == "review":
        f = director.review(a.film, evidence.read(a.answer, 2_000_000), replace=a.replace, append=a.append)
        return {**library.summary(f), "library": _refresh()}
    if cmd in ("find", "patterns"):
        films = library.films()
        learning = taste.Learning(films, a.metric)
        if cmd == "patterns":
            return learning.report()
        return taste.search(films, learning, a.query, kind=a.kind, tag=a.tag, status=a.status,
                            film_id=a.film, kept=a.kept)
    if cmd == "rate":
        return {**taste.choose(a.moment, a.choice), "library": _refresh()}
    if cmd == "learn":
        return {**taste.import_feedback(evidence.read(a.choices, 1_000_000)), "library": _refresh()}
    if cmd == "plan":
        if a.board:
            board = evidence.read(a.board, 120_000)
            if (a.pick or not isinstance(board, dict) or board.get("version") != 1 or
                    not isinstance(board.get("picks"), list) or not board["picks"] or
                    not all(isinstance(i, str) for i in board["picks"])):
                raise ValueError("Use a board exported from the player, without --pick.")
            a.pick = board["picks"]
        data = plan.create(a.product, picks=a.pick, seconds=a.seconds, metric=a.metric, directions=a.direction,
                           durations=a.duration)
        return {"plan": str(plan.write(data, a.out)), "id": data["id"], "duration": data["duration"],
                "shots": len(data["shots"])}
    if cmd == "assemble":
        data = plan.assemble(evidence.read(a.plan), a.clip, a.start, portrait=a.portrait, music=a.music)
        return {**_output(data, a.out), "render": f'zing render "{a.out}"'}
    if cmd == "outcome":
        return {**taste.record(evidence.read(a.plan), a.metric, a.actual, a.baseline), "library": _refresh()}
    return {"library": _refresh()}


def _print(a, result):
    if a.json or a.command == "packet" and not a.out:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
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
