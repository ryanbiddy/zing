"""Read local theme files and embed font bytes so tight and render use the same face."""

import base64
import json
import re
from pathlib import Path

from . import LessonError, data_path

MAX_FONT = 10 * 1024 * 1024
COLORS = {
    "ink": "#17171C",
    "paper": "#F4EDE0",
    "blue": "#002C9B",
    "yellow": "#FFD23F",
    "red": "#E4472B",
    "green": "#17A35B",
}


def load(look=None):
    source = Path(look).expanduser().resolve() if look else None
    spec = json.loads(source.read_text(encoding="utf-8")) if source else {}
    if not isinstance(spec, dict):
        raise LessonError("A theme must be a JSON object")
    for name in ("colors", "fonts", "grounds"):
        if name in spec and not isinstance(spec[name], dict):
            raise LessonError(f"Theme {name} must be an object")
    for name in ("wordmark", "end_card"):
        if name in spec and not (isinstance(spec[name], str) and spec[name].strip()):
            raise LessonError(f"Theme {name} needs text")
    colors = {**COLORS, **spec.get("colors", {})}
    grounds = {"paper": colors["paper"], **spec.get("grounds", {})}
    if any(not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)) for v in [*colors.values(), *grounds.values()]):
        raise LessonError("Theme colours and grounds need six-digit hex colours")
    fonts = {}
    for role, default in (("display", "Anton-Regular.ttf"), ("body", "ZingCaption-800.ttf")):
        value = spec.get("fonts", {}).get(role)
        if value and source:
            if not isinstance(value, str) or Path(value).drive or Path(value).root:
                raise LessonError(f"Theme {role} font must be a relative path inside the theme folder: {value}")
            path = (source.parent / value).resolve()
            if not path.is_relative_to(source.parent):
                raise LessonError(f"Theme {role} font must stay inside the theme folder: {value}")
        else:
            path = data_path().parent / "fonts" / default
        if path.suffix.lower() not in (".woff2", ".woff", ".ttf", ".otf") or not path.is_file():
            raise LessonError(f"Theme {role} font must be a local font file: {path}")
        with path.open("rb") as handle:
            data = handle.read(MAX_FONT + 1)
        if len(data) > MAX_FONT:
            raise LessonError(f"Theme {role} font is over 10 MB: {path}")
        fonts[role] = "data:font/" + path.suffix[1:].lower() + ";base64," + base64.b64encode(data).decode("ascii")
    return {
        "colors": colors,
        "grounds": grounds,
        "fonts": fonts,
        "palette": COLORS,
        "wordmark": spec.get("wordmark", "ZING"),
        "end_card": spec.get("end_card", "Zing the damn thing."),
    }
