"""The drawing kit every lesson uses, so pictures come out tight without hand-tuning each one.

One set of sizes for the whole lesson (tight.cjs fails a lesson that leaves it):
  type    SMALL 44, BODY 56, MID 72, BIG 96, HUGE 124
  lines   THIN 6 (outlines), LINE 10 (arrows and connectors), BOLD 14 (the one curve that matters)
Scenes are written in any coordinates: the stage page scales and centres each scene (a top-level group whose id
starts with "sc") to fill the stage. So compose each scene as one block about 3 wide by 4 tall, keep it full from
its first line to its last, and let later parts appear inside space the block already owns.
"""

import math

INK, PAPER, BLUE, YEL, RED, GRN = "#17171C", "#F4EDE0", "#002C9B", "#FFD23F", "#E4472B", "#17A35B"
BAD, GOOD, WHITE = "#F6B3A6", "#BFE8D0", "#FFFFFF"
SMALL, BODY, MID, BIG, HUGE = 44, 56, 72, 96, 124
THIN, LINE, BOLD = 6, 10, 14


def text_width(text, size):
    """A safe estimate of drawn width: capitals and digits are wide, spaces narrow. Entities count as one letter."""
    import re

    text = re.sub(r"&#?\w+;", "x", text)
    return size * sum(
        0.3 if c == " " else 0.66 if c.isupper() or c.isdigit() else 0.3 if c in "il.,'!:;" else 0.54
        for c in text
    )


class Stage:
    def __init__(self):
        self.els = []

    def add(self, svg):
        self.els.append(svg)

    def scene(self, i, o=0):
        self.add(f'<g id="{i}" data-o="{o}">')

    def end(self):
        self.add("</g>")

    def svg(self):
        return "\n".join(self.els)

    def _shadow(self, x, y, w, h, rx):
        return f'<rect data-shadow="" x="{x + 8}" y="{y + 10}" width="{w}" height="{h}" rx="{rx}" fill="{INK}" opacity=".16"/>'

    def text(self, i, x, y, text, size=BODY, anchor="middle", o=1, color=INK, disp=False):
        cls = ' class="disp"' if disp else ' font-weight="700"'
        self.add(
            f'<text id="{i}" data-o="{o}" data-text x="{x}" y="{y}" text-anchor="{anchor}"{cls} font-size="{size}" style="fill:{color}">{text}</text>'
        )

    def tile(self, i, x, y, w, h, text, size=BODY, fill=WHITE, o=1, color=INK, disp=False):
        """A labelled box. Fails loudly when the words cannot fit, instead of drawing them spilling out."""
        need = text_width(text, size) * (0.95 if disp else 1) + 40
        if need > w:
            raise ValueError(f'tile {i}: "{text}" needs {need:.0f} px at size {size}, the tile is {w} wide')
        cls = ' class="disp"' if disp else ' font-weight="700"'
        self.add(
            f'<g id="{i}" data-o="{o}">{self._shadow(x, y, w, h, 18)}'
            f'<rect id="{i}_bg" data-tween="fill" x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{fill}" stroke="{INK}" stroke-width="{THIN}"/>'
            f'<text id="{i}_t" data-text x="{x + w / 2}" y="{y + h / 2 + size * 0.35}" text-anchor="middle"{cls} font-size="{size}" style="fill:{color}">{text}</text></g>'
        )

    def card(self, i, x, y, w, h, lines, o=1, fill=WHITE):
        """A box with several lines: (text, size, colour, display face?)."""
        body, yy = "", y + 34
        for text, size, color, disp in lines:
            need = text_width(text, size) * (0.95 if disp else 1) + 40
            if need > w:
                raise ValueError(
                    f'card {i}: "{text}" needs {need:.0f} px at size {size}, the card is {w} wide'
                )
            yy += size
            cls = ' class="disp"' if disp else ' font-weight="700"'
            body += f'<text x="{x + w / 2}" y="{yy}" text-anchor="middle"{cls} font-size="{size}" style="fill:{color}">{text}</text>'
            yy += size * 0.32
        if yy + 20 > y + h:
            raise ValueError(f"card {i}: the lines need {yy + 20 - y:.0f} px, the card is {h} tall")
        self.add(
            f'<g id="{i}" data-o="{o}">{self._shadow(x, y, w, h, 20)}'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20" fill="{fill}" stroke="{INK}" stroke-width="{THIN}"/>{body}</g>'
        )

    def machine(self, i, cx, cy, w, h, ver=None, tag="left", o=1):
        """The AI: a blue box with a yellow light and, when given, a version tag beside it."""
        x, y = cx - w / 2, cy - h / 2
        self.add(
            f'<g id="{i}" data-o="{o}">{self._shadow(x, y, w, h, 44)}'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="44" fill="{BLUE}" stroke="{INK}" stroke-width="{THIN}"/>'
            f'<circle id="{i}_light" cx="{cx}" cy="{cy}" r="{h * 0.24:.0f}" fill="{YEL}" stroke="{INK}" stroke-width="{THIN}"/>'
        )
        if ver:
            tx, ty = (
                (cx - 75, y - 120) if tag == "top" else (x - 170 if tag == "left" else x + w + 20, cy - 50)
            )
            self.add(
                f'<g id="{i}_tag"><rect x="{tx}" y="{ty}" width="150" height="100" rx="18" fill="{YEL}" stroke="{INK}" stroke-width="{THIN}"/>'
                f'<text id="{i}_ver" data-text x="{tx + 75}" y="{ty + 70}" text-anchor="middle" font-weight="700" font-size="{BODY}">{ver}</text></g>'
            )
        self.add("</g>")

    def person(self, i, cx, top, s=1.0, o=1):
        """A researcher: head and shoulders, 124 wide and 210 tall at s=1."""
        self.add(
            f'<g id="{i}" data-o="{o}"><circle cx="{cx}" cy="{top + 40 * s}" r="{38 * s}" fill="{WHITE}" stroke="{INK}" stroke-width="{THIN}"/>'
            f'<path d="M{cx - 62 * s} {top + 210 * s} Q{cx - 62 * s} {top + 92 * s} {cx} {top + 92 * s} Q{cx + 62 * s} {top + 92 * s} {cx + 62 * s} {top + 210 * s} Z" '
            f'fill="{YEL}" stroke="{INK}" stroke-width="{THIN}" stroke-linejoin="round"/></g>'
        )

    def line(self, i, d, color=INK, width=LINE, o=0, drawn=False):
        """A stroke that can be drawn on. Hidden and undrawn unless drawn=True."""
        self.add(
            f'<path id="{i}" data-o="{1 if drawn else o}" data-draw="{1 if drawn else 0}" d="{d}" stroke="{color}" stroke-width="{width}" '
            f'stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        )

    def head(self, i, x, y, angle, color=INK, o=0, size=30):
        """An arrowhead whose tip is at (x, y), pointing along `angle` degrees (0 right, 90 down, -90 up)."""
        a = math.radians(angle)
        pts = []
        for dx, dy in ((0, 0), (-size * 1.7, -size * 0.8), (-size * 1.7, size * 0.8)):
            pts.append(
                f"{x + dx * math.cos(a) - dy * math.sin(a):.0f},{y + dx * math.sin(a) + dy * math.cos(a):.0f}"
            )
        self.add(
            f'<polygon id="{i}" data-o="{o}" points="{" ".join(pts)}" fill="{color}" stroke="{color}" stroke-width="{THIN}" stroke-linejoin="round"/>'
        )

    def arrow(self, i, d, tip, angle, color=INK, o=0, drawn=False):
        """A connector with its arrowhead: ids i and i_h. End the path about 30 px short of the tip."""
        self.line(i, d, color, LINE, o, drawn)
        self.head(i + "_h", tip[0], tip[1], angle, color, 1 if drawn else o)

    def object(self, id, body, x=0, y=0, o=1):
        """Place SVG artwork at x, y, leaving its outer group free for animation."""
        self.add(f'<g id="{id}" data-o="{o}"><g transform="translate({x} {y})">{body}</g></g>')

    def write_lesson(self, folder, plan, beats, ground):
        """Write this stage, the script and the plan beside the lesson's make.py."""
        import json
        from pathlib import Path

        folder = Path(folder)
        lesson = {
            "title": plan["question"],
            "topic": plan["question"],
            "ground": ground,
            "terms": [rung["name"] for rung in plan["ladder"]],
            "outro": 5.0,
            "stage": self.svg(),
            "beats": beats,
        }
        for name, data in (("plan", plan), ("lesson", lesson)):
            (folder / f"{name}.json").write_text(
                json.dumps({**data, "version": 1}, indent=1), encoding="utf-8"
            )
        lines = [line for beat in beats for line in beat["lines"]]
        words = sum(len(line["text"].split()) for line in lines)
        ops = sum(len(line.get("ops", [])) for line in lines)
        print("beats", len(beats), "lines", len(lines), "words", words, "ops", ops)

    def write_skit(self, folder, plan, beats, topic, ground):
        """Write a FOR FUN short with a button and the standard short outro."""
        import json
        from pathlib import Path

        lesson = {
            "title": topic,
            "topic": topic,
            "tag": "FOR FUN",
            "ground": ground,
            "terms": [],
            "outro": 3.5,
            "stage": self.svg(),
            "beats": beats,
        }
        for name, data in (("plan", plan), ("lesson", lesson)):
            (Path(folder) / f"{name}.json").write_text(
                json.dumps({**data, "version": 1}, indent=1), encoding="utf-8"
            )
        lines = [line for beat in beats for line in beat["lines"]]
        print(
            "beats",
            len(beats),
            "lines",
            len(lines),
            "words",
            sum(len(line["text"].split()) for line in lines),
            "ops",
            sum(len(line["ops"]) for line in lines),
        )


def fill(at, el, color, delay=0):
    return {"at": at, "delay": delay, "do": "set", "el": el + "_bg", "to": {"attr:fill": color}, "dur": 0.25}


def draw_arrow(at, el, delay=0, dur=0.5):
    return [
        {"at": at, "delay": delay, "do": "draw", "el": el, "dur": dur},
        {"at": at, "delay": delay + dur - 0.08, "do": "show", "el": el + "_h"},
    ]
