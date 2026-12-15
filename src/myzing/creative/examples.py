"""Original, editable shoots that work in a clean installation without a library."""

from __future__ import annotations

import base64
from pathlib import Path

from . import evidence, library, plan, prepare, storyboard

DATA = Path(__file__).parents[1] / "_data" / "creative"
# Index into a 2 x 2 sheet of original, generated framing guides. Screen
# inserts have no stock image. The creator records their own product.
CELLS = {"park": (0, 1, 2, 3, None, None, 0), "mugs": (0, 1, 2, 2, 0, 0, 3)}
NAMES = ("park", "mugs", "presenter")


def boards():
    data = evidence.read(DATA / "examples.json")
    return {name: storyboard.validate(data[name], {storyboard.ORIGINAL}) for name in NAMES}


def photos(name, board):
    if name not in CELLS:
        return {}
    src = base64.b64encode((DATA / f"{name}.webp").read_bytes()).decode("ascii")
    result = {"sheet": "data:image/webp;base64," + src}
    for i, cell in enumerate(CELLS[name]):
        if cell is not None:
            result[str(i)] = dict(cell=cell, caption="AI framing guide · " + board["shots"][i]["title"])
    return result


def write(name, out):
    """A separate folder per example. No linked media, private notes or ratings."""
    if name not in NAMES:
        raise ValueError("Choose park, mugs or presenter.")
    dest = library.export_path(Path(out))
    with plan.claim(dest):
        return _write(name, dest)


def _write(name, dest):
    board = boards()[name]
    data = storyboard.make_plan(board)
    target = dest / "zing-storyboard.json"
    takes = dest / "Takes"
    rehearsal = dest / "rehearse.html"
    if (target.exists() and evidence.read(target) != board or takes.is_symlink() or rehearsal.is_symlink() or
            takes.exists() and not takes.is_dir()):
        raise ValueError("Choose a fresh shoot folder. Existing work was left in place.")
    if not (dest / "plan.json").exists() and any(p.name != plan.EXPORT_LOCK for p in dest.iterdir()):
        raise ValueError("Choose an empty folder for the example.")
    file = plan.write_claimed(data, dest, photos=photos(name, board))
    if not target.exists():
        evidence.save(target, board)
    takes.mkdir(exist_ok=True)
    if not rehearsal.exists():
        prepare.write_claimed(prepare.inspect(data, None), rehearsal)
    return dict(example=name, title=data["product"], plan=str(file), board=str(target),
                storyboard=str(dest / "storyboard.html"), shot_list=str(dest / "shot-list.md"),
                rehearsal=str(rehearsal),
                takes_folder=str(takes), beats=len(data["shots"]), takes=len(storyboard.takes(data)),
                duration=data["duration"], aspect=data["aspect"],
                next="Open storyboard.html to see the shots and rehearse.html to practice. Record into Takes, then run creative prepare.")
