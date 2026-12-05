"""Accept the drawing kit's passive SVG and the stage's animation vocabulary."""

import math
import re
from html.parser import HTMLParser

TAGS = set("g rect circle path polygon line text ellipse polyline".split())
ATTRS = set(
    (
        "id class style transform opacity fill stroke stroke-width stroke-linecap stroke-linejoin "
        "stroke-dasharray fill-rule text-anchor font-size font-weight x y x1 x2 y1 y2 cx cy r rx ry "
        "width height d points data-o data-draw data-shadow data-text data-fit data-tween"
    ).split()
)
OPS = set("show fade hide dim pulse shake draw undraw text tint camera set label verdict term".split())


def number(value):
    try:
        return type(value) in (float, int) and math.isfinite(value)
    except OverflowError:
        return False


class Drawing(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            self.errors.append(f"stage: unsupported SVG element {tag}")
        for name, value in attrs:
            if name not in ATTRS or "url" in (value or "").lower() and name in ("fill", "stroke", "style"):
                self.errors.append(f"stage: unsupported {tag} attribute {name}")
            if name in ("font-size", "stroke-width") and not re.fullmatch(
                r"(?:\d+(?:\.\d*)?|\.\d+)(?:px)?", value or ""
            ):
                self.errors.append(f"stage: {name} needs a pixel size")
            if name == "style" and not re.fullmatch(
                r"\s*fill:\s*(#[0-9a-f]{3,8}|[a-z]+);?\s*", value or "", re.I
            ):
                self.errors.append("stage: inline style only supports a fill colour")
            if name == "id":
                if (
                    not re.fullmatch(r"[A-Za-z][\w-]*", value or "")
                    or value in self.ids
                    or value
                    in {
                        "stage",
                        "world",
                        "ui",
                        "wm",
                        "topic",
                        "tint",
                        "paper",
                        "cap",
                        "capband",
                        "endcard",
                        "progress",
                        "constructor",
                        "prototype",
                        "toString",
                    }
                    or re.fullmatch(r"(term|lab|ver)\d+", value)
                    or value.endswith("__fit")
                ):
                    self.errors.append(f"stage: duplicate or reserved id {value!r}")
                self.ids.add(value)


def validate_op(op, ids):
    kind = op.get("do")
    errors = []
    at = op.get("at", 0)
    if not number(at) and not (isinstance(at, str) and at):
        errors.append("at must be a word, end, after or seconds")
    if kind not in OPS:
        return [f"unknown operation {kind!r}"]
    if kind not in ("tint", "term", "label", "verdict", "camera") and op.get("el") not in ids:
        errors.append(f"{kind}: name a stage element with el")
    if kind in ("text", "term", "label") and (not isinstance(op.get("text"), str) or not op["text"].strip()):
        errors.append(f"{kind} needs text")
    if kind in ("label", "verdict") and not all(number(op.get(k)) for k in ("x", "y")):
        errors.append(f"{kind} needs numeric x and y")
    if (
        kind == "label"
        and "to" in op
        and not (isinstance(op["to"], list) and len(op["to"]) == 2 and all(map(number, op["to"])))
    ):
        errors.append("label.to needs two coordinates")
    for key in ("x", "y", "r", "delay", "dur", "hold", "cx", "cy", "z"):
        if key in op and not number(op[key]):
            errors.append(f"{key} must be a finite number")
    if kind == "set":
        for key in ("to", "from"):
            values = op.get(key, {} if key == "from" else None)
            if not isinstance(values, dict) or any(
                p
                not in (
                    "o",
                    "x",
                    "y",
                    "s",
                    "r",
                    "draw",
                    "attr:fill",
                    "attr:stroke",
                    "attr:width",
                    "attr:height",
                    "attr:stroke-width",
                    "attr:x",
                    "attr:y",
                    "attr:r",
                )
                or not (
                    number(v) or p in ("attr:fill", "attr:stroke") and re.fullmatch("#[0-9a-fA-F]{6}", str(v))
                )
                for p, v in values.items()
            ):
                errors.append(f"set.{key} needs valid drawing properties")
    return errors
