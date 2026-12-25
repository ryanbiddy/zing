"""Word-timed stills supplied locally for an interview reenactment."""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from myzing.match.process import run_lock
from myzing.rights import restricted, settle

STYLE = "cinematic still, shallow depth of field, moody, 9:16, the subject fills the frame from top to bottom"
FORMATS = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}


def valid_id(value) -> bool:
    return (isinstance(value, str) and bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,59}", value))
            and not re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9]", value))


def scene_folder(d: Path) -> Path:
    folder = d / "scenes"
    if folder.resolve() != d.resolve() / "scenes":
        raise ValueError("the scenes folder must be inside the clip")
    return folder


def requests(plan: dict, words: list[dict], theme: dict) -> list[dict]:
    rows = plan.get("scenes", [])
    if not isinstance(rows, list):
        raise ValueError("scenes must be a list")
    if not rows:
        return []
    if theme.get("scenes") is not True:
        raise ValueError("this pack does not allow scenes")
    cast = plan.get("characters", {})
    if not isinstance(cast, dict) or not all(isinstance(v, str) and v.strip() for v in cast.values()):
        raise ValueError("characters must map roles to descriptions")
    used, result = set(), []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each scene needs an id, word span and prompt")
        rid = row.get("id")
        if not valid_id(rid) or rid in used:
            raise ValueError("scene ids must be unique, safe lowercase filenames")
        used.add(rid)
        prompt = row.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"{rid}: empty scene prompt")
        roles = row.get("characters", [])
        if not isinstance(roles, list) or any(not isinstance(k, str) or k not in cast or cast[k] not in prompt for k in roles):
            raise ValueError(f"{rid}: repeat each character description verbatim in the prompt")
        first, last = row.get("first_word"), row.get("last_word")
        if type(first) is not int or type(last) is not int or not 0 <= first <= last < len(words):
            raise ValueError(f"{rid}: invalid inclusive scene word span")
        start, end = words[first]["os"], words[last]["oe"]
        hold = round(end - start, 6)
        if not math.isfinite(start) or start < 2.5 or not 2 <= hold <= 5:
            raise ValueError(f"{rid}: scenes start at or after 2.5 seconds and last 2 to 5 seconds")
        result.append({"id": rid, "first_word": first, "last_word": last, "from": start, "to": end,
                       "prompt": prompt.strip(), "style": theme.get("scene_style", STYLE), "width": 1080, "height": 1920})
    result.sort(key=lambda r: r["from"])
    for left, right in zip(result, result[1:]):
        if left["to"] > right["from"] or left["last_word"] >= right["first_word"]:
            raise ValueError("scene spans overlap")
        if right["from"] - left["to"] < 1.5:
            gap = words[left["last_word"]:right["first_word"]]
            if any(re.search(r"""[.!?]['"”’)]*$""", w["w"]) for w in gap):
                raise ValueError("leave 1.5 seconds of speaker between separate sentences")
    if sum(r["to"] - r["from"] for r in result) > words[-1]["oe"] / 2 + 1e-6:
        raise ValueError("scenes exceed half the clip")
    return result


def _read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _signature(request):
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()


def inventory(d: Path, planned: list[dict]) -> list[dict]:
    """Only a verified attachment to this exact request can appear in a render."""
    folder = scene_folder(d)
    manifest = _read(folder / "manifest.json", {})
    rows = []
    for req in planned:
        rid = req["id"]
        entry = manifest.get(rid, {})
        status = "missing"
        if entry:
            status = "changed"
            name = entry.get("file", "")
            if (entry.get("request_sha256") == _signature(req)
                    and name in [rid + ext for ext in FORMATS.values()]):
                path = folder / name
                if path.is_file() and path.resolve().parent == folder.resolve():
                    with path.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() == entry.get("sha256"):
                            status = "attached"
                            entry = {**entry, "rights": _entry_rights(entry)}
                            if entry["rights"] == "refused":
                                status = "NC or ND license without recorded permission"
                else:
                    status = "missing"
        rows.append({**req, "status": status, **({"attachment": entry} if status == "attached" else {})})
    return rows


def planned(d: Path) -> list[dict]:
    return _read(d / "plan.json", {}).get("scenes", [])


def _rights(kind: str, license="", rights=None, permission="") -> str:
    """Your own image is yours to edit, and a generated one has no holder to name. A photo needs a license or a claim."""
    from .visuals import rights_for
    if kind == "own":
        rights = rights or "own"
    elif kind == "generated" and rights is None and not permission.strip() and not restricted(license):
        return "generated"
    named = rights_for({"source": "scene", "title": "", "license": license})[0]
    return settle(license, named=named, rights=rights, permission=permission, say="--rights", record="--permission")


def _entry_rights(entry: dict) -> str:
    """Label a still attached before Zing recorded rights. The rule can refuse it, so it stops rendering."""
    if entry.get("rights"):
        return entry["rights"]
    try:
        return _rights(entry.get("kind"), entry.get("license", ""))
    except ValueError:
        return "refused" if restricted(entry.get("license")) else "unknown"


def attach(d: Path, rid: str, file: Path, *, kind: str, made_with: str, source="", license="",
           rights=None, permission="") -> dict:
    from PIL import Image
    from .pipeline import _write
    req = next((r for r in planned(d) if r["id"] == rid), None)
    if not valid_id(rid) or req is None:
        raise ValueError(f"unknown scene id {rid!r}")
    if kind not in ("generated", "photo", "own") or not made_with.strip():
        raise ValueError("a scene needs a kind and a nonempty --made-with credit")
    if kind == "photo" and (urlsplit(source).scheme not in ("http", "https")
                            or not urlsplit(source).hostname or not license.strip()):
        raise ValueError("a photo needs --source URL and --license TEXT")
    label = _rights(kind, license, rights, permission)
    data = file.read_bytes()
    try:
        with Image.open(io.BytesIO(data)) as img:
            ext = FORMATS.get(img.format)
            if not ext or getattr(img, "is_animated", False) or min(img.size) < 720:
                raise ValueError("use a still PNG, JPEG or WebP at least 720 px on the short side")
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            width, height = img.size
            if img.getexif().get(274) in (5, 6, 7, 8):
                width, height = height, width
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid scene image") from exc
    folder = scene_folder(d)
    folder.mkdir(exist_ok=True)
    name = rid + ext
    entry = {"file": name, "kind": kind, "made_with": made_with.strip(), "source": source.strip(),
             "license": license.strip(), "rights": label,
             **({"permission": permission.strip()} if permission.strip() else {}), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
             "width": width, "height": height, "request_sha256": _signature(req)}
    with run_lock(folder, folder=".scene-job",
                  busy_message="Another image is being attached to this clip. Try again in a moment."):
        manifest = _read(folder / "manifest.json", {})
        tmp = NamedTemporaryFile(dir=folder, delete=False)
        try:
            with tmp:
                tmp.write(data)
            Path(tmp.name).replace(folder / name)
            _write(folder / "manifest.json", {**manifest, rid: entry})
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return entry


def shots(rows: list[dict], duration: float) -> list[dict]:
    result, cursor = [], 0.
    for r in rows:
        if r["status"] != "attached":
            continue
        if cursor < r["from"]:
            result.append({"layout": "solo", "from": cursor, "to": r["from"]})
        result.append({"layout": "scene", "scene": r["id"], "from": r["from"], "to": r["to"]})
        cursor = r["to"]
    if cursor < duration:
        result.append({"layout": "solo", "from": cursor, "to": duration})
    return [{**s, "idx": i} for i, s in enumerate(result)]
