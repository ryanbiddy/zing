"""Creative operations shared by the terminal and MCP. Never parse a shell command."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from myzing import storage
from . import catalog, direction, director, evidence, library, plan, storyboard, taste


def _document(value, maximum):
    if isinstance(value, Path):
        return evidence.read(value, maximum)
    if not isinstance(value, dict) or len(json.dumps(value, allow_nan=False, ensure_ascii=False).encode()) > maximum:
        raise ValueError("Use a JSON object within the size limit.")
    return value


def sources(action, feed=None, *, mirror=False, max_seconds=600, limit=2):
    from . import feeds, live
    if action == "list":
        if feed or mirror:
            raise ValueError("List sources without a feed or mirror flag.")
        return {"following": feeds.selected(), "can_send_to_uoink": live.Session().can_send()}
    if not feed or action not in ("follow", "stop", "check"):
        raise ValueError("Choose follow, stop or check and a public feed.")
    if mirror and (action != "follow" or not live.Session().can_send()):
        raise ValueError("Mirroring requires an explicit follow and a configured UOINK_TOKEN.")
    if action == "check":
        feed = feeds.source(feed)
        rows = feeds.selected()
        if feed not in rows:
            raise ValueError("Follow this source before checking for new films.")
        report = feeds.refresh(feed, max_seconds=max_seconds, limit=limit, mirror=rows[feed], while_followed=True)
        return {"following": feeds.selected(), "report": report, "library": _refresh()}
    rows, report = feeds.select(feed, remove=action == "stop", mirror=mirror)
    return {"following": rows, "report": report}


def sounds(query=""):
    from . import sound
    films = library.films()
    recent = sound.recent(films)
    rows = []
    for film in films:
        credit = film.get("credit", {})
        cues = film.get("cues", [])
        if not credit and not cues:
            continue
        fields = [film["title"], film["author"], *(credit.get(k, "") for k in ("title", "artist", "url")),
                  *(c["label"] for c in cues)]
        if query.casefold() not in " ".join(fields).casefold():
            continue
        rows.append(dict(film=film["id"], film_title=film["title"], author=film["author"],
                         credit=credit, use=recent.get(film["id"]), possible_cues=len(cues)))
    return sorted(rows, key=lambda r: -(r["use"] or {}).get("week", 0))


def _output(data, path, *, internal=False):
    if internal:  # Draft writers already own the library lock.
        return _save_json(data, path.resolve())
    path = library.export_path(path)
    with plan.claim(path.parent):
        return _save_json(data, path)


def _save_json(data, path):
    if path.exists():
        if evidence.read(path) != data:
            raise ValueError(f"{path.name} already exists. Choose a new file.")
    else:
        evidence.save(path, data)
    return {"file": str(path)}


def _empty_pitch_folder(dest):
    if dest.exists() and (not dest.is_dir() or any(p.name != plan.EXPORT_LOCK for p in dest.iterdir())):
        raise ValueError("Choose a new or empty folder for the pitches.")


def _publish_pitches(dest, boards, html):
    """Stage the whole set under the lease. A failed write leaves a retryable folder."""
    names = [f"idea-{i}.json" for i in range(1, len(boards) + 1)]
    notes = [f"Idea {i}. {note}" for i, board in enumerate(boards, 1) for note in direction.warnings(board)]
    with plan.claim(dest), tempfile.TemporaryDirectory(dir=dest / plan.EXPORT_LOCK) as temp:
        _empty_pitch_folder(dest)
        stage = Path(temp)
        for name, board in zip(names, boards):
            evidence.save(stage / name, board)
        storage._write_atomic(stage / "ideas.html", html)
        _empty_pitch_folder(dest)
        # The self-contained page holds all three boards even if the process
        # is killed between moves. Roll back interrupted moves we still own.
        moved = {}
        try:
            for name in ["ideas.html", *names]:
                src, dst = stage / name, dest / name
                moved[dst] = src.stat()
                src.rename(dst)
        except BaseException:
            for dst, original in reversed(moved.items()):
                if not dst.exists():
                    continue
                now = dst.lstat()
                if (os.path.samestat(now, original) and now.st_size == original.st_size
                        and now.st_mtime_ns == original.st_mtime_ns):
                    dst.rename(stage / dst.name)
            raise
    return {"ideas": str(dest / "ideas.html"), "boards": [str(dest / name) for name in names],
            **({"warnings": notes} if notes else {}),
            "next": ("Revise the ideas named in warnings and run this again with a new folder before you "
                     "present them. " if notes else "") + "The idea files hold the original pitches. For edits, choose Export board in ideas.html "
                    "and pass the downloaded zing-board-export.json to creative plan."}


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
    if cmd == "sources":
        return sources(a.action, a.feed, mirror=a.mirror, max_seconds=a.max_seconds, limit=a.limit)
    if cmd == "sounds":
        return sounds(a.query)
    if cmd == "example":
        from . import examples
        return examples.write(a.name, a.out)
    if cmd == "prepare":
        from . import prepare
        report = prepare.inspect(evidence.read(a.plan), a.takes or a.plan.parent / "Takes",
                                 starts=a.start, cut=a.cut, portrait=a.portrait, allow_missing=a.takes is None)
        if a.out:
            report["report"] = prepare.write(report, a.out)
        return report
    if cmd == "live":
        from . import live
        session = live.Session(a.shelf, new_only=not a.backfill, max_seconds=a.max_seconds, suggest=a.suggest)
        live.run(session, a.port, open_page=not a.no_open)
        return {"closed": True}
    if cmd == "brainstorm":
        from . import brainstorm, focus
        target = focus.selection(getattr(a, "at", None), getattr(a, "until", None), getattr(a, "moment", None))
        if getattr(a, "selection", None) is not None:
            target = focus.request(a.selection)
        voice = getattr(a, "voice", "")
        if a.brief is not None and (a.film or a.topic or a.resources or target or voice):
            raise ValueError("Supply either an exported brief or film IDs and a topic.")
        spec = _document(a.brief, 300_000) if a.brief is not None else dict(
            version=1, kind="zing-brainstorm", films=a.film, topic=a.topic, format=a.format, resources=a.resources,
            **({"focus": target} if target else {}), **({"voice": voice} if voice else {}))
        packet = spec if isinstance(spec, dict) and "brief" in spec else None
        spec, films, rows, anchors = brainstorm.brief(packet["brief"] if packet else spec)
        prepared = brainstorm.packet(spec, rows, anchors)
        if a.answer is not None:
            brainstorm.check_packet(packet, prepared)
        if a.packet_only and not a.out and not a.answer:
            return prepared
        dest = library.export_path(a.out)
        _empty_pitch_folder(dest)
        if a.packet_only:
            if a.answer:
                raise ValueError("Choose a packet or an answer.")
            with plan.claim(dest):
                _empty_pitch_folder(dest)
                return _save_json(prepared, dest / "brief.json")
        boards = (brainstorm.assistant_boards(spec, anchors, _document(a.answer, 300_000), card=prepared.get("focus"))
                  if a.answer is not None else
                  brainstorm.generate(spec, model=a.model, projector=a.projector, llama=a.llama))
        refs = storyboard.records(films, {s["pick"] for b in boards for s in b["shots"]}, focus=boards[0].get("focus"))
        html = storyboard.render(refs, initial=boards[0], key=director.revision(boards), pitches=boards)
        return _publish_pitches(dest, boards, html)
    if cmd == "sync":
        from . import inbox
        result = inbox.sync(a.shelf, new_only=a.new_only, limit=a.limit, max_seconds=a.max_seconds)
        return {**result, "library": _refresh()}
    if cmd == "sound":
        from . import sound
        result = sound.scan(a.film, a.model, title=a.title, artist=a.artist, url=a.url)
        return {**result, "library": _refresh()}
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
        f = director.review(a.film, _document(a.answer, 2_000_000), replace=a.replace, append=a.append)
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
        return {**taste.import_feedback(_document(a.choices, 1_000_000)), "library": _refresh()}
    if cmd == "plan":
        data = None
        if a.board is not None:
            board = _document(a.board, 300_000)
            if isinstance(board, dict) and board.get("kind") == "zing-storyboard":
                if a.pick or a.direction or a.duration or a.seconds is not None:
                    raise ValueError("Edit directions and timing in the storyboard before exporting it.")
                data = storyboard.make_plan(dict(board, product=a.product))
            elif (a.pick or not isinstance(board, dict) or board.get("version") != 1 or
                    not isinstance(board.get("picks"), list) or not board["picks"] or
                    not all(isinstance(i, str) for i in board["picks"])):
                raise ValueError("Use a board exported from the player, without --pick.")
            else:
                a.pick = board["picks"]
        if data is None:
            data = plan.create(a.product, picks=a.pick, seconds=a.seconds, metric=a.metric, directions=a.direction,
                               durations=a.duration)
        file = plan.write(data, a.out)
        return {"plan": str(file), "id": data["id"], "duration": data["duration"],
                "shots": len(data["shots"]), "takes": len(storyboard.takes(data)),
                "rehearsal": str(file.with_name("rehearse.html")), "takes_folder": str(file.with_name("Takes")),
                "shot_list": str(file.with_name("shot-list.md")),
                "storyboard": str(file.with_name("storyboard.html")),
                **({"warnings": notes} if (notes := plan.notes(data)) else {})}
    if cmd == "assemble":
        saved = evidence.read(a.plan)
        order = getattr(a, "order", None)
        if order is not None and not a.takes:
            raise ValueError("Use a confirmed order with numbered takes, not individual clips.")
        if a.takes:
            plan.check_plan(saved, require_library=False)
            folder = storyboard.take_folder(a.takes, saved)
            a.clip = storyboard.numbered(folder, len(storyboard.takes(saved)))
            if order is not None:
                a.clip = storyboard.confirmed_order(saved["id"], a.clip, order)
            elif advice := storyboard.order_advice(folder, len(a.clip)):
                raise ValueError(advice)
        data = plan.assemble(saved, a.clip, a.start, portrait=a.portrait, music=a.music)
        return {**_output(data, a.out), "render": f'zing render "{a.out}"'}
    if cmd == "outcome":
        return {**taste.record(evidence.read(a.plan), a.metric, a.actual, a.baseline), "library": _refresh()}
    if cmd == "library":
        return {"library": _refresh()}
    raise ValueError("Unknown Creative action.")
