"""New public films from a creator or collection selected in the local player.

No scheduler, platform login, or discovery API. Ignore the first listing, then
remember individual identities. Pinned posts and reordered lists are common.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit

from myzing import doctor, uoink_bridge
from myzing.match.process import run_lock
from myzing.study import ingest, proc

from . import catalog, evidence, library, sound, sources

INTERVAL = 30 * 60
LIMIT = 12
_URLS = (
    r"https://www\.youtube\.com/(?:@[A-Za-z0-9_.-]{1,60}|channel/UC[A-Za-z0-9_-]{22})/(?:shorts|videos)",
    r"https://www\.youtube\.com/playlist\?list=[A-Za-z0-9_-]{8,96}",
    r"https://www\.tiktok\.com/@[A-Za-z0-9_.]{1,32}",
    r"https://www\.instagram\.com/[A-Za-z0-9_.]{1,30}",
)
_SHARE_FIELDS = {
    "www.youtube.com": {"si", "feature"},
    "www.instagram.com": {"igsh", "igshid", "utm_source", "utm_medium"},
    "www.tiktok.com": {"_r", "_t", "is_from_webapp"},
}


def source(value):
    if not isinstance(value, str) or len(value) > 320 or uoink_bridge.redact(value) != value:
        raise ValueError("Choose a public collection.")
    value = value.strip().rstrip("/")
    if value in ("lowkey", "https://lowkey.so", "https://www.lowkey.so"):
        return "lowkey"
    value = re.sub(r"^https://(instagram|youtube|tiktok)\.com/", r"https://www.\1.com/", value)
    value = re.sub(r"^https://m\.youtube\.com/", "https://www.youtube.com/", value)
    # Discard app share tags before validating the public address. Leave
    # unknown fields in place so the fixed patterns below still reject them.
    base, _, query = value.partition("?")
    if query:
        discard = _SHARE_FIELDS.get(urlsplit(base).netloc, ())
        fields = [part for part in query.split("&") if part.partition("=")[0] not in discard
                  or not re.fullmatch(r"\w+=[a-zA-Z0-9_.%=-]+", part)]
        value = base.rstrip("/") + ("?" + "&".join(fields) if fields else "")
    if re.fullmatch(r"https://www\.youtube\.com/(?:@[\w.-]+|channel/UC[\w-]+)", value):
        value += "/videos"
    if any(re.fullmatch(rule, value) for rule in _URLS):
        return value
    raise ValueError("Use lowkey, a YouTube playlist or channel, or a public TikTok or Instagram profile.")


def _post(feed, ident):
    """Build links from validated post IDs, never follow arbitrary extractor output."""
    host = urlsplit(feed).hostname
    if host == "www.youtube.com" and re.fullmatch(r"[A-Za-z0-9_-]{11}", ident):
        return "https://www.youtube.com/watch?v=" + ident
    if host == "www.tiktok.com" and re.fullmatch(r"\d{10,24}", ident):
        return feed + "/video/" + ident
    if host == "www.instagram.com" and re.fullmatch(r"[A-Za-z0-9_-]{5,20}", ident):
        return "https://www.instagram.com/p/" + ident + "/"
    return ""


def _downloader():
    cmd = doctor.resolve_ytdlp_argv()
    if not cmd:
        raise ValueError("Install the study extra for public video feeds.")
    return [*cmd, "--ignore-config", "--no-cache-dir", "--no-warnings", "--socket-timeout", "12",
            "--retries", "1", "--extractor-retries", "1", "--quiet"]


def listing(feed):
    feed = source(feed)
    if feed == "lowkey":
        return {v["ref"]: v for v in catalog.gallery()}
    result = proc.run([*_downloader(), "--flat-playlist", "--playlist-end", "30", "--skip-download",
                       "--print", "%(id)s\t%(duration)s\t%(live_status)s", "--", feed], timeout=65)
    found = {}
    for row in result.stdout.splitlines():
        fields = row.split("\t")
        if len(fields) != 3 or fields[2] in ("is_live", "is_upcoming", "post_live"):
            continue
        url = _post(feed, fields[0])
        if url:
            found[url] = dict(url=url, duration=float(fields[1]) if re.fullmatch(r"\d{1,10}(\.\d+)?", fields[1]) else 0)
    if result.returncode or not found:
        raise ValueError("No complete public listing. Save posts to your Uoink shelf if this profile requires sign-in.")
    return found


def _study(entry, seconds):
    """Fetch one public file without browser cookies. Check duration before running models."""
    if entry.get("duration", 0) > seconds:
        return None
    url = entry.get("video") or entry["url"]
    library.folder().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".feed-", dir=library.folder()) as folder:
        path = Path(folder)
        cmd = [*_downloader(), "--no-playlist", "--write-info-json", "--max-filesize", "512M",
               "--match-filters", f"duration <=? {seconds} & !is_live", "-f", ingest.YTDLP_FORMAT,
               "--merge-output-format", "mp4", "-o", "media.%(ext)s", "-P", folder, "--", url]
        result = proc.run(cmd, timeout=480)
        if result.returncode:
            raise ValueError("Could not retrieve a public video. Retry later or use a local Uoink save.")
        files = [p for p in path.glob("media.*") if p.suffix.lower() in (".mp4", ".webm", ".mov", ".mkv", ".m4v")]
        if not files:
            return None
        if len(files) != 1 or files[0].is_symlink():
            raise ValueError("Expected a single public film.")
        duration = float(ingest.probe(files[0]).get("format", {}).get("duration", "0"))
        if not 0 < duration <= seconds or files[0].stat().st_size > 512 * 1024 * 1024:
            return None
        meta = ingest._read_info_json(path)
        if not isinstance(meta, dict):
            meta = {}
        item = sources.resolve(str(files[0]))
        item.automatic = True
        item.credit = sound.credit(meta)
        item.ref = entry.get("ref", "")
        item.url = sources.link(entry["url"])
        item.title = sound._clean(entry.get("title") or meta.get("title")) or item.url
        item.author = sound._clean(entry.get("company") or meta.get("uploader") or meta.get("channel"))
        return library.capture(item)


def _file(feed):
    key = hashlib.sha256(feed.encode("utf-8")).hexdigest()
    return library.folder() / ".inbox" / "feeds" / (key + ".json")


def _mirror(url, handoff=None):
    response = (handoff or uoink_bridge.capture)(url)
    if not response.get("ok") or response.get("status") not in ("saved", "exists", "queued"):
        raise ValueError("Uoink did not accept this link. Check the local helper and UOINK_TOKEN.")
    return response["status"]


def refresh(value, *, max_seconds=600, mirror=False, due=False, limit=2, now=None, baseline=False,
            while_followed=False, handoff=None, active=None):
    feed = source(value)
    if not 1 <= max_seconds <= 86400 or not 1 <= limit <= 8:
        raise ValueError("Choose a duration and a batch of one to eight new videos.")
    if mirror and feed == "lowkey":
        raise ValueError("Lowkey launch films go directly to Zing. Only social links can also go to Uoink.")
    path = _file(feed)
    now = time.time() if now is None else now
    report = dict(feed=feed, baseline=0, imported=[], reused=0, skipped=0, errors=[], uoink=[], pending=0,
                  checked=now)
    with run_lock(path.parent, folder=path.stem, busy_message="Already checking this source."):
        state = evidence.read(path) if path.is_file() else None
        if state is not None and (not isinstance(state, dict) or state.get("feed") != feed
                                 or not isinstance(state.get("items"), dict)):
            raise ValueError("Invalid public feed history.")
        if due and not baseline and state and 0 <= now - state["checked"] < INTERVAL:
            return state["report"] | {"cached": True, "imported": [], "uoink": [],
                                      "last_handoff": state["report"].get("uoink", [])}
        try:
            current = listing(feed)
        except (OSError, ValueError, RuntimeError):
            if not state or baseline or not due:
                raise
            # A blocked platform should not be contacted on every shelf scan.
            report["errors"].append(dict(item=feed, reason="Public listing unavailable. Will retry in 30 minutes."))
            evidence.save(path, dict(state, checked=now, report=report))
            return report
        if state is None or baseline:
            state = dict(feed=feed, items=dict.fromkeys(current, "before"))
            report["baseline"] = len(current)
        seen = state["items"]
        # Keep retry order across scans. Two broken links cannot hold up later
        # saves, and busy feeds still leave room for an older retry.
        pending = [k for k in current if k not in seen]
        retries = [k for k, v in seen.items() if v in ("retry", "send") and k in current]
        if retries and limit > 1:
            pending.insert(min(len(pending), limit - 1), retries.pop(0))
        pending.extend(retries)
        report["pending"] = max(0, len(pending)-limit)
        checked = now
        for pos, key in enumerate(pending[:limit]):
            if while_followed and selected().get(feed) != mirror:
                break
            if active and not active():
                report["pending"] = len(pending) - pos
                checked = now - INTERVAL  # Resume when the player returns.
                break
            item = current[key]
            done = seen.get(key)
            try:
                if done != "send":
                    result = _study(item, max_seconds)
                    if result is None:
                        seen[key] = "filtered"
                        report["skipped"] += 1
                        continue
                    film, created = result
                    if created:
                        report["imported"].append({k: film[k] for k in ("id", "title", "mode")})
                    else:
                        report["reused"] += 1
                    seen[key] = "send" if mirror else "done"
                if mirror and (not while_followed or selected().get(feed) is True):
                    if active and not active():
                        report["pending"] = len(pending) - pos
                        checked = now - INTERVAL
                        break  # Keep "send" so a later visit need not study the film again.
                    report["uoink"].append(_mirror(item["url"], handoff))
                seen[key] = "done"
            except (OSError, ValueError, RuntimeError, ImportError, TypeError, RecursionError):
                send = seen.pop(key, None) == "send"
                seen[key] = "send" if send else "retry"
                report["errors"].append(dict(item=key, reason="Saved in Zing. Uoink did not accept the link." if send
                                             else "Video unavailable or study failed. Will retry while listed."))
            if mirror:
                # Save an accepted handoff before starting the next long study.
                evidence.save(path, dict(state, checked=now, report=report))
        evidence.save(path, dict(state, checked=checked, report=report))
        return report


def selected():
    path = library.folder() / ".inbox" / "following.json"
    rows = evidence.read(path, 65536) if path.is_file() else {}
    if not isinstance(rows, dict) or len(rows) > LIMIT or any(
            source(k) != k or type(v) is not bool or k == "lowkey" and v for k, v in rows.items()):
        raise ValueError("Invalid source selection.")
    return rows


def select(value, *, remove=False, mirror=False):
    """Only an explicit local player action changes the list. No Uoink settings change."""
    feed = source(value)
    with run_lock(library.folder() / ".inbox", folder="selection", busy_message="Sources are changing."):
        rows = selected()
        if remove:
            rows.pop(feed, None)
        else:
            if len(rows) >= LIMIT and feed not in rows:
                raise ValueError(f"Choose up to {LIMIT} sources.")
            if feed in rows:
                raise ValueError("You already follow that source.")
            report = refresh(feed, mirror=mirror, baseline=True)
            rows[feed] = mirror
        evidence.save(library.folder() / ".inbox" / "following.json", rows)
        return rows, None if remove else report
