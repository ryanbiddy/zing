"""Optional local session. Only the open player requests shelf refreshes and pitches."""

from __future__ import annotations

from contextlib import contextmanager
import hmac
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit
import webbrowser

from myzing import storage
from myzing.local_http import ThreadingHTTPServer

from . import brainstorm, director, feeds, focus, inbox, library, shoot, taste, viewer

_MEDIA = re.compile(r"/films/([0-9a-f]{16})/(media\.mp4|frames/[0-9]{1,3}\.jpg)")


DEFAULT_PORT = 8787


class Session:
    def __init__(self, shelves=(), *, new_only=True, max_seconds=600, interval=60, ready=None, suggest=False,
                 handoff=None, selection=None):
        self.root = storage.workspace_root()
        self.shelves = [Path(p).expanduser().resolve() for p in shelves]
        if not 1 <= max_seconds <= 86400:
            raise ValueError("Choose a maximum duration between 1 and 86400 seconds.")
        self.new_only = new_only
        self.max_seconds = max_seconds
        self.interval = interval
        self.ready = ready
        self.suggest = suggest
        self.handoff = handoff
        self.selection = selection
        self.guard = threading.Lock()
        self.model = threading.Lock()
        self.pitch = None
        self.pending_ideas = {}
        self.changing = threading.Lock()
        self.worker = None
        self.last = 0
        self.report = {}
        self.hold = False
        self.visited = time.monotonic()
        self.closing = False
        self.drafts = {}
        self.drafted = set()
        self.rebuild = False

    def landing(self):
        if self.selection is None:
            return "/"
        card = self.selection
        return "/storyboard.html#" + urlencode({"pitch": card["film"], **card["selection"]})

    def start(self):
        viewer.build()
        self.closing = False
        if self.suggest:
            # A closed window or an interrupted model run can leave an
            # automatic import with pictures but no draft. Reuse its frames.
            for film in library.films():
                if (film.get("arrival") and film["frames"] and not film["director"]
                        and not (library.film_dir(film["id"]) / "draft.json").exists()):
                    self.drafts[film["id"]] = (film["title"], 0)

    def active(self):
        # Both player pages send regular requests. Allow for browser timer
        # throttling, but don't start another film after a tab disappears.
        if self.closing or time.monotonic() - self.visited >= 90:
            return False
        if not self.hold and self.ready is not None and not self.ready():
            self.hold = True
        return not self.hold

    def can_send(self):
        return self.handoff is not None or bool(os.environ.get("UOINK_TOKEN", "").strip())

    def _index(self):
        self.rebuild = True
        viewer.build()
        self.rebuild = False

    def _publish(self, rows, *, linked=False):
        if self.suggest:
            for row in rows:
                if row["mode"] != "transcript":
                    self.drafts[row["id"]] = (row["title"], 0)
        if rows or linked:
            self._index()

    def _suggest(self, report):
        from . import vision
        count = 0
        for fid, (title, retry) in list(self.drafts.items()):
            if retry > time.monotonic():
                report["errors"].append(dict(item=title, reason="Saved. Will retry local suggestions."))
                continue
            if count >= 4 or not self.active():
                break
            count += 1
            try:
                drafted = vision.draft_new(fid)
            except (ValueError, RuntimeError, OSError, ImportError):
                self.drafts[fid] = (title, time.monotonic() + 1800)
                report["errors"].append(dict(item=title, reason="Saved. Will retry local suggestions in 30 minutes."))
                continue
            del self.drafts[fid]
            if drafted:
                report["drafts"] += 1
                self._index()
                self.drafted.add(fid)

    def _refresh(self):
        with storage.use_workspace(self.root), self.model:
            report = dict(imported=[], errors=[], waiting=0, pending=0, feeds={}, drafts=0, skipped=0, baseline=0)
            try:
                if self.rebuild:
                    self._index()
                for shelf in self.shelves:
                    if not self.active():
                        break
                    try:
                        result = inbox.sync([shelf], new_only=self.new_only, max_seconds=self.max_seconds,
                                            limit=4, settle=5, active=self.active)
                        for k in ("imported", "errors", "waiting", "pending", "skipped", "baseline"):
                            report[k] += result[k]
                        self._publish(result["imported"], linked=result["linked"])
                    except (OSError, ValueError, RuntimeError) as exc:
                        report["errors"].append({"item": shelf.name, "reason": str(exc)[:180]})
                for feed, mirror in feeds.selected().items():
                    if not self.active():
                        break
                    try:
                        if feed not in feeds.selected():
                            continue
                        result = feeds.refresh(feed, max_seconds=self.max_seconds, mirror=mirror, due=True,
                                               while_followed=True, handoff=self.handoff, active=self.active)
                        report["feeds"][feed] = result
                        for k in ("imported", "errors", "pending"):
                            report[k] += result[k]
                        self._publish(result["imported"])
                    except (OSError, ValueError, RuntimeError) as exc:
                        report["errors"].append({"item": feed, "reason": str(exc)[:180]})
                if self.drafts:
                    self._suggest(report)
                report["drafts_waiting"] = len(self.drafts)
                report["checked"] = time.time()
                self.report = report
            except (OSError, ValueError, RuntimeError) as exc:
                self.report = {"error": str(exc)}
            finally:
                self.last = time.monotonic()

    def status(self, *, refresh=False):
        with self.guard:
            self.visited = time.monotonic()
            busy = self.worker is not None and self.worker.is_alive()
            followed = feeds.selected() if self.selection is None else []
            if (refresh and (self.shelves or followed or self.drafts or self.rebuild) and not busy and not self.model.locked()
                    and (not self.last or time.monotonic()-self.last >= self.interval)):
                self.hold = self.ready is not None and not self.ready()
                if not self.hold:
                    self.worker = threading.Thread(target=self._refresh, name="Zing shelf scan")
                    self.worker.start()
                    busy = True
            base = library.folder() / "films"
            ids = sorted(p.name for p in base.glob("*") if library.FILM_ID.fullmatch(p.name)
                         and (p / "film.json").is_file()) if not busy else []
            return dict(busy=busy, paused=self.hold, shelves=[p.name for p in self.shelves], report=self.report, ids=ids,
                        drafted=sorted(self.drafted) if not busy else [],
                        followed=followed, mirror=self.can_send(),
                        max_seconds=self.max_seconds, suggest=self.suggest)

    def post(self, path, body):
        if path == "/api/sync":
            return self.status(refresh=True)
        if path == "/api/sources":
            if self.selection is not None:
                raise ValueError("Open Creative live separately to manage sources.")
            if (body.get("action") not in ("follow", "remove") or type(body.get("mirror", False)) is not bool
                    or body.get("mirror") and not self.can_send()):
                raise ValueError("Choose a source. Sending links to Uoink requires a configured UOINK_TOKEN.")
            with self.changing:
                rows, initial = feeds.select(body.get("feed"), remove=body["action"] == "remove",
                                             mirror=body.get("mirror", False))
                self.last = 0
                self.report = {}
            return {"followed": rows, "baseline": initial["baseline"] if initial else None}
        if path == "/api/focus":
            film = library.load(body.get("film"))
            card = focus.describe(film, body.get("focus"), opened=self.selection)
            cuts = shoot.recent(card)
            return {"focus": card, "local": brainstorm.available(film, card),
                    "saved": cuts[0]["board"] if cuts else None, "earlier": cuts[1:]}
        if path == "/api/shoot":
            with self.changing:
                return shoot.save(body)
        if path in ("/api/brief", "/api/answer"):
            packet = body.get("packet")
            request = body if path == "/api/brief" else packet.get("brief") if isinstance(packet, dict) else None
            # Fresh requests must match the card the creator read. For an
            # answer, check_packet also verifies the rest of the saved brief.
            spec, _, rows, anchors = brainstorm.brief(request, opened=self.selection if path == "/api/brief" else None)
            prepared = brainstorm.packet(spec, rows, anchors)
            if path == "/api/brief":
                return prepared
            brainstorm.check_packet(packet, prepared)
            return {"boards": brainstorm.assistant_boards(spec, anchors, body.get("answer"), card=prepared.get("focus"))}
        if path == "/api/brainstorm":
            if self.ready is not None and not self.ready():
                raise ValueError("Local models are paused. Try again when the computer is free.")
            if not self.model.acquire(blocking=False):
                raise ValueError("The local model is busy studying a save or writing ideas. Try again shortly.")

            def progress(number, attempt):
                self.pitch = {"idea": number, "attempt": attempt}

            try:
                return {"boards": brainstorm.generate(body, on_step=progress, opened=self.selection,
                                                       pending=self.pending_ideas)}
            finally:
                self.pitch = None
                self.model.release()
        if path == "/api/review":
            film = body.get("film")
            answer = body.get("answer")
            if not isinstance(answer, dict):
                raise ValueError("Expected checked notes from the player.")
            director.review(film, answer, append="base" in answer)
            viewer.build()
            return {"film": film}
        if path == "/api/learn":
            taste.import_feedback(body)
            viewer.build()
            return {"saved": True}
        raise ValueError("Unknown action.")


def _resource(path):
    if path in ("/", "/index.html", "/storyboard.html"):
        file = library.folder() / ("storyboard.html" if path == "/storyboard.html" else "index.html")
        if file.is_file() and not file.is_symlink():
            return file, "text/html; charset=utf-8"
    match = _MEDIA.fullmatch(path)
    if match:
        root = library.film_dir(match[1])
        file = root / match[2]
        if file.is_file() and file.resolve() == root.resolve() / match[2]:
            return file, "image/jpeg" if path.endswith(".jpg") else "video/mp4"
    return None


def handler(session, port, token):
    host = f"127.0.0.1:{port}"
    cookie = f"zing_creative_{port}"

    class Handler(BaseHTTPRequestHandler):
        timeout = 20

        def log_message(self, *args):
            pass  # The launch URL opens this session until it ends, so it must not enter logs.

        def _allowed(self):
            return self.headers.get("Host") == host and any(
                hmac.compare_digest(c.strip().encode(), f"{cookie}={token}".encode())
                for c in self.headers.get("Cookie", "").split(";"))

        def _headers(self, status, length, kind="application/json", extra=None):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _json(self, code, value):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._headers(code, len(body))
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            if (self.command == "GET" and self.headers.get("Host") == host
                    and hmac.compare_digest(self.path.encode(), ("/?t="+token).encode())):
                return self._headers(303, 0, extra={"Location": session.landing(), "Set-Cookie":
                                     f"{cookie}={token}; HttpOnly; SameSite=Strict; Path=/"})
            if not self._allowed():
                return self._json(403, {"error": "Open the link from Zing Creative."})
            with storage.use_workspace(session.root):
                try:
                    path = urlsplit(self.path).path
                    if path == "/api/status":
                        return self._json(200, session.status())
                    if path == "/api/pitch":
                        return self._json(200, {"progress": session.pitch})
                    if path == "/favicon.ico":
                        return self._headers(204, 0)
                    found = _resource(path)
                    if found:
                        return self._file(*found)
                except (ConnectionError, TimeoutError):
                    return
                except (OSError, ValueError):
                    pass
                self._json(404, {"error": "Not part of this library."})

        do_HEAD = do_GET

        def _file(self, file, kind):
            length = file.stat().st_size
            start, end = 0, length - 1
            header = self.headers.get("Range")
            extra = {"Accept-Ranges": "bytes"}
            if header:
                match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", header)
                if match and match[1]:
                    start = int(match[1])
                    end = min(end, int(match[2]) if match[2] else start + (8 << 20) - 1)
                elif match and match[2]:
                    start = max(length-int(match[2]), 0)
                else:
                    start = length
                if start > end:
                    return self._headers(416, 0, extra={"Content-Range": f"bytes */{length}"})
                extra["Content-Range"] = f"bytes {start}-{end}/{length}"
            with file.open("rb") as stream:
                remaining = end-start+1
                self._headers(206 if header else 200, remaining, kind, extra)
                if self.command != "HEAD":
                    stream.seek(start)
                    while remaining:
                        chunk = stream.read(min(remaining, 1 << 18))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)

        def do_POST(self):
            # Read before answering. Windows resets a socket closed with unread data, and the reason is lost.
            problem = raw = None
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if 1 <= length <= 2_000_000:
                    raw = self.rfile.read(length)
            except (ValueError, OSError) as exc:
                problem = exc
            if not self._allowed() or self.headers.get("Origin") != "http://" + host:
                return self._json(403, {"error": "Local player only."})
            if self.headers.get_content_type() != "application/json":
                return self._json(415, {"error": "Send JSON."})
            try:
                if problem:
                    raise problem
                if raw is None:
                    return self._json(413, {"error": "Invalid request size."})
                body = json.loads(raw)
                if not isinstance(body, dict):
                    raise ValueError("Supply an object.")
                with storage.use_workspace(session.root):
                    data = session.post(self.path, body)
            except (ValueError, OSError, RuntimeError, RecursionError, TypeError, ImportError) as exc:
                return self._json(400, {"error": str(exc)[:400]})
            self._json(200, data)
    return Handler


@contextmanager
def opened(session, port=0):
    if not 0 <= port <= 65535:
        raise ValueError("Choose a port between 0 and 65535.")
    token = secrets.token_urlsafe(32)
    with ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler) as server:
        session.start()
        server.RequestHandlerClass = handler(session, server.server_port, token)
        try:
            yield server, f"http://127.0.0.1:{server.server_port}/?t={token}"
        finally:
            session.closing = True
            if session.worker:
                session.worker.join()


def _open(address):
    """Start the browser without the Uoink credential, which this process still needs for links and follows."""
    token = os.environ.pop("UOINK_TOKEN", None)
    try:
        return webbrowser.open(address)
    finally:
        if token is not None:
            os.environ["UOINK_TOKEN"] = token


def run(session, port, open_page=True, idle=150, *, on_ready=None, stop=None):
    with opened(session, port) as (server, address):
        if not open_page or not _open(address):
            if on_ready is not None:
                raise ValueError("No browser opened. Run zing creative live --no-open in a local terminal.")
            print(address, flush=True)
        if on_ready is not None:
            on_ready()
        server.timeout = 1
        try:
            while (server.idle_remaining(idle) > 0 or
                   session.worker and session.worker.is_alive()):
                if stop is not None and stop.is_set():
                    break
                server.handle_request()
        except KeyboardInterrupt:
            pass
