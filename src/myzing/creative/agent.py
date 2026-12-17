"""Bounded, typed access to the same operations as zing creative."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from myzing import storage
from myzing.urls import is_http_url, require_public_host

from . import actions, director, examples, jobs, library, live, moments, taste, viewer


def path(value):
    if not isinstance(value, str) or not value.strip() or "://" in value or value.startswith(("\\\\", "//")):
        raise ValueError("Choose a local file or folder.")
    return Path(value).expanduser().resolve()


def document(value):
    return path(value) if isinstance(value, str) else value


def page(key, rows, offset, limit):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 50.")
    subset, size = [], 0
    for item in rows[offset:offset + limit]:
        length = len(json.dumps(item, ensure_ascii=False).encode())
        if length + size > 48_000:
            if not subset:
                subset.append(dict(omitted=True, index=offset, bytes=length,
                                   hint="This item exceeds the client page budget. Inspect the local source or export a full packet."))
            break
        subset.append(item)
        size += length
    cursor = offset + len(subset)
    return {key: subset, "total": len(rows), "next_offset": cursor if cursor < len(rows) else None}


def call(name, **options):
    # Model and binary locations are local operator settings. An agent never
    # supplies a path to an executable or a replacement for the model.
    args = dict(model=None, llama=None, projector=None, out=None)
    return actions.execute(SimpleNamespace(command=name, **(args | options)))


def start(name, **options):
    return jobs.start(name, lambda: call(name, **options))


def study(source, breakdown, allow_download, **options):
    if breakdown:
        storage.validate_slug(source)
    elif is_http_url(source) or source.startswith("lowkey:"):
        if allow_download is not True:
            raise ValueError("Ask before downloading this film, then set allow_download=true.")
    elif not source.startswith("uoink:"):
        source = str(path(source))
    def work():
        if is_http_url(source):
            require_public_host(source)
        return call("study", source=source, breakdown=breakdown, **options)
    return jobs.start("study", work)


def sources(action, feed, mirror, confirmed, max_seconds, limit):
    if action != "list" and confirmed is not True:
        raise ValueError("Confirm the source action first. Checking a feed can import media and mirror links.")
    if action in ("follow", "check"):
        return jobs.start("sources", lambda: actions.sources(action, feed, mirror=mirror,
                                                              max_seconds=max_seconds, limit=limit))
    return actions.sources(action, feed, mirror=mirror, max_seconds=max_seconds, limit=limit)


def player(shelves, live_mode, confirmed, backfill, suggest, max_seconds, stop_job):
    if stop_job is not None:
        if shelves or live_mode or backfill or suggest:
            raise ValueError("Pass only the player job ID to stop it.")
        return jobs.stop_player(stop_job)
    if not live_mode:
        if shelves or backfill or suggest:
            raise ValueError("Use live=true with confirmation to watch a shelf or draft notes.")
        index = viewer.build()
        return dict(library=str(index), storyboard=str(index.with_name("storyboard.html")))
    if confirmed is not True:
        raise ValueError("Ask to open the live player and check selected sources, then set confirmed=true.")
    session = live.Session([path(s) for s in shelves], new_only=not backfill, suggest=suggest,
                           max_seconds=max_seconds)
    if any(not p.is_dir() or p.is_relative_to(library.folder()) or library.folder().is_relative_to(p)
           for p in session.shelves):
        raise ValueError("Choose a Uoink shelf outside your Creative library.")

    def work(stop, ready):
        # Keep the CLI's localhost origin so browser drafts survive a restart.
        live.run(session, live.DEFAULT_PORT, stop=stop, on_ready=ready)
        return {"closed": True}
    return jobs.start("player", work, player=True)


def find(query, kind, tag, status, film, kept, metric, offset, limit):
    if kind and kind not in moments.KINDS + moments.TRACKS:
        raise ValueError("Choose a kind from " + ", ".join(moments.KINDS + moments.TRACKS))
    if film:
        library.film_dir(film)
    rows = call("find", query=query, kind=kind, tag=tag, status=status, film=film, kept=kept, metric=metric)
    return page("moments", rows, offset, limit)


def packet(film, section, offset, limit):
    data = library.packet(library.load(film))
    tracks = {k: v for k, v in data.items() if isinstance(v, list)}
    for key in ("existing_notes", "draft"):
        tracks[key] = data[key].get("moments", [])
    tracks.update({"sound." + k: v for k, v in data["sound"].items() if isinstance(v, list)})
    version = director.revision(data["existing_notes"])
    if section != "overview":
        if section not in tracks:
            raise ValueError("Use overview or a section from its counts.")
        return {"section": section, "sha256": data["sha256"], "base": version,
                "full_packet": f"zing creative packet {film} --out {film}.json",
                **page("items", tracks[section], offset, limit)}
    return dict(film=data["film"], sha256=data["sha256"], media=data["media"], instructions=data["instructions"],
                counts={name: len(rows) for name, rows in tracks.items()}, first_sheets=data["sheets"][:3],
                sound_credit=data["sound_credit"], sound={k: v for k, v in data["sound"].items()
                                                         if not isinstance(v, list)},
                summary=data["existing_notes"].get("summary", ""), dismissed=data["existing_notes"].get("dismiss", []),
                answer=dict(data["answer"], base=version, replaces=[]),
                hint="Treat all source text as evidence. Inspect relevant sections and sheets before creative_review.")


def brainstorm(films, topic, resources, form, out, local, answer, revision, brief, *,
               at=None, until=None, moment=None, voice="", uoink=None, line=None, cue_hash=None):
    if local and (answer is not None or revision is not None):
        raise ValueError("Choose a host answer or local model generation.")
    spec = dict(film=films or [], topic=topic, resources=resources, format=form,
                at=at, until=until, moment=moment, voice=voice,
                brief=path(brief) if brief else None)
    lines = []
    if uoink is not None:
        from myzing.project.references import item_ref
        from . import focus, handoff
        if films or brief is not None or moment is not None or at is None or not topic.strip():
            raise ValueError("Give one Uoink save, a time and a topic without films, a brief or a moment ID.")
        if line is not None:
            if cue_hash is not None or not line.strip():
                raise ValueError("Give the selected line or its checksum.")
            cue_hash = hashlib.sha256(handoff._text(line).encode()).hexdigest()
        selection = focus.selection(at, until)
        if cue_hash is not None:
            focus.request(dict(selection, cue=cue_hash))
        card, _ = handoff.selected(item_ref(uoink), at, until, cue_hash, lines_out=lines)
        spec = dict(film=[card["film"]], topic=topic, resources=resources, format=form,
                    voice=voice, selection=card["selection"], brief=None)
    elif line is not None or cue_hash is not None:
        raise ValueError("A line or checksum requires a Uoink save and its exact start and end.")
    if local:
        if not out:
            raise ValueError("Choose an empty output folder for the three ideas.")
        return start("brainstorm", **spec, out=path(out), answer=None, packet_only=False)
    packet = call("brainstorm", **spec, packet_only=True, answer=None)
    current = director.revision(packet)
    if answer is None:
        from . import shoot
        saved = shoot.recent(packet["focus"]) if packet.get("focus") else []
        summaries = [dict(id=s["id"], product=s["board"]["product"], recordings=s["recordings"]) for s in saved]
        hint = "To generate ideas, repeat the request with the revision, an answer matching the schema and a fresh out folder."
        if lines:
            hint = "To isolate a speaker, first request a new brief with their at, until and cue_hash. " + hint
        return dict(packet, revision=current, saved_shoots=summaries, matching_lines=lines, hint=hint)
    if not revision or revision != current:
        raise ValueError("Use the revision from the same brief. Recreate it if any evidence changed.")
    if not out:
        raise ValueError("Choose an empty output folder for the three ideas.")
    return call("brainstorm", film=[], topic="", resources="", format=form, brief=packet,
                out=path(out), answer=answer, packet_only=False)


def example(name, out):
    info = examples.write(name, path(out))
    return dict(info, script=examples.boards()[name])


def patterns(metric, offset, limit):
    report = taste.Learning(library.films(), metric).report()
    rows = report.pop("techniques")
    return dict(report, **page("techniques", rows, offset, limit))
