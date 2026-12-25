"""Keep platform credits, local sound guesses and checked cues separate."""

from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from myzing.study import proc

from . import evidence

# The pinned YAMNet export uses AudioSet class order and a 16 kHz waveform.
# Keep a short list of useful production cues. No speaker or identity claims.
MODEL_SHA = "d3835ffbbd4a1bb3e777f0ca217b5007907f5171dd5d17c4236b95b2af8f908e"
GROUPS = {
    "Music": (132,), "Guitar": (135, 136, 137, 138, 139), "Piano": (148, 149),
    "Drum roll": (162,), "Chime": (200, 201, 477), "Record scratch": (210,),
    "Laughter": (13, 15, 16, 17), "Gasp": (39,), "Footsteps": (48,),
    "Finger snap": (57,), "Applause": (58, 62), "Cheering": (61,), "Shout": (6,),
    "Horn": (302, 312), "Doorbell": (349, 350), "Knock": (353,), "Keyboard": (380,),
    "Phone ring": (384, 385), "Siren": (390,), "Whistle": (396,), "Camera": (410, 411),
    "Whoosh": (453,), "Impact": (460, 463), "Beep": (475,), "Click": (485,), "Boing": (492,),
}


def _clean(value):
    if not isinstance(value, str) or "://" in value:
        return ""
    return " ".join(value.split())[:160]


def sound_link(value):
    from .sources import link
    url = link(value)
    if not url:
        return ""
    p = urlsplit(url)
    if p.scheme != "https" or p.netloc != p.hostname:
        return ""
    if (p.hostname in ("www.instagram.com", "instagram.com")
            and re.fullmatch(r"/reels/audio/[0-9]+/?", p.path)):
        return url
    if (p.hostname in ("www.tiktok.com", "tiktok.com")
            and re.fullmatch(r"/music/[^/]{0,250}-[0-9]+/?", p.path)):
        return url
    return ""


def credit(info):
    """Whitelist fields, never copy a downloader manifest or media URL."""
    if not isinstance(info, dict):
        return {}
    title = _clean(info.get("track") or info.get("music_title"))
    artist = _clean(info.get("artist") or info.get("music_author"))
    url = sound_link(info.get("sound_url") or info.get("music_url"))
    platform = str(info.get("extractor_key") or info.get("platform") or "").lower()
    ident = str(info.get("music_id") or info.get("audio_id") or "")
    if not url and re.fullmatch(r"[0-9]{5,24}", ident):
        if platform == "tiktok":
            url = "https://www.tiktok.com/music/-" + ident
        if platform == "instagram":
            url = "https://www.instagram.com/reels/audio/" + ident + "/"
    if not (title or url):
        return {}
    when = str(info.get("upload_date") or "").replace("-", "")
    try:
        day = datetime.strptime(when, "%Y%m%d").date().isoformat() if len(when) == 8 else ""
    except ValueError:
        day = ""
    return dict(title=title, artist=artist, url=url, published=day, source="metadata")


def recent(films, today=None):
    """Count distinct creators using the *same audio ID*, never a title match."""
    today = today or datetime.now(timezone.utc).date()
    ids, counts = {}, {}
    for f in films:
        c = f.get("credit", {})
        url = sound_link(c.get("url"))
        if not url or not f["author"]:
            continue
        try:
            ago = (today - date.fromisoformat(c.get("published", ""))).days
        except (ValueError, TypeError):
            continue
        if 0 <= ago < 14:
            key = (urlsplit(url).hostname.removeprefix("www."), re.search(r"(\d+)/?$", url)[1])
            ids[f["id"]] = key
            counts.setdefault(key, (set(), set()))[int(ago >= 7)].add(f["author"].casefold().lstrip("@"))
    return {fid: {"week": len(counts[key][0]), "previous": len(counts[key][1]), "as_of": today.isoformat()}
            for fid, key in ids.items()}


def _events(scores, duration):
    # Adjacent positive windows describe one sound, not repeated effects.
    spans = []
    for label, classes in GROUPS.items():
        threshold = .65 if label == "Music" else .25
        last = None
        for i, row in enumerate(scores):
            score = max(float(row[j]) for j in classes)
            start = round(i * .48, 3)
            if score < threshold or start >= duration:
                continue
            if last is None or start > last["end"] + .001:
                last = {"label": label, "start": start, "score": 0}
                spans.append(last)
            last["end"] = min(duration, round(start + .96, 3))
            if score > last["score"]:
                last.update(score=round(score, 3), at=min(round(start + .48, 3), (start + last["end"]) / 2))
    # Limit a long video without letting music fragments crowd out rarer cues.
    spans.sort(key=lambda x: (x["label"] == "Music", -x["score"]))
    return sorted(spans[:120], key=lambda x: x["start"])


def detect(movie, duration, model):
    import numpy as np
    import onnxruntime as ort

    from myzing.project.probe import MEDIA_DEMUXERS

    model = Path(model)
    if (not model.is_file() or model.stat().st_size != 16093355
            or hashlib.sha256(model.read_bytes()).hexdigest() != MODEL_SHA):
        raise ValueError("Choose the verified YAMNet waveform model listed in docs/CREATIVE.md.")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    detector = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    with tempfile.TemporaryDirectory(prefix=".listen-", dir=movie.parent) as tmp:
        raw = Path(tmp) / "mono.f32"
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
               "-format_whitelist", MEDIA_DEMUXERS, "-enable_drefs", "0", "-use_absolute_path", "0", "-i", str(movie),
               "-t", str(duration), "-map", "0:a:0", "-vn", "-ar", "16000", "-ac", "1", "-f", "f32le", str(raw)]
        if proc.run(cmd, timeout=300).returncode or not raw.stat().st_size:
            raise ValueError("Could not read the saved audio track.")
        # 48-second blocks, with the second half of the boundary window shared.
        block, hop = 100 * 7680, 7680
        rows = []
        with raw.open("rb") as f:
            for offset in range(0, raw.stat().st_size // 4, block):
                f.seek(offset * 4)
                samples = np.frombuffer(f.read((block + hop + 240) * 4), dtype="<f4")
                if len(samples) < 15600:
                    samples = np.pad(samples, (0, 15600 - len(samples)))
                scores = detector.run(["output_0"], {"waveform": samples})[0]
                rows.extend(scores[:100])
        return _events(rows, duration)


def scan(film_id, model=None, *, title=None, artist=None, url=None):
    from . import library
    film = library.load(film_id)
    folder = library.film_dir(film_id)
    result = dict(sha256=film["sha256"], credit=film.get("credit", {}), cues=film.get("cues", []))
    if any(x is not None for x in (title, artist, url)):
        if not _clean(title) or (url and not sound_link(url)):
            raise ValueError("Give the sound title and, optionally, a TikTok music or Instagram audio link.")
        old = result["credit"] if _clean(title).casefold() == str(result["credit"].get("title", "")).casefold() else {}
        # Leaving a field out keeps what is known about the same sound. A new title starts over.
        result["credit"] = dict(title=_clean(title), artist=old.get("artist", "") if artist is None else _clean(artist),
                                url=old.get("url", "") if url is None else sound_link(url),
                                published=result["credit"].get("published", ""), source="checked")
    else:
        if not film.get("has_audio"):
            raise ValueError("This save has no playable audio. Keep the movie to check for sound effects.")
        model = model or os.getenv("ZING_CREATIVE_YAMNET")
        if not model:
            raise ValueError("Set ZING_CREATIVE_YAMNET to a local model or give --model.")
        result["cues"] = detect(folder / "media.mp4", film["duration"], model)
    with library.lock():
        current = library.load(film_id)
        if current["sha256"] != film["sha256"]:
            raise ValueError("The source changed. Check the current film.")
        changed = "credit" if title is not None else "cues"
        other = "cues" if changed == "credit" else "credit"
        result[other] = current.get(other, result[other])
        evidence.save(folder / "sound.json", result)
    return result
