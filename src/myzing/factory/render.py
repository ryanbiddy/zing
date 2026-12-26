"""Render one clip: a deterministic seek(t) page captured frame by frame in a local browser, then encoded by FFmpeg."""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit
from urllib.request import url2pathname

from myzing.study.proc import MEDIA_DEMUXERS
from . import campaign, color, cutout, depth, scenes, tools, upscale, volume
from .plan import headline_until, is_story_shot, renderable_shot
from .tools import FactoryError, data_path, ffmpeg, ffprobe, node_sidecar, numbered, run, sidecar_env

SHAPES = {"9x16": (1080, 1920), "4x5": (1080, 1350), "1x1": (1080, 1080), "16x9": (1920, 1080)}
VIDEO = (".mp4", ".mov", ".webm", ".gif")


def scale(cfg: dict) -> int:
    uhd = cfg.get("uhd", False)
    if not isinstance(uhd, bool):
        raise FactoryError("uhd must be true or false")
    return 2 if uhd else 1


def warn_uhd(project: Path, say=print) -> None:
    path = project / "factory.json"
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if scale(cfg) == 1:
        return
    src = json.loads((project / "source.json").read_text(encoding="utf-8"))
    got = run(ffprobe(), "-v", "error", "-format_whitelist", MEDIA_DEMUXERS, "-select_streams", "v:0", "-show_entries", "stream=width,height",
              "-of", "json", src["media"], capture_output=True, text=True, encoding="utf-8")
    video = json.loads(got.stdout)["streams"][0]
    short = min(video["width"], video["height"])
    if short < 2160:
        say(f"source is {short}p; 4K output will be upscaled")


def user_packs() -> Path:
    """Learned and hand-made packs live in the workspace, beside the built-in ones."""
    from myzing.storage import workspace_root
    return workspace_root() / "factory" / "packs"


def themes() -> list[str]:
    return sorted({p.stem for p in data_path("themes").glob("*.json")} | {p.stem for p in user_packs().glob("*.json")})


def theme_path(name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise FactoryError(f"bad style pack name {name!r}: use lowercase letters, digits and dashes")
    for path in (user_packs() / f"{name}.json", data_path("themes", f"{name}.json")):
        if path.is_file():
            return path
    raise FactoryError(f"unknown style pack {name!r}; choose from {', '.join(themes())}")


def theme(name: str) -> dict:
    return json.loads(theme_path(name).read_text(encoding="utf-8"))


def card_theme(pack: dict, shots: list[dict]) -> dict:
    """A story card can also appear in an older or user-defined pack."""
    if any(is_story_shot(s) for s in shots):
        defaults = json.loads(data_path("themes", "story.json").read_text(encoding="utf-8"))
        return {**{k: v for k, v in defaults.items() if k.startswith("story_")}, **pack}
    return pack


def pack_data(pack: str | dict) -> tuple[dict, dict, list[str]]:
    folder = None
    try:
        if isinstance(pack, str):
            path = theme_path(pack)
            folder, pack = path.with_suffix(""), json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, FactoryError) as exc:
        return {}, {}, [str(exc)]
    if not isinstance(pack, dict):
        return {}, {}, ["a style pack must be a JSON object"]
    errors, assets = [], {}

    def asset(file, extensions, label):
        if not isinstance(file, str) or not file or "\0" in file:
            errors.append(f"{label} needs a file name")
            return
        p = Path(file.replace("\\", "/"))
        if p.is_absolute() or PureWindowsPath(file).anchor or ".." in p.parts or ":" in file:
            errors.append(f"{label} file {file!r} must stay inside the pack folder")
            return
        if p.suffix.lower() not in extensions:
            errors.append(f"{label} file {file!r} has a bad extension; use {', '.join(extensions)}")
            return
        if folder is None:
            errors.append(f"{label} file {file!r} needs a named style pack to locate its folder")
            return
        try:
            root, resolved = folder.resolve(), (folder / p).resolve()
            if not resolved.is_relative_to(root):
                errors.append(f"{label} file {file!r} must stay inside the pack folder")
            elif not resolved.is_file():
                errors.append(f"{label} file {file!r} is missing")
            else:
                return resolved.as_uri()
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"{label} file {file!r} cannot be read; {exc}")

    fonts = pack.get("fonts", [])
    if not isinstance(fonts, list):
        errors.append("fonts must be a list")
        fonts = []
    families, loaded = set(), []
    for font in fonts:
        if not isinstance(font, dict) or not isinstance(font.get("family"), str) or not font["family"].strip():
            errors.append("each font needs a family name")
            continue
        family = font["family"]
        families.add(family.casefold())
        weight, style = font.get("weight", 400), font.get("style", "normal")
        if type(weight) is not int or not 1 <= weight <= 1000:
            errors.append(f"font {family!r} weight must be an integer from 1 to 1000")
        if style not in ("normal", "italic", "oblique"):
            errors.append(f"font {family!r} style must be normal, italic or oblique")
        src = asset(font.get("file"), (".ttf", ".otf", ".woff", ".woff2"), f"font {family!r}")
        if src:
            loaded.append({"family": family, "file": font["file"], "weight": weight, "style": style, "src": src})
    if loaded:
        assets["fonts"] = loaded
    scene = data_path("scene.html").read_text(encoding="utf-8")
    families.update(f.strip(" '\"").casefold() for f in re.findall(r"@font-face\s*\{\s*font-family:([^;]+);", scene))

    def faces(fields, prefix=""):
        for key, value in fields.items():
            if key.endswith("_font") or key == "font":
                if not isinstance(value, str) or value.casefold() not in families:
                    errors.append(f"{prefix}{key} uses unknown font family {value!r}")
            elif isinstance(value, dict):
                faces(value, f"{prefix}{key}.")

    faces(pack)

    def css(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items():
                if k not in ("fonts", "logo"):
                    css(v, f"{key}.{k}" if key else k)
        elif isinstance(value, list):
            for v in value:
                css(v, key)
        elif isinstance(value, str):
            value = re.sub(r"/\*.*?\*/", "", value, flags=re.S)
            value = re.sub(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)",
                           lambda m: chr(int(m[1], 16) or 0xfffd) if m[1] and int(m[1], 16) <= 0x10ffff else m[2] or "\ufffd", value)
            if re.search(r"(?:url|src|(?:-webkit-)?image(?:-set)?|(?:-webkit-)?cross-fade|paint|element)\s*\(|@import", value, re.I):
                errors.append(f"{key} cannot reference resources; use the pack's fonts and logo")

    css(pack)
    for key, choices in (("motion", ("still",)), ("captions", ("band", "pop")),
                         ("look", ("desk", "editorial", "newsroom", "story"))):
        if key in pack and pack[key] not in choices:
            errors.append(f"{key} must be {' or '.join(choices)}")
    if pack.get("captions") == "pop" and "look" not in pack:
        errors.append("captions pop needs a look: desk, editorial, newsroom or story")
    for key in ("scenes", "cap_glow"):
        if key in pack and type(pack[key]) is not bool:
            errors.append(f"{key} must be true or false")
    if "cap_accents" in pack:
        colors = pack["cap_accents"]
        if not isinstance(colors, list) or not colors or any(
                not isinstance(c, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors):
            errors.append("cap_accents needs one or more six-digit hex colors")
    for key in ("vignette_strength", "logo_opacity", "cap_center", "cap_center_other", "cap_accent_glow", "cap_white_glow"):
        bound = 100 if key.endswith("_glow") else 1
        if key in pack and (type(pack[key]) not in (float, int) or not 0 <= pack[key] <= bound):
            errors.append(f"{key} must be a number from 0 to {bound}")
    pos, height = pack.get("logo_pos", "top-right"), pack.get("logo_h", 72)
    if pos not in ("top-left", "top-right", "bottom-right", "under-captions"):
        errors.append("logo_pos must be top-left, top-right, bottom-right or under-captions")
    if type(height) not in (int, float) or not math.isfinite(height) or height <= 0:
        errors.append("logo_h must be a positive number")
    if "logo" in pack:
        src = asset(pack["logo"], (".svg", ".png"), "logo")
        if src:
            assets["logo"] = {"file": pack["logo"], "src": src, "pos": pos, "h": height}
    return pack, assets, errors


def project_logo(project: Path, pack: dict, assets: dict) -> dict:
    logo = project / "logo.png"
    if pack.get("logo_pos") == "under-captions" and logo.is_file():
        from myzing.color.media import sha256
        return {**assets, "logo": {"file": logo.name, "sha256": sha256(logo), "src": logo.resolve().as_uri(), "pos": "under-captions",
                                   "h": pack.get("logo_h", 72)}}
    return assets


def check_pack(pack: str | dict) -> list[str]:
    return pack_data(pack)[2]


def suffix(shape: str, pack: str) -> str:
    return ("" if shape == "9x16" else f"-{shape}") + ("" if pack in ("zing", "desk") else f"-{pack}")


def quotes(shots: list[dict], words: list[dict]) -> list[dict]:
    """Quote shots become moments where the captions take over: the quoted words, the marked ones, and the window.

    The shot itself turns solo, so around the quote the speaker carries on with normal captions.
    """
    from .plan import _norm, tokens
    toks, owner = tokens(words)
    out = []
    for s in shots:
        g = s.get("graphic") or {}
        if s.get("layout") != "graphic" or g.get("kind") != "quote":
            continue
        s["layout"] = "solo"
        want, marked = [], []
        for part in re.split(r"(\*[^*]+\*)", str(g.get("text", ""))):
            for tok in _norm(part.strip("*")).split():
                want.append(tok)
                marked.append(part.startswith("*"))
        n = len(want)
        starts = [k for k in range(len(toks) - n + 1) if n and toks[k:k + n] == want]
        if not starts:
            continue
        k = min(starts, key=lambda k: abs(words[owner[k]]["os"] - s["from"]))   # a line said twice: the one at the shot
        a, b = owner[k], owner[k + n - 1]
        q = {"a": a, "b": b, "marks": sorted({owner[k + j] for j in range(n) if marked[j]}),
             "from": round(words[a]["os"] - .12, 3), "to": round(words[b]["oe"] + .8, 3)}
        if not out or q["from"] >= out[-1]["to"]:
            out.append(q)
    return out


def story_window(shot: dict, last: float, headline: float, warnings: list[str] | None = None) -> dict | None:
    """Keep the claim and each fact with enough time to read before the cut."""
    start = shot["from"]
    end = min(shot["to"], last, start + 6)
    g = shot["graphic"]
    count = len(g["claim"].split())
    if start < max(2, headline) or round(start + max(3, .35 * count + .5), 3) > end:
        if warnings is not None:
            warnings.append(f"Dropped story at {start:g}s: no readable window for the claim.")
        return None
    kept, read_end = [], start
    for fact in g["facts"]:
        size = len(fact["text"].split())
        finish = round(fact["at"] + min(2.5, .28 * size + .5), 3)
        if fact["at"] < start or finish > end:
            if warnings is not None:
                warnings.append(f"Dropped story fact at {fact['at']:g}s ({fact['text']}): "
                                f"outside the readable window {start:g}–{end:g}s.")
            continue
        kept.append(fact)
        count += size
        read_end = max(read_end, finish)
    stop = min(end, max(start + max(3, .35 * count + .5), read_end))
    return {**shot, "to": round(stop, 3), "graphic": {**g, "facts": kept}}


def timeline(plan: dict, words: dict, look: str | None = None, limit: float | None = None) -> tuple[float, list[dict], list[dict]]:
    duration = round(words["words"][-1]["oe"] + 0.45, 3) if words.get("words") else words.get("duration", 0)
    shots = sorted((renderable_shot(s) for s in plan["shots"]), key=lambda s: s["from"])
    if shots and is_story_shot(shots[0]) and shots[0]["from"] > 0:
        shots.insert(0, {"from": 0, "layout": "solo"})  # Keep the card at its spoken time.
    card = next((s["from"] for s in shots if (s.get("graphic") or {}).get("kind") == "endcard"), None)
    if card is not None:                               # an end card holds for three seconds, bounded even for a
        last = words["words"][-1]["oe"] if words.get("words") else duration   # hand-edited plan
        duration = max(duration, round(min(card, last + 3.0) + 3.0, 3))
    for i, s in enumerate(shots):
        s["idx"] = i
        s["to"] = shots[i + 1]["from"] if i + 1 < len(shots) else duration + 1
    if shots:
        shots[0]["from"] = 0
    last = words["words"][-1]["oe"] if words.get("words") else words.get("duration", 0)
    headline = headline_until(plan, words.get("words", []), look)
    if look:
        endcard = limit is None or last + 1.8 <= limit
        duration = round(last + 1.8, 3) if endcard else duration
        kept, cards, stories = [], [], 0
        for s in shots:
            s = dict(s)
            g = s.get("graphic") or {}
            if g.get("kind") == "endcard":
                continue
            s["to"] = min(s["to"], last)
            if is_story_shot(s):
                story = story_window(s, last, headline)
                if story and stories < 2 and not any(c["to"] > story["from"] for c in cards):
                    cards.append(story)
                    stories += 1
                continue
            if s.get("layout") in ("split", "front") or g.get("kind") in ("counter", "quote"):
                s["from"] = max(3, s["from"])
            if g.get("kind") in ("counter", "quote"):
                text = str(g.get("text", "")) if g["kind"] == "quote" else f"{g.get('value', '')} {g.get('label', '')}"
                count = len(text.split())
                if len(cards) >= 2 or (g["kind"] == "quote" and count > (10 if look == "editorial" else 12)):
                    continue
                s["from"] = max(s["from"], cards[-1]["to"] if cards else 0)
                hold = max(1.2, .35 * count + .5)
                if s["from"] + hold > last:
                    continue
                s["to"] = min(last, max(s["to"], s["from"] + hold))
                cards.append(s)
            else:
                if g.get("kind") in ("list", "funnel", "title"):
                    text = " ".join([str(g.get("title", "")), str(g.get("text", "")),
                                     *(str(r.get("text", "")) for r in g.get("items", [])),
                                     *(f"{r.get('text', r.get('value', ''))} {r.get('label', '')}" for r in g.get("rows", []))])
                    hold = max(1.2, .35 * len(text.split()) + .5)
                    s["to"] = min(s["to"], s["from"] + hold + 1)
                if s["to"] > s["from"]:
                    kept.append(s)
        edges = sorted({0, last, *(v for s in kept + cards for v in (s["from"], s["to"]))})
        shots = []
        for a, b in zip(edges, edges[1:]):
            s = next((s for s in reversed(cards + kept) if s["from"] <= a < s["to"]), {"layout": "solo"})
            s = next((s for s in cards if s["from"] <= a < s["to"]), s)
            content = {k: v for k, v in s.items() if k not in ("from", "to", "idx")}
            if shots and {k: v for k, v in shots[-1].items() if k not in ("from", "to", "idx")} == content:
                shots[-1]["to"] = b
            else:
                shots.append({**content, "from": a, "to": b, "idx": len(shots)})
        shots.append({"from": last, "to": duration, "idx": len(shots), "layout": "graphic" if endcard else "solo",
                      **({"graphic": {"kind": "endcard", "name": plan.get("hook", "").replace("*", "")}} if endcard else {})})
        return duration, shots, []
    bounded, stories = [], []
    for s in shots:
        if is_story_shot(s):
            story = story_window(s, last, headline) if len(stories) < 2 else None
            if story:
                bounded.append(story)
                stories.append(story)
                if story["to"] < s["to"]:
                    bounded.append({"from": story["to"], "to": s["to"], "layout": "solo"})
            else:
                bounded.append({"from": s["from"], "to": s["to"], "layout": "solo"})
        else:
            bounded.append(s)
    for i, s in enumerate(bounded):
        s["idx"] = i
    moments = quotes(bounded, words.get("words", []))
    moments = [q for q in moments if not any(q["from"] < s["to"] and q["to"] > s["from"] for s in stories)]
    return duration, bounded, moments


def story_cut(pack, rows) -> bool:
    """The speaker-and-stills cut: always for a glow pack, otherwise only once a still is attached."""
    return bool(pack.get("scenes") and (pack.get("cap_glow") or any(r.get("status") == "attached" for r in rows)))


def clip_timeline(plan, words, pack, rows, limit=None):
    if story_cut(pack, rows):
        duration = round((words["words"][-1]["oe"] if words.get("words") else words.get("duration", 0)) + .45, 3)
        return duration, scenes.shots(rows, duration), []
    return timeline(plan, words, pack.get("look"), limit)


def picture_crop(files: list[Path]) -> list[int] | None:
    from PIL import Image
    boxes = []
    for i in sorted({round(j * (len(files) - 1) / 4) for j in range(5)}):
        with Image.open(files[i]) as img:
            w, h = img.size
            box = img.convert("L").point(lambda p: 255 if p > 16 else 0).getbbox()
            if box:
                boxes.append(box)
    if not boxes:
        return None
    l, t = min(b[0] for b in boxes), min(b[1] for b in boxes)
    r, b = max(b[2] for b in boxes), max(b[3] for b in boxes)
    if not (w*.01 <= min(l, w-r) <= max(l, w-r) <= w*.25 and abs(l-(w-r)) <= max(2, w*.01)):
        l, r = 0, w
    if not (h*.01 <= min(t, h-b) <= max(t, h-b) <= h*.25 and abs(t-(h-b)) <= max(2, h*.01)):
        t, b = 0, h
    return [l, t, r-l, b-t] if (l, t, r, b) != (0, 0, w, h) else None


def source_label(path: Path) -> dict:
    """What says on screen where the clip is from: the short tag, or the name the project was given."""
    source = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    tag, name = str(source.get("tag") or "").strip(), str(source.get("name") or "").strip()
    if tag or not source.get("named") and name == PureWindowsPath(str(source.get("media") or "")).stem.strip():   # an unnamed project is called after its file
        name = ""
    return {"sourceTag": tag, **({"sourceName": name} if name else {})}


def picture_face(path: Path) -> list[float] | None:
    """Locate a still's main face using the existing local CPU detector, when ready."""
    from myzing.layout.detector import LayoutError, YuNetDetector, model_path, verified_model
    if not verified_model(model_path()):
        return None
    try:
        import numpy as np
        from PIL import Image, ImageOps
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((960, 960))
            faces = YuNetDetector(download=False).detect(np.asarray(img)[:, :, ::-1].copy())
        if faces:
            box = max(faces, key=lambda f: f.box.width * f.box.height).box
            return [box.x, box.y, box.width, box.height]
    except (ImportError, OSError, ValueError, LayoutError):
        pass
    return None


def detect_faces(files: list[Path]) -> list[list[list[float]]] | None:
    """Every face in each picture as [left, top, right, bottom] fractions, or None when faces cannot be looked for."""
    from myzing.layout.detector import LayoutError, YuNetDetector, model_path, verified_model
    if not files or not verified_model(model_path()):
        return None
    try:
        import cv2
        detector, out = YuNetDetector(download=False), []
        for path in files:
            img = cv2.imread(str(path))
            if img is None:
                out.append([])
                continue
            size = 960 / max(img.shape[:2])
            if size < 1:
                img = cv2.resize(img, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
            out.append([[round(v, 4) for v in (f.box.x, f.box.y, f.box.right, f.box.bottom)]
                        for f in detector.detect(img) if f.box.height >= .03])
        return out
    except (ImportError, OSError, ValueError, LayoutError):
        return None


def title_faces(d: Path, until: float, frames: int, duration: float = 0, stop=None) -> list[list[list[float]]] | None:
    """The faces in every frame the title is on screen, so the scene can keep it off all of them.

    A title that may stay for the whole clip gives its duration too. Looking goes on past `until`, up to the first frame
    where `stop(seconds, face)` says it cannot stay, so a shorter list than the clip means it leaves at `until`.
    """
    def look(first, last):
        return detect_faces([d / "frames" / f"{i:05d}.jpg" for i in range(first + 1, last + 1)])
    count, whole = (min(frames, math.ceil(max(0, s) * 30 - 1e-6)) for s in (until, duration))
    faces = look(0, count)
    while faces and stop and len(faces) < whole and not any(stop(i / 30, face) for i, seen in enumerate(faces) for face in seen):
        more = look(len(faces), min(whole, len(faces) + 150))
        if more is None:
            break
        faces += more
    return faces


def under_strip(size: list[int], shots: list[dict]):
    """Whether a face surely reaches under newsroom's wide headline strip (at least 168 of 1080 pixels high)."""
    scale = min(1920 / size[0], 1080 / size[1])
    edge = (168 - (1080 - size[1] * scale) / 2) / (size[1] * scale)

    def hit(t, face):
        shot = next((s for s in shots if s["from"] <= t < s["to"]), None)
        return bool(shot) and shot["layout"] == "solo" and face[1] < edge
    return hit


def scene_data(d: Path, shape: str, pack: str | dict, speaker_only: bool = False, parallax: bool | None = None,
               front: bool | None = None, sharpen: bool | None = None, *, color_look: str | None = None,
               color_strength: float | None = None, color_exposure: float | None = None,
               color_temperature: float | None = None, color_tint: float | None = None) -> dict:
    """Everything the scene needs. parallax: move photos through their depth (None: when the depth model is installed).
    sharpen: upscale small photos first (None: the project's upscale setting, when the upscaler is installed).

    front: stand the speaker, cut out, in front of each split shot's picture (None: the project's cutout setting, when
    the cutout model is installed). Shots stay split when the speaker can't be lifted cleanly.
    """
    cfg_file = d.parent / "factory.json"
    cfg = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else {}
    color_settings = color.normalize({**cfg, **{k: v for k, v in {
        "color_look": color_look, "color_strength": color_strength, "color_exposure": color_exposure,
        "color_temperature": color_temperature, "color_tint": color_tint,
    }.items() if v is not None}})
    theme, assets, errors = pack_data(pack)
    if errors:
        raise FactoryError(f"style pack {pack if isinstance(pack, str) else pack.get('name', 'trial')!r} failed checks\n"
                           + "\n".join(errors))
    from PIL import Image
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    if speaker_only:                                   # style checks compare captions over the speaker only
        plan = {**plan, "shots": [{"from": 0, "layout": "solo"}], "visuals": {}, "hook_until": 0}
    words = json.loads((d / "words.json").read_text(encoding="utf-8"))
    cam = json.loads((d / "cams.json").read_text(encoding="utf-8"))
    brief = campaign.read(d.parent)
    if theme.get("look"):
        check_brief(d)
    rows = scenes.inventory(d, plan.get("scenes", [])) if theme.get("scenes") and not speaker_only else []
    duration, shots, moments = clip_timeline(plan, words, {} if speaker_only else theme, rows, brief.get("max_seconds"))
    story = story_cut(theme, rows)
    if story and type(cfg.get("scene_tag", True)) is not bool:
        raise FactoryError("scene_tag must be true or false")
    assets = project_logo(d.parent, theme, assets)
    from .visuals import story_asset
    story_graphics = [s["graphic"] for s in plan["shots"] if is_story_shot(s)]
    story_ids = {g[key] for g in story_graphics for key in ("photo", "logo") if g.get(key)}
    usable = {vid for vid in story_ids if story_asset(d, vid, plan.get("visuals", {}).get(vid))}
    for s in shots:
        if is_story_shot(s):
            s["graphic"] = {k: v for k, v in s["graphic"].items() if k not in ("photo", "logo") or v in usable}
    theme = card_theme(theme, shots)
    cams = cam["cams"]
    if len(cams) > 1:
        tail = cams[-1]
        if (tail["mode"] == "wide" and tail.get("faces", 0) > 1 and cams[-2]["mode"] == "face"
                and not tail.get("text") and not tail.get("text_box")
                and 0 < tail["to"] - tail["from"] < .5 and 0 < duration - tail["from"] < 1):
            cam["frames"] = min(cam["frames"], max(1, round(tail["from"] * 30)))   # hold before a brief untracked closing cut
            cam["cams"] = [*cams[:-2], {**cams[-2], "to": max(duration, cams[-2]["to"])}]
    overlay = campaign.disclosure(brief)
    check_brief(d, {"duration": duration, "disclosure": overlay})
    footage = color.prepare(d, color_settings)
    uhd = scale(cfg) == 2
    if parallax is None:                       # the project's setting, then whether the weights are installed
        parallax = cfg.get("parallax", True) and depth.ready()
    if front is None:
        front = cfg.get("cutout", False) and cutout.ready()
    if sharpen is None:
        sharpen = cfg.get("upscale", True) and upscale.ready()
    if theme.get("motion") == "still":
        parallax, front = False, False
    splits = [s for s in shots if s.get("layout") == "split"]
    lifted = cutout.mattes(d, [(s["from"], min(s["to"], duration)) for s in splits],
                            **({"width": None} if uhd else {})) if front and splits else None
    for s in splits if lifted else ():
        s["layout"] = "front"
    try:
        requests = json.loads((d / "visuals" / "requests.json").read_text(encoding="utf-8"))
        pages = {r.get("id") for r in requests if isinstance(r, dict) and r.get("kind") == "screenshot"}
    except (OSError, ValueError, TypeError):
        pages = set()
    visuals = {}
    for vid, v in ({} if story else plan.get("visuals", {})).items():
        if vid in story_ids and vid not in usable:
            continue
        p, moved, credit = Path(v["path"]), None, v.get("credit", "")
        card = False
        if theme.get("look"):
            if p.suffix.lower() not in VIDEO:
                with Image.open(p) as img:
                    card = max(SHAPES[shape][0] / img.width, SHAPES[shape][1] / img.height) > 1.6
            card = card or v.get("fit") == "contain" or v.get("page") or vid in pages
        if sharpen and vid not in story_ids and p.suffix.lower() not in VIDEO and v.get("fit") != "contain":   # photos only: never a logo or page
            sharp = upscale.upscale(p, d / "vis" / f"{vid}-upscaled.jpg")
            if sharp:
                p, credit = sharp, f"{credit} · upscaled" if credit else "upscaled"
        if parallax and vid not in story_ids and p.suffix.lower() not in VIDEO and v.get("fit") != "contain":
            longest = max((min(s["to"], duration) - s["from"] for s in shots if s.get("visual") == vid), default=0)
            if longest > 0:                    # the move plays across each shot, so the longest one sets its length
                moved = depth.parallax(p, d / "vis" / f"{vid}-parallax.mp4", min(max(longest, 2), 20), key=vid,
                                       **({"width": None} if uhd else {}))
        if moved or p.suffix.lower() in VIDEO:
            fd = d / "vis" / vid
            fd.mkdir(parents=True, exist_ok=True)
            for f in fd.glob("*.jpg"):
                f.unlink()
            run(ffmpeg(), "-v", "error", "-y", "-format_whitelist", MEDIA_DEMUXERS, "-i", moved or p, "-t", "20", "-vf", "fps=30" if moved or uhd else "fps=30,scale=1280:-2",
                "-q:v", "3", numbered(fd, "%05d.jpg"))
            w, h = Image.open(fd / "00001.jpg").size
            visuals[vid] = {"dir": fd.resolve().as_uri(), "frames": len(list(fd.glob("*.jpg"))), "w": w, "h": h,
                            "credit": credit, "fit": v.get("fit"), **({"move": True} if moved else {})}
            box = picture_crop(sorted(fd.glob("*.jpg")))
        else:
            with Image.open(p) as img:
                w, h = img.size
                if vid in story_ids and img.getexif().get(274) in (5, 6, 7, 8):
                    w, h = h, w
            visuals[vid] = {"src": p.resolve().as_uri(), "w": w, "h": h, "credit": credit, "fit": v.get("fit")}
            box = None if vid in story_ids else picture_crop([p])
            if vid in story_ids and any(is_story_shot(s) and s["graphic"].get("photo") == vid for s in shots):
                face = picture_face(p)
                if face:
                    visuals[vid]["face"] = face
        if box:
            visuals[vid]["crop"] = box
        if v.get("page", vid in pages and v.get("fit") == "contain"):
            visuals[vid]["page"] = True
        if theme.get("look"):
            url = v.get("source_url") or v.get("url") or credit
            match = re.search(r"(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)", url, re.I)
            visuals[vid].update(card=bool(card), domain=match[1] if match else "")
    hook = plan["hook"].replace("&", "&amp;").replace("<", "&lt;")
    title_until = headline_until(plan, words["words"], theme.get("look")) if hook and not theme.get("panel") and not story else 0
    stays = title_until > 0 and theme.get("look") == "newsroom"
    if stays and shape != "16x9":
        title_until, stays = 0, False                  # its headline has a strip of its own, away from the picture
    faces = title_faces(d, min(title_until, duration), cam["frames"], *((duration, under_strip(cam["size"], shots)) if stays else ())
                        ) if title_until > 0 else None
    if stays:
        title_until = duration                         # over the picture, that strip can stay for the whole clip
    for vid in {s.get("visual") for s in shots if s["from"] < title_until} & set(visuals):
        v = visuals[vid]                               # the title stays off faces in the pictures shown with it too
        if "dir" in v:                                 # a clip: one list per frame it can show by then
            pictures = [d / "vis" / vid / f"{i:05d}.jpg" for i in range(1, v["frames"] + 1)]
            if not v.get("move"):
                pictures = pictures[:math.ceil(title_until * 30)]
        else:
            pictures = [Path(url2pathname(urlsplit(v["src"]).path))]
        seen = detect_faces(pictures)
        if seen and any(seen):
            v["faces"] = seen
    source = d.parent / "source.json"
    W, H = SHAPES[shape]
    return {"fps": 30, **({"scale": 2} if uhd else {}),
            "words": words["words"], "frames": cam["frames"], "framesDir": Path(footage["frames_dir"]).as_uri(),
            "color": footage["color"],
            **({"titleFaces": faces} if faces else {}),
            "srcSize": cam["size"], "cams": cam["cams"], "burnTop": cam.get("burn_top"), "shots": shots, "quotes": moments,
            **({"overlays": cam["overlays"]} if cam.get("overlays") else {}),
            **({"mattesDir": lifted["dir"].resolve().as_uri()} if lifted else {}),
            "visuals": visuals, "hookHtml": re.sub(r"\*([^*]+)\*", r"<b>\1</b>", hook),
            "hookUntil": headline_until(plan, words["words"], None),
            "headlineUntil": headline_until(plan, words["words"], theme.get("look")), "duration": duration,
            **({"audioUntil": shots[-1]["from"]} if theme.get("look") and not speaker_only and not story else {}),
            **({"scenes": rows, "scenesDir": (d / "scenes").resolve().as_uri(), "sceneTag": cfg.get("scene_tag", True)}
               if story and not speaker_only else {}),
            **({"disclosure": overlay} if overlay else {}),
            **source_label(source),
            "W": W, "H": H, "aspect": shape, "theme": theme, **assets}


def check_brief(d: Path, data: dict | None = None, *, stop: bool = True) -> dict | None:
    if not (d.parent / "brief.json").is_file():
        (d / "brief_check.json").unlink(missing_ok=True)
        return None
    brief = campaign.read(d.parent)
    plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
    words = json.loads((d / "words.json").read_text(encoding="utf-8"))
    duration = data["duration"] if data is not None else timeline(plan, words)[0]
    overlay = data.get("disclosure") if data is not None else campaign.disclosure(brief)
    result = campaign.check(d, brief, duration, plan["hook"], words["words"], overlay)
    if stop and result["errors"]:
        raise FactoryError(f"{d.name} cannot render. " + "; ".join(result["errors"]))
    return result


def capture(data: dict, data_file: Path, frames: Path, *, layer: str | None = None,
            samples: list[int] | None = None):
    node, sidecar = node_sidecar()
    data = {k: v for k, v in data.items() if k not in {"overlay", "speakerLayer", "captureFrames"}}
    if layer:
        data["overlay" if layer == "overlay" else "speakerLayer"] = True
    if samples is not None:
        data["captureFrames"] = samples
    data_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    frames.mkdir(exist_ok=True)
    tmp = frames.parent / "_tmp"
    count = len(samples) if samples is not None else round(data["duration"] * data.get("fps", 30))
    try:
        run(node, data_path("render.cjs"), data_path("scene.html"), data_file, frames,
            env=sidecar_env(tmp), cwd=sidecar, capture_output=True, timeout=300 + 3 * count)
        if layer == "overlay":
            flatten_backdrop(frames)
    except subprocess.TimeoutExpired as exc:
        raise FactoryError("scene render timed out") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else exc.stderr
        raise FactoryError(message or "scene capture failed") from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def flatten_backdrop(frames: Path):
    """Keep cutout edges and backdrop-dependent grain when the overlay sits above an opaque speaker track."""
    import numpy as np
    from PIL import Image
    for path in (frames / "normal").glob("*.png"):
        def pixels(file, mode):
            with Image.open(file) as img:
                return np.asarray(img.convert(mode), dtype=np.float32) / 255
        normal = pixels(path, "RGB")
        speaker = pixels(frames / "speaker" / path.name, "RGB")
        alpha = pixels(frames / path.name, "RGBA")[:, :, 3:]
        matte = frames / "matte" / path.name
        if matte.is_file():
            alpha *= 1 - pixels(matte, "RGBA")[:, :, 3:]
        need = np.maximum((normal - speaker) / np.maximum(1 - speaker, 1 / 255),
                          (speaker - normal) / np.maximum(speaker, 1 / 255)).max(axis=2, keepdims=True)
        alpha = np.ceil(np.clip(np.maximum(alpha, need), 0, 1) * 255) / 255   # round up so the recovered color stays in gamut
        rgb = (normal - speaker * (1 - alpha)) / np.maximum(alpha, 1 / 255)
        rgba = np.concatenate([np.clip(rgb, 0, 1), alpha], axis=2)
        Image.fromarray(np.rint(rgba * 255).astype(np.uint8)).save(frames / path.name)


def audio_filter(data: dict) -> str:
    if "audioUntil" in data:
        end = data["audioUntil"]
        return f"atrim=end={end:.3f},afade=t=out:st={max(0, end - .15):.3f}:d=0.15,apad"
    return f"apad,afade=t=out:st={max(0, data['duration'] - .3):.2f}:d=0.3"


def render(clipdir: Path, shape: str = "9x16", pack: str | dict = "desk", *, out: Path | None = None,
           speaker_only: bool = False, parallax: bool | None = None, front: bool | None = None,
           sharpen: bool | None = None, color_look: str | None = None, color_strength: float | None = None,
           color_exposure: float | None = None, color_temperature: float | None = None,
           color_tint: float | None = None) -> Path:
    """Render a clip in a shape and pack (a name, or a pack dict being tried out) to clip[-shape][-pack].mp4."""
    if shape not in SHAPES:
        raise FactoryError(f"unknown shape {shape!r}; choose from {', '.join(SHAPES)}")
    d = Path(clipdir).resolve()
    tag = suffix(shape, pack if isinstance(pack, str) else "trial")
    color_overrides = {k: v for k, v in {
        "color_look": color_look, "color_strength": color_strength, "color_exposure": color_exposure,
        "color_temperature": color_temperature, "color_tint": color_tint,
    }.items() if v is not None}
    data = scene_data(d, shape, pack, speaker_only, parallax, front, sharpen, **color_overrides)
    check_brief(d, data)
    out = Path(out).resolve() if out else d / f"clip{tag}.mp4"
    # a trial render (out given) keeps its scratch files beside the trial, not in the clip folder
    scratch = (out.with_suffix(".data.json"), out.with_suffix(".frames"), out.with_suffix(".sheet.jpg")) \
        if out.parent != d else (d / f"data{tag}.json", d / f"out{tag}", d / f"sheet{tag}.jpg")
    data_file, frames, sheet = scratch
    frames.mkdir(exist_ok=True)
    for f in frames.glob("*.jpg"):
        f.unlink()
    duration = data["duration"]
    sound = volume.level(d / "cut.mp4", audio_filter(data), duration)      # first: it is quick, and drawing is not
    capture(data, data_file, frames)
    uhd = data.get("scale", 1) == 2
    part = out.with_name(f"_{out.stem}.part{out.suffix}")
    try:
        run(ffmpeg(), "-v", "error", "-y", "-framerate", 30, "-i", numbered(frames, "%05d.jpg"), "-i", d / "cut.mp4",
            "-map", "0:v", "-map", "1:a", "-af", sound, "-t", duration,
            "-c:v", "libx264", "-crf", 20, "-preset", "medium" if uhd else "slow",
            *(["-profile:v", "high", "-level:v", "5.1", "-maxrate", "40M", "-bufsize", "80M",
               "-vf", "scale=in_range=pc:out_range=tv", "-color_range", "tv"] if uhd else ["-maxrate", "12M", "-bufsize", "24M"]),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", 48000,
            "-movflags", "+faststart", part)
        part.replace(out)
    finally:
        part.unlink(missing_ok=True)
    tall = shape == "9x16"
    tools.run(ffmpeg(), "-v", "error", "-y", "-i", str(out), "-vf",
        f"fps=1/2.5,scale={180 if tall else 240}:-1,tile={10 if tall else 6}x{2 if tall else 4}",
        "-frames:v", "1", "-update", "1", str(sheet), check=False)
    for f in frames.glob("*.jpg"):                     # the mp4 is the product; 2k JPEGs per clip are not
        f.unlink()
    frames.rmdir()
    shutil.rmtree(d / "_tmp", ignore_errors=True)      # the browser's throwaway profile
    for fd in (d / "vis").glob("*"):                   # visual frames are extracted again on every render
        if fd.is_dir():
            shutil.rmtree(fd, ignore_errors=True)
    has_cards = any(is_story_shot(s) for s in data.get("shots", []))
    if not speaker_only and (has_cards or "scenes" in data or (d / "scenes/requests.json").is_file()):
        from .receipt import record_render
        record_render(d, out, pack, data)
    return out
