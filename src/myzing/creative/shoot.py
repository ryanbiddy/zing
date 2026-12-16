"""Creator-chosen shoot folders for the local player, addressed by the cut, never a browser path."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from myzing import storage
from . import evidence, library, plan, prepare, storyboard

# Bound the amount of work on opening a moment. All older cuts stay on disk.
RECENT_CUTS = 10


def _root() -> Path:
    return storage.workspace_root().resolve() / "shoots"


def _local(path: Path) -> Path:
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Choose a Zing workspace without redirected shoot files.")
    return path


def _latest(card) -> Path:
    # A corrected transcript or note must never reopen a different version's board.
    key = hashlib.sha256(json.dumps(card, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return _local(_root() / "selected" / (key + ".json"))


def _directory(ident) -> Path:
    if not isinstance(ident, str) or not library.FILM_ID.fullmatch(ident):
        raise ValueError("That shoot is no longer available.")
    return _local(_root() / ident)


def _ids(pointer: Path) -> list[str]:
    if not pointer.is_file():
        return []
    index = evidence.read(pointer)
    earlier = index.get("earlier", [])
    ids = [index["id"], *(earlier[:RECENT_CUTS] if isinstance(earlier, list) else [])]
    return list(dict.fromkeys(i for i in ids if isinstance(i, str) and library.FILM_ID.fullmatch(i)))[:RECENT_CUTS]


def recent(card) -> list[dict]:
    """Offer only explicitly saved, intact cuts for the exact selected moment."""
    try:
        ids = _ids(_latest(card))
        if not ids:
            return []
        refs = storyboard.records(library.films())
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return []
    cuts = []
    for ident in ids:
        try:
            folder = _directory(ident)
            data = evidence.read(_local(folder / "plan.json"))
            if data.get("id") != ident or data.get("focus") != card:
                continue
            # Current technique tags matter when learning, not rehearsing.
            plan.check_plan(data, require_library=False)
            board = storyboard.from_plan(data, refs)
            takes = _local(folder / "Takes")
            recordings = sum(1 for p in takes.glob("*") if p.stem.isdigit()
                             and p.suffix.lower() in storyboard.TAKE_TYPES and _local(p).is_file())
            cuts.append({"id": ident, "board": board, "recordings": recordings})
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            continue  # One missing or altered cut should not hide the others.
    return cuts


def resume(card) -> dict | None:
    cuts = recent(card)
    return cuts[0]["board"] if cuts else None


def save(board) -> dict:
    """Save a new cut or check its existing numbered takes. Never move a recording."""
    if not isinstance(board, dict) or "focus" not in board:
        raise ValueError("Select a moment and direct a pitch before saving this shoot.")
    data = storyboard.make_plan(board)
    folder = _directory(data["id"])
    for name in ("plan.json", "shot-list.md", "storyboard.html", "rehearse.html", "Takes"):
        _local(folder / name)
    pointer = _latest(data["focus"])
    with plan.claim(folder):
        plan.write_claimed(data, folder)
        takes = folder / "Takes"
        for item in takes.iterdir():
            if item.suffix.lower() in storyboard.TAKE_TYPES:
                _local(item)
        report = prepare.inspect(data, takes)
        # Two windows can save different cuts of the same moment concurrently.
        # Keep only IDs here. Never trust a saved path or a browser-supplied ID.
        with plan.claim(pointer.parent):
            earlier = [i for i in _ids(pointer) if i != data["id"]]
            evidence.save(pointer, {"id": data["id"], "earlier": earlier[:RECENT_CUTS - 1]})
    return {"id": data["id"], "folder": str(folder), "takes_folder": str(takes),
            "ready": report["ready_to_assemble"],
            "takes": [{key: row[key] for key in ("take", "file", "state", "required", "action", "warnings")}
                      for row in report["takes"]]}
