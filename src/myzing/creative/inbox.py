"""Read completed items from selected Uoink shelves without touching the originals."""

from __future__ import annotations

import hashlib
from pathlib import Path
import stat
import time

from myzing.match.process import run_lock

from . import evidence, library, sources


def _plain(path):
    """Don't follow a shelf entry into a symlink or a Windows junction."""
    info = path.lstat()
    return (not stat.S_ISLNK(info.st_mode) and
            not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _stamp(side):
    s = side.stat()
    return [s.st_size, s.st_mtime_ns]


def _items(shelf):
    for folder in shelf.iterdir():
        if folder.name.startswith((".", "_")):
            continue
        try:
            if not _plain(folder) or not folder.is_dir():
                continue
            side = folder / (folder.name + ".json")
            if side.is_file() and _plain(side):
                yield side, _stamp(side)
        except FileNotFoundError:
            continue  # Uoink can move an item to another shelf mid-scan.


def _key(path):
    return hashlib.sha256(path.as_uri().encode("utf-8")).hexdigest()


def _complete(side, raw, cutoff):
    """Wait for a referenced file. Never fetch a missing movie from the saved URL."""
    if raw.get("media_file") is not None:
        path = sources._retained(side.parent, raw["media_file"])
        return path.is_file() and _plain(path) and path.stat().st_mtime <= cutoff
    if not (raw.get("transcript") or raw.get("screenshots")):
        return False
    if raw.get("screenshots"):
        folder = sources._child(side.parent, "screenshots")
        if not folder.is_dir() or not _plain(folder):
            return False
        for still in raw["screenshots"]:
            if not isinstance(still, dict) or not isinstance(still.get("filename"), str):
                raise ValueError("Invalid saved screenshot.")
            path = sources._child(folder, still["filename"])
            if not path.is_file() or not _plain(path) or path.stat().st_mtime > cutoff:
                return False
    return True


def _match(source):
    """A mirrored post can return through Uoink with just stills and words."""
    identity = sources.post_id(source.url)
    if not identity and not source.video:
        return None
    for film in library.films():
        if not film["movie"] or abs(film["duration"] - source.duration) > 1:
            continue
        if source.video:
            if source.digest not in (film["sha256"], film["source_sha256"]):
                continue  # A retained edit has its own content identity.
        elif sources.post_id(film["url"]) != identity:
            continue
        if (library.film_dir(film["id"]) / film["movie"]).is_file():
            return film
    return None


def _attach(film, source):
    """Fill gaps in a public study without replacing checked work or its original media."""
    if film.get("uoink") or film["ref"].startswith("uoink:"):
        return False
    cues = [dict(c, end=min(c["end"], film["duration"])) for c in source.cues
            if c["start"] < film["duration"]] if not film["speech"] else []
    with library.lock():
        folder = library.film_dir(film["id"])
        if library.load(film["id"])["sha256"] != film["sha256"]:
            raise ValueError("The film changed during import.")
        evidence.save(folder / "uoink.json", dict(sha256=film["sha256"], ref=source.ref,
                                                  speech=cues, credit=source.credit))
    return True


def sync(shelves, *, new_only=False, limit=8, max_seconds=600, settle=0, now=None, active=None):
    """Bound the work per visit. A bad or half-written save never moves a cursor."""
    if not shelves or not 1 <= limit <= 100 or not 1 <= max_seconds <= 86400:
        raise ValueError("Choose a shelf, a batch of 1 to 100 saves and a maximum duration in seconds.")
    now = time.time() if now is None else now
    # An explicit one-shot sync has no settling delay. File clocks on Windows
    # can lead the process clock even just after an atomic write.
    cutoff = now - settle if settle else float("inf")
    root = library.folder()
    paths = list(dict.fromkeys(Path(p).expanduser().resolve() for p in shelves))
    if any(not p.is_dir() or p.is_relative_to(root.resolve()) or root.resolve().is_relative_to(p)
           for p in paths):
        raise ValueError("Select a Uoink shelf folder outside the creative library.")
    state_file = root / ".inbox" / "shelves.json"
    result = dict(shelves=[p.name for p in paths], imported=[], linked=0, reused=0, skipped=0, baseline=0,
                  waiting=0, pending=0, errors=[])
    with run_lock(root, folder=".inbox", busy_message="A shelf scan is already running."):
        data = evidence.read(state_file) if state_file.is_file() else {}
        if not isinstance(data, dict):
            raise ValueError("Invalid shelf history.")
        todo = []
        changed = False
        for shelf in paths:
            changed |= _key(shelf) not in data
            initialize = new_only and _key(shelf) not in data
            state = data.setdefault(_key(shelf), {"items": {}})
            if not isinstance(state, dict) or not isinstance(state.get("items"), dict):
                raise ValueError("Invalid shelf history.")
            for side, stamp in _items(shelf):
                key = _key(side)
                row = state["items"].get(key, {})
                # Baseline by membership, not mtime. Moved saves often keep an old mtime.
                if initialize:
                    state["items"][key] = {"before": True}
                    result["baseline"] += 1
                    continue
                if new_only and row.get("before"):
                    continue
                if row.get("stamp") == stamp and (row.get("skip") == max_seconds or
                        row.get("film") and (library.film_dir(row["film"]) / "film.json").is_file()):
                    continue
                if stamp[1] > cutoff * 1_000_000_000:
                    result["waiting"] += 1
                    continue
                todo.append((stamp[1], side, stamp, state["items"], key))
        if changed:
            evidence.save(state_file, data)
        count = 0
        for pos, (_, side, stamp, items, key) in enumerate(sorted(todo, key=lambda t: t[0])):
            if count >= limit or active and not active():
                result["pending"] += len(todo) - pos
                break
            try:
                raw = evidence.read(side)
                if not isinstance(raw, dict):
                    raise ValueError("Invalid save.")
                if raw.get("source_type") in ("page", "podcast", "podcast_episode", "reddit_thread") or (
                    raw.get("duration_seconds") is not None and
                    evidence.number(raw["duration_seconds"], "Duration") > max_seconds
                ):
                    items[key] = {"stamp": stamp, "skip": max_seconds}
                    result["skipped"] += 1
                    continue
                if not _complete(side, raw, cutoff):
                    result["waiting"] += 1
                    continue
                source = sources.saved_folder(side.parent)
                if _stamp(side) != stamp or source.duration > max_seconds:
                    result["waiting"] += 1
                    continue
                film = _match(source)
                if film:
                    created = False
                    result["linked"] += int(_attach(film, source))
                else:
                    source.automatic = True
                    film, created = library.capture(source)
                count += 1
                if created:
                    result["imported"].append({"id": film["id"], "title": film["title"], "mode": film["mode"]})
                else:
                    result["reused"] += 1
                if _stamp(side) == stamp:
                    items[key] = {"stamp": stamp, "film": film["id"]}
                    evidence.save(state_file, data)
                else:
                    result["waiting"] += 1
            except (ValueError, RuntimeError, OSError, ImportError, RecursionError, TypeError) as exc:
                result["errors"].append({"item": side.parent.name, "reason": str(exc)[:200]})
        if result["skipped"]:
            evidence.save(state_file, data)
    return result
