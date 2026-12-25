"""`zing fonts fetch` against a real local server that fails in the ways a font host does."""

from __future__ import annotations

import hashlib
import json
import socket
import socketserver
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

import pytest

from myzing.fonts import command, library

BODIES = {
    "/one.ttf": b"first font " * 4000,
    "/one.txt": b"first license",
    "/two.ttf": b"second font " * 4000,
    "/two.txt": b"second license",
}


class FontServer(ThreadingHTTPServer):
    """Answers each path from its plan, one step per request; the last step repeats."""

    daemon_threads = True

    def __init__(self, handler=None):
        self.plans, self.requests = {}, []
        super().__init__(("127.0.0.1", 0), handler or Handler)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def server_bind(self):  # skip HTTPServer's reverse name lookup, which stalls on macOS
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        seen = self.server.requests.count(self.path)
        self.server.requests.append(self.path)
        plan = self.server.plans.get(self.path, ["ok"])
        step, body = plan[min(seen, len(plan) - 1)], BODIES[self.path]
        self.close_connection = True
        if step == "no answer":
            return
        if isinstance(step, int):
            self.send_response(step)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if step == "drop chunked":
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"%x\r\n" % len(body) + body[: len(body) // 2])
            return
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write({"ok": body, "drop": body[: len(body) // 2], "drop at start": b"",
                          "wrong bytes": b"x" * len(body)}[step])


@pytest.fixture
def server(monkeypatch):
    with FontServer() as httpd:
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        monkeypatch.setattr(library, "manifest", lambda: {"version": 1, "fonts": [
            dict(id=name, family=f"Family {name.title()}", bundled=False, weights=[None], license="OFL-1.1",
                 file=f"{name}.ttf", license_file="LICENSE.txt",
                 url=f"{httpd.url}/{name}.ttf", license_url=f"{httpd.url}/{name}.txt",
                 sha256=hashlib.sha256(BODIES[f"/{name}.ttf"]).hexdigest(),
                 license_sha256=hashlib.sha256(BODIES[f"/{name}.txt"]).hexdigest())
            for name in ("one", "two")]})
        monkeypatch.setattr(library, "urlopen", build_opener(ProxyHandler({})).open)  # never this machine's proxy
        yield httpd
        httpd.shutdown()


@pytest.fixture
def waits(monkeypatch):
    """Record each wait and move a fake clock by it, so no test really waits."""
    seen = []
    monkeypatch.setattr(library, "sleep", seen.append, raising=False)
    monkeypatch.setattr(library, "monotonic", lambda: sum(seen), raising=False)
    return seen


def fetch(workspace, *extra):
    return command.run(["fetch", "--all", "--workspace", str(workspace), *extra])


def saved(workspace):
    return {path.relative_to(workspace / "fonts").as_posix()
            for path in (workspace / "fonts").rglob("*") if path.is_file()}


@pytest.mark.parametrize("failure", [503, 500, "drop", "drop at start", "drop chunked", "no answer"])
def test_a_failure_that_clears_does_not_stop_the_fetch(tmp_path, server, waits, capsys, failure):
    server.plans = {"/one.ttf": [failure, failure, "ok"], "/two.txt": [failure, "ok"]}
    assert fetch(tmp_path, "--json") == 0
    out, err = capsys.readouterr()
    assert [row["available"] for row in json.loads(out)["fonts"]] == [True, True]
    assert (tmp_path / "fonts/one/one.ttf").read_bytes() == BODIES["/one.ttf"]
    assert saved(tmp_path) == {"one/one.ttf", "one/LICENSE.txt", "two/two.ttf", "two/LICENSE.txt"}
    assert waits == [1, 2, 1]
    assert "Family One font (one)" in err and "trying again in 1 s" in err


@pytest.mark.parametrize("failure", [503, "drop", "drop chunked", "no answer"])
def test_a_failure_that_stays_names_the_font_and_keeps_the_rest(tmp_path, server, waits, capsys, failure):
    server.plans = {"/two.ttf": [failure]}
    assert fetch(tmp_path) == 1
    message = capsys.readouterr().out
    assert "Family Two font (two)" in message and f"{server.url}/two.ttf" in message
    assert "after 14 tries" in message and "run the same zing fonts fetch command again" in message
    assert server.requests.count("/two.ttf") == 14 and waits == [1, 2, 4] + [8] * 10
    assert sum(waits) <= library.RETRY_SECONDS == 90
    assert saved(tmp_path) == {"one/one.ttf", "one/LICENSE.txt"}  # nothing half-written for "two"
    assert [row["status"] for row in library.inventory(tmp_path)] == ["fetched", "not fetched"]

    server.plans, server.requests = {}, []
    assert fetch(tmp_path) == 0
    assert server.requests == ["/two.ttf", "/two.txt"]


@pytest.mark.parametrize("status", [404, 403, 410])
def test_a_missing_file_is_asked_for_once(tmp_path, server, waits, capsys, status):
    server.plans = {"/one.ttf": [status]}
    assert fetch(tmp_path) == 1
    message = capsys.readouterr().out
    assert "Family One font (one)" in message and f"{server.url}/one.ttf" in message
    assert str(status) in message and "after 1 try:" in message
    assert server.requests == ["/one.ttf"] and waits == []
    assert saved(tmp_path) == set()


def test_wrong_bytes_are_refused_without_another_try(tmp_path, server, waits, capsys):
    server.plans = {"/one.txt": ["wrong bytes"]}
    assert fetch(tmp_path) == 1
    message = capsys.readouterr().out
    assert "SHA-256 mismatch: one license" in message and f"{server.url}/one.txt" in message
    assert "run the same zing fonts fetch command again" in message
    assert server.requests == ["/one.ttf", "/one.txt"] and waits == []
    assert saved(tmp_path) == set()


@pytest.mark.parametrize("status, tries", [(404, 1), (403, 1), (407, 1), (503, 14)])
def test_an_https_proxy_refusal_follows_the_same_rule(monkeypatch, waits, status, tries):
    """urllib hides a proxy's answer to CONNECT inside a plain OSError, not an HTTPError."""
    asked = []

    class Proxy(Handler):
        def do_CONNECT(self):
            asked.append(self.path)
            self.close_connection = True
            self.send_response(status)
            self.end_headers()

    with FontServer(Proxy) as proxy:
        threading.Thread(target=proxy.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        tls = HTTPSHandler(context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))  # reads no machine TLS settings
        opener = build_opener(ProxyHandler({"https": proxy.url}), tls)
        monkeypatch.setattr(library, "urlopen", opener.open)
        monkeypatch.setattr("urllib.request.proxy_bypass", lambda host: False)  # ignore this machine's NO_PROXY
        try:
            with pytest.raises(OSError, match=f"Family Example font .* after {tries} (try|tries): .*{status}"):
                library._download("https://fonts.invalid/example.ttf", "Family Example font (example)")
        finally:
            proxy.shutdown()
    assert len(asked) == tries and len(waits) == tries - 1


def test_a_host_that_refuses_most_requests_still_gets_there(tmp_path, server, waits):
    """The 2026-12-25 outage: CI saw five refusals in a row for one file."""
    server.plans = {path: [503] * 9 + ["ok"] for path in BODIES}
    assert fetch(tmp_path) == 0
    assert all(row["available"] for row in library.inventory(tmp_path))


def test_a_slow_failure_uses_up_the_time_too(tmp_path, server, monkeypatch):
    clock = [0]

    def hang(url, timeout):
        clock[0] += timeout
        raise TimeoutError("timed out")

    monkeypatch.setattr(library, "urlopen", hang)
    monkeypatch.setattr(library, "monotonic", lambda: clock[0], raising=False)
    monkeypatch.setattr(library, "sleep", lambda wait: clock.__setitem__(0, clock[0] + wait), raising=False)
    with pytest.raises(OSError, match="after 3 tries: timed out"):
        library.fetch(["one"], tmp_path)
    assert clock[0] < 120


@pytest.mark.parametrize("reason", [ssl.SSLCertVerificationError("certificate verify failed"),
                                    socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed")])
def test_a_bad_certificate_or_unknown_host_is_not_tried_again(tmp_path, server, waits, monkeypatch, reason):
    calls = []

    def refuse(url, **kwargs):
        calls.append(url)
        raise URLError(reason)

    monkeypatch.setattr(library, "urlopen", refuse)
    with pytest.raises(OSError, match="Family One font .* after 1 try: .*failed.*run the same"):
        library.fetch(["one"], tmp_path)
    assert len(calls) == 1 and waits == []


def test_a_temporary_lookup_failure_is_tried_again(tmp_path, server, waits, monkeypatch):
    real, failures = library.urlopen, [URLError(socket.gaierror(socket.EAI_AGAIN, "try again"))]
    monkeypatch.setattr(library, "urlopen", lambda *a, **k: (_ for _ in ()).throw(failures.pop())
                        if failures else real(*a, **k))
    assert library.fetch(["one"], tmp_path)[0]["available"]
    assert waits == [1]


def test_no_try_starts_after_the_limit_when_a_wait_runs_long(tmp_path, server, monkeypatch):
    clock = [0]
    server.plans = {"/one.ttf": [503]}
    monkeypatch.setattr(library, "monotonic", lambda: clock[0], raising=False)
    monkeypatch.setattr(library, "sleep", lambda wait: clock.__setitem__(0, clock[0] + 3600), raising=False)
    with pytest.raises(OSError, match="after 1 try: HTTP Error 503"):
        library.fetch(["one"], tmp_path)
    assert server.requests == ["/one.ttf"]
