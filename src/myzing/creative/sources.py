"""Intake of a user's explicit reference, never a crawl of their library."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from myzing import storage, uoink_bridge
from myzing.project.references import _verified, item_ref
from myzing.urls import is_http_url

from . import catalog
from .evidence import number, read


@dataclass
class Source:
    video: str | None
    title: str
    ref: str = ""
    url: str = ""
    author: str = ""
    cues: list[dict] = field(default_factory=list)
    stills: list[tuple[float, Path]] = field(default_factory=list)
    duration: float = 0
    digest: str = ""
    notes: list[str] = field(default_factory=list)
    credit: dict = field(default_factory=dict)
    automatic: bool = False


def link(value) -> str:
    if not is_http_url(value) or uoink_bridge.redact(value) != value:
        return ""
    parts = urlsplit(value)
    # Discard temporary stream keys, tracking arguments and fragments.
    query = ""
    if parts.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        query = next((p for p in parts.query.split("&") if re.fullmatch(r"v=[A-Za-z0-9_-]{11}", p)), "")
    return parts._replace(query=query, fragment="").geturl()


def post_id(value):
    """Recognize only single-post links. Profile names and CDN URLs are not IDs."""
    parts = urlsplit(link(value))
    host = (parts.hostname or "").removeprefix("www.")
    path = parts.path.rstrip("/")
    if host in {"youtube.com", "m.youtube.com"}:
        if path == "/watch" and parts.query.startswith("v="):
            return "youtube", parts.query[2:]
        match = re.fullmatch(r"/(?:shorts|embed)/([A-Za-z0-9_-]{11})", path)
        if match:
            return "youtube", match[1]
    if host == "youtu.be" and re.fullmatch(r"/[A-Za-z0-9_-]{11}", path):
        return "youtube", path[1:]
    if host == "instagram.com":
        match = re.fullmatch(r"/(?:reel|p|tv)/([A-Za-z0-9_-]{5,20})", path)
        if match:
            return "instagram", match[1]
    if host == "tiktok.com":
        match = re.fullmatch(r"/@[\w.]{1,32}/video/([0-9]{10,24})", path)
        if match:
            return "tiktok", match[1]
    if host in {"x.com", "twitter.com"}:
        match = re.fullmatch(r"/(?:[A-Za-z0-9_]+|i/web)/status/([0-9]{1,24})", path)
        if match:
            return "x", match[1]
    return None


def _time(s):
    if isinstance(s, str) and re.fullmatch(r"\d{1,2}:[0-5]\d:[0-5]\d(?:\.\d+)?", s):
        h, m, sec = s.split(":")
        return 3600 * int(h) + 60 * int(m) + float(sec)
    return number(s, "Screenshot time")


def _child(root: Path, relative: str) -> Path:
    child = root / relative
    if child.resolve().parent != root.resolve() or child.is_symlink():
        raise ValueError("A saved item must use files inside its own folder.")
    return child


def _retained(root: Path, value) -> Path:
    """Uoink explicitly identifies retained video in the sidecar's media_file."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Uoink media_file needs a relative video filename.")
    value = value.strip()
    parts = value.replace("\\", "/").split("/")
    if (PureWindowsPath(value).drive or ":" in value or any(
            part in ("", ".", "..") or part.endswith((".", " ")) for part in parts)):
        raise ValueError("Uoink media_file must stay inside the saved item.")
    path = root
    for part in parts:
        path = _child(path, part)
    if (path.suffix.lower() not in {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".mpg", ".mpeg"}
            or path.exists() and not path.is_file()):
        raise ValueError("Uoink media_file must identify a supported video.")
    return path


def saved_folder(directory: Path) -> Source:
    """Read Uoink's named sidecar and its local screenshots, without a token."""
    directory = directory.expanduser().resolve()
    sidecar = _child(directory, directory.name + ".json")
    if not sidecar.is_file():
        raise ValueError("Choose a saved Uoink item's own folder, including its matching JSON file.")
    obj = read(sidecar)
    if not isinstance(obj, dict) or not isinstance(obj.get("video_id"), str) or not obj["video_id"].strip():
        raise ValueError("A Uoink save needs a stable video_id.")
    ref = item_ref("uoink:" + obj["video_id"])
    duration = number(obj.get("duration_seconds"), "Saved duration", minimum=.001)
    from .sound import credit
    result = Source(None, str(obj.get("title") or directory.name), ref=ref, url=link(obj.get("url")),
                    author=str(obj.get("channel") or ""), duration=duration, credit=credit(obj))
    cues, stills = obj.get("transcript") or [], obj.get("screenshots") or []
    if not isinstance(cues, list) or not isinstance(stills, list):
        raise ValueError("Expected lists of timed Uoink cues and screenshots.")
    for cue in cues:
        if not isinstance(cue, dict) or not isinstance(cue.get("text"), str):
            raise ValueError("A transcript cue needs text, start and end.")
        start = number(cue.get("start"), "Cue start", maximum=duration)
        end = number(cue.get("end"), "Cue end", maximum=duration + 1)
        text = " ".join(cue["text"].split())
        if not text:
            continue
        if start >= min(end, duration):
            raise ValueError("Uoink cue ends before it starts or lies outside the film.")
        result.cues.append(dict(start=start, end=min(end, duration), text=text))
    result.cues.sort(key=lambda c: c["start"])
    folder = _child(directory, "screenshots")
    if folder.resolve().parent != directory:
        raise ValueError("Screenshot folder is outside this save.")
    for item in stills:
        if not isinstance(item, dict):
            raise ValueError("Invalid screenshot entry in the Uoink save.")
        name = item.get("filename")
        if not isinstance(name, str) or not re.fullmatch(r"[\w .-]+\.(?:jpe?g|png|webp)", name, re.I):
            raise ValueError("Use local screenshot filenames from a Uoink save.")
        file = _child(folder, name)
        time = _time(item.get("timestamp"))
        if not file.is_file() or time >= duration:
            result.notes.append("A saved screenshot is missing or beyond the film.")
            continue
        result.stills.append((time, file))
    result.stills.sort(key=lambda v: v[0])
    if obj.get("media_file") is not None:
        file = _retained(directory, obj["media_file"])
        if file.is_file():
            result.video = str(file)
            result.digest, _ = _verified(file)
            return result
        result.notes.append("The retained video named by Uoink is missing.")
    if not result.cues and not result.stills:
        raise ValueError("This save has no kept video, timed transcript or screenshots. Supply a local video.")
    return without_movie(result)


def without_movie(result: Source) -> Source:
    """Give a peer read and the identical saved folder the same identity."""
    digest = hashlib.sha256(json.dumps([result.ref, result.duration, result.cues], ensure_ascii=False).encode())
    for t, file in result.stills:
        digest.update(f"{t} {_verified(file)[0]}".encode())
    result.digest = digest.hexdigest()
    result.notes.append("No kept movie. These saved samples cannot establish cuts, camera motion or audio.")
    return result


def resolve(value: str) -> Source:
    if value.startswith("lowkey:"):
        row = catalog.resolve(value)
        return Source(row["video"], row["title"], value, row["url"], row["company"])
    if value.startswith("uoink:"):
        ref = item_ref(value)
        result = uoink_bridge.resolve_kept_media(ref)
        if not result["ok"]:
            raise ValueError(result["error"] + " Or use the local Uoink save folder.")
        data = result["data"]
        if data["state"] != "available":
            raise ValueError("Uoink has no kept video. Use its save folder to study the transcript and stills.")
        media = data["media"]
        if uoink_bridge.redact(media["path"]) != media["path"]:
            raise ValueError("Uoink returned an unsafe media path. Check the local helper.")
        path = Path(media["path"])
        digest, _ = _verified(path, media["sha256"], media["byte_length"])
        meta = uoink_bridge.item_metadata(ref)
        return Source(str(path), meta.get("title") or path.stem, ref, link(data.get("source_url")),
                      meta.get("author") or "", digest=digest)
    if is_http_url(value):
        if urlsplit(value).hostname in {"lowkey.so", "www.lowkey.so"}:
            raise ValueError("That is a gallery. Run 'zing creative catalog' and choose a lowkey:company/film.")
        return Source(value, "", url=link(value))
    path = Path(value).expanduser().resolve()
    if path.is_dir():
        return saved_folder(path)
    if not path.is_file():
        raise ValueError("Supply a readable video, a Uoink save folder, an item reference or a public video URL.")
    digest, _ = _verified(path)
    return Source(str(path), path.stem, digest=digest)


def cached(slug: str):
    """Only original media within the requested study can become a local film."""
    b = storage.load_breakdown(slug)
    base = storage.breakdown_dir(slug)
    media = storage.find_media(slug)
    if (media is None or media.is_symlink() or b.meta.media_path != media.name
            or media.resolve().parent != base.resolve()):
        raise ValueError("The cached breakdown needs its own original media file.")
    side = base / "creative-screen.json"
    screen = []
    digest, _ = _verified(media)
    if side.is_file():
        record = read(side)
        if not isinstance(record, dict) or record.get("sha256") != digest:
            raise ValueError("Cached screen observations no longer match the video. Study the file again.")
        screen = record.get("screen")
        if not isinstance(screen, list):
            raise ValueError("Cached screen observations need a list of samples.")
        for row in screen:
            if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                raise ValueError("Invalid cached screen observation.")
            start = number(row.get("start"), "Screen start", maximum=b.meta.duration)
            if start >= number(row.get("end"), "Screen end", maximum=b.meta.duration):
                raise ValueError("Cached screen observations need positive time ranges.")
    source = Source(str(media), b.meta.title or slug, url=link(b.meta.source_url),
                    author=b.meta.author, digest=digest)
    if not screen:
        source.notes.append("No raw screen observations. Use 'zing creative rescan' to read the saved video.")
    return source, b, media, screen
