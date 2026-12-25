"""Open an exact, local Uoink moment without starting the clip factory or downloading a URL."""
from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import math
import os
from urllib.parse import quote
import urllib.request

from myzing import uoink_bridge, urls
from myzing.handoff import HandoffError, _kept_media
from . import focus, library, live, sound, sources

_MAX_BYTES = 32_000_000


def _details(ref):
    item = uoink_bridge._item_id_from_ref(ref)
    token = uoink_bridge._token()
    if not token or not item:
        raise HandoffError("uoink_unavailable")
    try:
        url = uoink_bridge.helper_url().rstrip("/") + "/yoinks/" + quote(item, safe="") + "/details"
        request = urllib.request.Request(uoink_bridge.credential_safe_url(url))
        request.add_unredirected_header("X-Uoink-Token", token)
        with urls.open_no_redirect(request, timeout=15) as response:
            data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise ValueError
        payload = json.loads(data.decode("utf-8"))
    except (ValueError, OSError, RuntimeError, RecursionError):
        raise HandoffError("uoink_unavailable") from None
    if (not isinstance(payload, dict) or payload.get("ok") is not True or payload.get("video_id") != item
            or not isinstance(payload.get("details"), dict)
            or payload["details"].get("video_id", item) != item):
        raise HandoffError("moment_unavailable")
    return payload["details"]


def _time(*values):
    for v in values:
        if type(v) not in (int, float, str):
            continue
        try:
            t = float(v)
        except (ValueError, OverflowError):
            continue
        if math.isfinite(t) and 0 <= t <= 86400:
            return t
    return None


def _text(text):
    return uoink_bridge.redact(" ".join(text.split())) if isinstance(text, str) else ""


def _source(ref, data):
    diar = data.get("diarization")
    segments = next((s for s in (data.get("transcript"), data.get("segments"),
                                 diar.get("segments") if isinstance(diar, dict) else None)
                     if isinstance(s, list) and s), [])
    cues = []
    for row in segments:
        if not isinstance(row, dict):
            continue
        start = _time(row.get("start"), row.get("start_seconds"))
        end = _time(row.get("end"), row.get("end_seconds"))
        text = _text(row.get("text") or row.get("content"))
        if text and start is not None and end is not None and start < end:
            cues.append(dict(start=start, end=end, text=text))
    cues.sort(key=lambda c: c["start"])
    duration = _time(data.get("duration_seconds")) or max((c["end"] for c in cues), default=0)
    return sources.Source(None, _text(data.get("title") or data.get("episode_title")) or "Uoink save",
                          ref=ref, url=sources.link(data.get("url") or data.get("source_url")),
                          author=_text(data.get("channel") or data.get("author")), duration=duration, cues=cues,
                          credit=_credit(data))


def _credit(data):
    """Keep the sound's own credit, but never a field that holds the local helper credential."""
    found = sound.credit(data)
    return {} if any(uoink_bridge.redact(v) != v for v in found.values()) else found


def selected(ref, at, until=None, cue_hash=None, *, lines_out=None):
    try:
        choice = focus.selection(at, until)
    except ValueError:
        raise HandoffError("invalid_moment") from None
    if not choice:
        raise HandoffError("invalid_moment")
    source = _source(ref, _details(ref))
    if lines_out is not None and cue_hash is None:
        # Return the original clock, including a last cue that may later be
        # clipped to the measured video. A second call verifies this exact span.
        for row in source.cues:
            if row["end"] > at and (row["start"] < until if until is not None else row["start"] <= at):
                lines_out.append(dict(at=row["start"], until=row["end"], text=row["text"][:400],
                                      cue_hash=hashlib.sha256(row["text"].encode()).hexdigest()))
                if len(lines_out) == 12:
                    break
    if cue_hash is not None:
        if focus.selected_line(source.cues, at, until, cue_hash) is None:
            raise HandoffError("stale_moment")
        choice["cue"] = cue_hash

    def fits(duration):
        return at < duration and (cue_hash is not None or until is None or until <= duration)

    def clipped(duration):
        return [dict(c, end=min(c["end"], duration)) for c in source.cues if c["start"] < duration]

    # The saved runtime can be rounded in either direction. A kept movie
    # with a larger discrepancy is already rejected by the study pipeline.
    if source.duration and not fits(source.duration + 1):
        raise HandoffError("invalid_moment")
    try:
        path, media = _kept_media(ref)
    except HandoffError as exc:
        if exc.code != "media_unavailable" or not source.cues:
            raise
        path = None
    film = None
    if path:
        movie = replace(source, video=str(path), digest=media["media"]["sha256"], notes=list(source.notes))
        try:
            def usable(duration):
                return fits(duration) and (not source.duration or abs(duration - source.duration) <= 1)

            saved, created = library.capture(movie, accept=usable)
            duration = saved["duration"]
            if saved["ref"] == ref and usable(duration):
                movie.cues = clipped(duration)
                if movie.cues and saved["speech"] != movie.cues:
                    saved = library.update_saved_cues(saved, movie)
                if not source.cues or saved["speech"] == movie.cues:
                    film = saved
        except (OSError, ValueError, RuntimeError, ImportError):
            # A missing local codec or incompatible movie clock need not
            # strand a creator who has a perfectly good timed transcript.
            film = None
    if film is None:
        if source.duration and not fits(source.duration):
            raise HandoffError("invalid_moment")
        source.cues = clipped(source.duration)
        if not source.cues:
            raise HandoffError("moment_unavailable")
        film, created = library.capture(sources.without_movie(source))
    film = library.fill_credit(film, source)
    if cue_hash is not None:
        # Authenticate the original span above, then use the same clock as
        # the stored cue. A hand-entered range is never silently changed.
        choice["end"] = min(until, film["duration"])
    try:
        card = focus.describe(film, choice)
    except ValueError:
        raise HandoffError("invalid_moment") from None
    return card, created


def serve(ref, args, ready):
    card, created = selected(ref, args.at, args.until, args.cue_hash)
    # Drop the local helper credential before starting the browser or a model.
    token = os.environ.pop("UOINK_TOKEN", None)
    try:
        session = live.Session(selection=card)
        with live.opened(session) as (server, page):
            ready(page, library.film_dir(card["film"]), not created, False)
            server.timeout = 1
            while server.idle_remaining(args.idle_minutes * 60) > 0 or session.model.locked():
                server.handle_request()
    finally:
        if token is not None:
            os.environ["UOINK_TOKEN"] = token
