"""A portable, offline index. No server, third-party assets or injected source markup."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from myzing import storage

from . import director, library, moments, sound, sources, storyboard, taste


def _card(film, learning):
    # A preference or a score change must not invalidate a checked correction.
    entries = [dict(m, choice=learning.choices.get(m["id"]), score=learning.score(m))
               for m in library.entries(film, with_tracks=True)]
    return {
        "reviewVersion": director.revision(film["director"]) if film["director"] else "",
        **{k: film[k] for k in ("id", "sha256", "title", "author", "duration", "mode", "ref", "frames", "cuts")},
        "hasAudio": film.get("has_audio", False), "arrival": film.get("arrival", 0),
        "credit": film.get("credit", {}) | {"url": sound.sound_link(film.get("credit", {}).get("url"))},
        "url": sources.link(film["url"]), "summary": film["director"].get("summary", ""),
        "moments": entries, "cadence": moments.cadence(film),
        "warning": film["warnings"],
    }


def build() -> Path:
    with library.lock():
        films = library.films()
        learning = taste.Learning(films)
        use = sound.recent(films)
        records = [dict(_card(film, learning), soundUse=use.get(film["id"])) for film in films]
        key = hashlib.sha256(str(library.folder()).encode()).hexdigest()[:16]
        data = {"films": records, "aliases": moments.ALIASES, "patterns": learning.report(), "libraryKey": key,
                "kinds": moments.KINDS, "recorded": learning.recorded,
                "reports": {name: taste.Learning(films, name).report() for name in taste.METRICS if name != learning.metric}}
        # JSON is a data island. The HTML parser must never see a closing script
        # tag, even in a transcript quoted by a reviewer.
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        text = raw.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
        template = (Path(__file__).parents[1] / "_data/creative/library.html").read_text("utf-8")
        path = library.folder() / "index.html"
        # The offline board needs a readable label for a deep link. Resolve the
        # full evidence afresh in Zing before building a brief or a shoot.
        marks = {m["id"]: [f["id"], m["start"], m["end"], m["title"], m["status"], m["what"][:300]]
                 for f in records for m in f["moments"]}
        storage._write_atomic(path.with_name("storyboard.html"),
                              storyboard.render(storyboard.records(films), key=key, marks=marks))
        storage._write_atomic(path, template.replace("__LIBRARY_DATA__", text))
        return path
