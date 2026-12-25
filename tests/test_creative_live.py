"""Use only disposable shelves, fixtures and a loopback session."""

from __future__ import annotations

from email.message import Message
from http.client import HTTPConnection
import io
import json
import os
from types import SimpleNamespace
import threading
from urllib.parse import urlsplit

import pytest

from myzing import cli, storage, uoink_bridge
from myzing.creative import catalog, director, evidence, feeds, inbox, library, live, sources, vision
from test_creative import _answer, _json, indexed  # noqa: F401


def save(shelf, name="A", **values):
    path = shelf / name
    path.mkdir(parents=True, exist_ok=True)
    side = path / (name + ".json")
    evidence.save(side, dict(title=name, video_id=name, duration_seconds=20, source_type="youtube",
                             transcript=[dict(start=0, end=5, text="One large mug.")]) | values)
    return side


def test_new_only_uses_membership_and_does_not_import_an_edited_old_file(zing_workspace, tmp_path, capsys):
    shelf = tmp_path / "Funny"
    old = save(shelf)
    assert _json(capsys, "sync", "--shelf", shelf, "--new-only")["baseline"] == 1
    save(shelf, title="An old item, renamed")
    new = save(shelf, "B")
    os.utime(new, (100, 100))
    before = (old.read_bytes(), new.read_bytes())
    result = _json(capsys, "sync", "--shelf", shelf, "--new-only")
    assert [r["title"] for r in result["imported"]] == ["B"]
    assert not inbox.sync([shelf], new_only=True)["imported"]
    assert [r["title"] for r in inbox.sync([shelf])["imported"]] == ["An old item, renamed"]
    assert before == (old.read_bytes(), new.read_bytes())
    assert len(library.films()) == 2


def test_half_saved_screenshots_and_movie_wait_even_if_cues_exist(zing_workspace, tmp_path, monkeypatch):
    shelf = tmp_path / "Comedy"
    save(shelf, media_file="video/clip.mp4", url="https://example.com/signed?token=ignored")
    save(shelf, "B", screenshots=[dict(filename="one.png", timestamp=3)])
    save(shelf, "C", media_file="../danger.mp4")
    monkeypatch.setattr(library, "capture", lambda *a: pytest.fail("Never fetch the original URL."))
    assert inbox.sync([shelf], now=0, settle=5)["waiting"] == 3
    result = inbox.sync([shelf])
    assert result["waiting"] == 2
    assert [r["item"] for r in result["errors"]] == ["C"]
    assert not result["imported"]
    assert "token" not in (library.folder() / ".inbox/shelves.json").read_text()


def test_retry_bad_save_batch_limit_duration_and_supported_types(zing_workspace, tmp_path):
    shelf = tmp_path / "Ads"
    bad = save(shelf, "0", transcript=["unfinished"])
    os.utime(bad, (100, 100))
    save(shelf, "B")
    save(shelf, "C")
    save(shelf, "Long", duration_seconds=1200)
    save(shelf, "Page", source_type="page")
    one = inbox.sync([shelf, shelf], limit=1)
    assert len(one["imported"]) == 1 and len(one["errors"]) == 1 and one["pending"] >= 1
    second = inbox.sync([shelf])
    assert len(second["imported"]) == 1 and len(second["errors"]) == 1
    assert one["skipped"] + second["skipped"] == 2
    save(shelf, "0")
    # A one-shot scan should retry the repaired sidecar even on a machine
    # where the volume's clock leads Python's clock.
    os.utime(bad, (2_100_000_000, 2_100_000_000))
    last = inbox.sync([shelf], max_seconds=1800, now=2_000_000_000)
    assert {r["title"] for r in last["imported"]} == {"Long", "0"}
    assert not last["errors"] and len(library.films()) == 4


def test_idle_shelf_does_not_rewrite_history(zing_workspace, tmp_path, monkeypatch):
    shelf = tmp_path / "Skits"
    save(shelf)
    inbox.sync([shelf], new_only=True)
    monkeypatch.setattr(evidence, "save", lambda *args: pytest.fail("No new saves."))
    assert not inbox.sync([shelf], new_only=True)["imported"]


def test_shelf_stops_between_items_until_the_next_visit(zing_workspace, tmp_path):
    shelf = tmp_path / "Skits"
    save(shelf, "A")
    save(shelf, "B")
    result = inbox.sync([shelf], active=lambda: not library.films())
    assert len(result["imported"]) == result["pending"] == 1
    assert len(inbox.sync([shelf])["imported"]) == 1
    assert len(library.films()) == 2


def test_mirrored_uoink_transcript_completes_one_film_and_keeps_its_review(indexed, tmp_path):
    folder = library.film_dir(indexed["id"])
    item = evidence.read(folder / "film.json")
    item.update(speech=[], speech_source="", warnings=["No timed speech available."])
    evidence.save(folder / "film.json", item)
    director.review(indexed["id"], _answer(indexed))
    review = (folder / "director.json").read_bytes()
    shelf = tmp_path / "Skits"
    save(shelf, "skit123", url="https://twitter.com/demo/status/1?tracking=here", duration_seconds=8)
    result = inbox.sync([shelf])
    assert result["reused"] == result["linked"] == 1
    assert not result["imported"] and not result["errors"]
    film, = library.films()
    assert film["movie"] and film["speech_source"] == "uoink"
    assert film["speech"][0]["text"] == "One large mug."
    assert film["uoink"] == "uoink://item/skit123"
    assert (folder / "director.json").read_bytes() == review
    assert "tracking" not in (folder / "uoink.json").read_text()
    save(shelf, "different", url="https://x.com/demo/status/1", duration_seconds=30)
    assert len(inbox.sync([shelf])["imported"]) == 1


def test_post_identity_is_scoped_to_platform_and_video():
    key = sources.post_id
    assert key("https://youtu.be/abcdefghijk") == key("https://youtube.com/watch?v=abcdefghijk&t=123")
    assert key("https://www.youtube.com/shorts/abcdefghijk") == ("youtube", "abcdefghijk")
    assert key("https://www.instagram.com/p/AbcDE/") == key("https://instagram.com/reel/AbcDE/")
    assert key("https://www.tiktok.com/@skit/video/12345678901") == ("tiktok", "12345678901")
    assert key("https://x.com/demo/status/12345678901") != key("https://www.tiktok.com/@skit/video/12345678901")
    assert key("https://instagram.com.evil/reel/AbcDE") is None
    assert key("https://www.youtube.com/@skit/videos") is None
    assert key("") is None


def test_shelf_overlap_and_credential_boundaries(zing_workspace, tmp_path):
    with pytest.raises(ValueError, match="outside"):
        inbox.sync([tmp_path])
    with pytest.raises(ValueError, match="outside"):
        inbox.sync([library.folder() / "films"])
    with pytest.raises(ValueError, match="shelf"):
        inbox.sync([], limit=0)
    with pytest.raises(ValueError, match="internal"):
        library.export_path(library.folder() / ".inbox" / "shelves.json")


def test_draft_if_absent_ignores_race_with_review(indexed, monkeypatch):
    def finish(film):
        answer = _answer(film)
        director.review(film["id"], answer)
        return answer, []
    monkeypatch.setattr(vision, "suggest", finish)
    assert not vision.draft_new(indexed["id"])
    assert not (library.film_dir(indexed["id"]) / "draft.json").exists()
    assert library.load(indexed["id"])["director"]["moments"]


def test_draft_if_absent_never_becomes_a_rating(indexed, monkeypatch):
    monkeypatch.setattr(vision, "suggest", lambda f: (_answer(f), []))
    assert vision.draft_new(indexed["id"])
    assert not vision.draft_new(indexed["id"])
    f = library.load(indexed["id"])
    assert f["draft"]["moments"][0]["status"] == "draft"
    assert not f["director"]


@pytest.mark.parametrize("value", ["http://127.0.0.1", "https://instagram.com.evil/handle", "file:///a",
                                   "https://x:pass@www.youtube.com/@studio", "https://www.instagram.com/@test?q=foo",
                                   "https://www.youtube.com/@channel/videos?token=wow",
                                   "https://youtube.com/watch?v=abcdefghijk", "lowkey:company/film", None, {}])
def test_only_fixed_public_feed_shapes(value):
    with pytest.raises(ValueError):
        feeds.source(value)


def test_feed_normalization_and_rebuilt_post_urls(monkeypatch):
    assert feeds.source("https://lowkey.so/") == "lowkey"
    assert feeds.source("https://youtube.com/@Example") == "https://www.youtube.com/@Example/videos"
    assert feeds.source("https://www.youtube.com/playlist?list=PL0123456789").endswith("PL0123456789")
    assert feeds._post("https://www.tiktok.com/@test", "12345678901234").endswith("/@test/video/12345678901234")
    assert feeds._post("https://www.instagram.com/test", "S_S-12345").endswith("/p/S_S-12345/")
    monkeypatch.setattr(feeds.doctor, "resolve_ytdlp_argv", lambda: ["yt-dlp"])

    def listing(cmd, *, timeout):
        assert "--ignore-config" in cmd and "--no-cache-dir" in cmd and "--skip-download" in cmd
        assert cmd[-1] == "https://www.youtube.com/@test/shorts"
        return SimpleNamespace(returncode=0, stdout="abcdefghijk\t45\tNA\nbad/path\t2\tNA\nABCDEFGHIJK\t12\tis_live\n")
    monkeypatch.setattr(feeds.proc, "run", listing)
    assert list(feeds.listing("https://youtube.com/@test/shorts")) == ["https://www.youtube.com/watch?v=abcdefghijk"]


def test_phone_share_tags_never_reach_the_listing_or_create_duplicate_follows(zing_workspace, monkeypatch):
    requested = []

    def listing(feed):
        requested.append(feed)
        return {"a": {}}

    monkeypatch.setattr(feeds, "listing", listing)
    for shared, canonical in (
        ("https://m.youtube.com/@example?si=shared", "https://www.youtube.com/@example/videos"),
        ("https://youtube.com/playlist?list=PL0123456789&si=a-b_c", "https://www.youtube.com/playlist?list=PL0123456789"),
        ("https://instagram.com/example/?igsh=a%3D%3D&utm_source=ig_web_copy_link", "https://www.instagram.com/example"),
        ("https://www.tiktok.com/@example?_t=8Ab_x&_r=1", "https://www.tiktok.com/@example"),
    ):
        feeds.select(shared)
        assert requested[-1] == canonical
        assert canonical in feeds.selected() and shared not in feeds.selected()
        with pytest.raises(ValueError, match="already follow"):
            feeds.select(canonical)
    assert len(requested) == 4
    for url in ("https://youtube.com/@test?si=shared&token=secret", "https://instagram.com/test?si=shared",
                "https://www.youtube.com/@test?si=foo#secret", "https://evil.example/@test?si=shared"):
        with pytest.raises(ValueError):
            feeds.source(url)


def test_first_follow_and_reorder_do_not_download_retries_are_independent(zing_workspace, monkeypatch):
    def video(key):
        return {"ref": "lowkey:f/" + key, "url": "https://x.com/f/status/1", "video": "private-path"}
    listing = [video("first"), video("pinned")]
    monkeypatch.setattr(catalog, "gallery", lambda: list(listing))
    calls = []

    def study(entry, seconds):
        calls.append(entry["ref"])
        if entry["ref"].endswith("flaky") and calls.count(entry["ref"]) == 1:
            raise ValueError("temporary media URL with private query")
        return dict(id="1" * 16, title=entry["ref"], mode="video"), True
    monkeypatch.setattr(feeds, "_study", study)
    assert feeds.select("lowkey")[1]["baseline"] == 2
    assert feeds.selected() == {"lowkey": False}
    listing.reverse()
    assert not feeds.refresh("lowkey")["imported"] and not calls
    listing.extend([video("flaky"), video("second"), video("third")])
    one = feeds.refresh("lowkey", now=1000)
    assert len(one["imported"]) == 1 and len(one["errors"]) == 1 and one["pending"] == 1
    assert feeds.refresh("lowkey", due=True, now=1001)["cached"] and len(calls) == 2
    two = feeds.refresh("lowkey", due=True, now=1000 + feeds.INTERVAL)
    assert len(two["imported"]) == 2 and not two["errors"]
    assert calls == ["lowkey:f/flaky", "lowkey:f/second", "lowkey:f/third", "lowkey:f/flaky"]
    assert not feeds.refresh("lowkey")["imported"]
    assert "private" not in feeds._file("lowkey").read_text()
    feeds.select("lowkey", remove=True)
    assert not feeds.selected()
    listing.append(video("while-away"))
    assert feeds.select("lowkey")[1]["baseline"] == 6 and len(calls) == 4


def test_no_follow_on_failed_listing(zing_workspace, monkeypatch):
    def error():
        raise ValueError("No public listing")
    monkeypatch.setattr(catalog, "gallery", error)
    with pytest.raises(ValueError, match="public listing"):
        feeds.select("lowkey")
    assert feeds.selected() == {} and not feeds._file("lowkey").exists()


def test_failed_public_listing_keeps_history_and_backs_off(zing_workspace, monkeypatch):
    calls = []
    def listing(_):
        calls.append(1)
        if len(calls) == 2:
            raise ValueError("signed media URL with private data")
        return {"old": {"url": "https://example.com/first"}}
    monkeypatch.setattr(feeds, "listing", listing)
    monkeypatch.setattr(feeds, "_study", lambda *args: pytest.fail("Baseline items remain skipped."))
    feeds.refresh("lowkey", now=0)
    result = feeds.refresh("lowkey", now=feeds.INTERVAL, due=True)
    assert result["errors"] and "private" not in str(result)
    assert feeds.refresh("lowkey", now=feeds.INTERVAL + 60, due=True)["cached"]
    assert len(calls) == 2
    assert not feeds.refresh("lowkey", now=2*feeds.INTERVAL, due=True)["errors"]
    assert len(calls) == 3


def test_failed_items_rotate_on_persistent_errors(zing_workspace, monkeypatch):
    rows, attempts = {}, []
    def study(item, seconds):
        attempts.append(item["id"])
        raise ValueError("Unavailable.")
    monkeypatch.setattr(feeds, "listing", lambda _: dict(rows))
    monkeypatch.setattr(feeds, "_study", study)
    feeds.refresh("lowkey")
    rows.update({k: {"id": k} for k in "abc"})
    for _ in range(3):
        assert feeds.refresh("lowkey")["pending"] == 1
    assert attempts == list("abcabc")


def test_unfollow_during_study_cancels_handoff_and_remaining_downloads(zing_workspace, monkeypatch):
    feed = "https://www.youtube.com/@studio/shorts"
    rows = {}
    monkeypatch.setattr(feeds, "listing", lambda _: dict(rows))
    def study(item, seconds):
        assert item["id"] == "first"
        feeds.select(feed, remove=True)
        return dict(id="2"*16, title="Saved", mode="video"), True
    monkeypatch.setattr(feeds, "_study", study)
    monkeypatch.setattr(feeds, "_mirror", lambda *args: pytest.fail("User stopped following before handoff."))
    feeds.select(feed, mirror=True)
    rows.update({k: dict(id=k, url="https://example.com") for k in ("first", "second")})
    result = feeds.refresh(feed, mirror=True, while_followed=True)
    assert not result["uoink"] and len(result["imported"]) == 1
    assert not feeds.selected()


def test_idle_session_resumes_handoff_and_queue_without_duplicate_download(zing_workspace, monkeypatch):
    feed = "https://www.youtube.com/@studio/shorts"
    rows, studies, sent = {}, [], []
    monkeypatch.setattr(feeds, "listing", lambda _: dict(rows))
    def study(item, seconds):
        studies.append(item["url"])
        return dict(id="3"*16, title="Saved", mode="video"), True
    def send(url):
        sent.append(url)
        return dict(ok=True, status="queued")
    monkeypatch.setattr(feeds, "_study", study)
    feeds.refresh(feed, mirror=True, now=1)
    rows.update({key: {"url": key} for key in ("first", "second")})
    first = feeds.refresh(feed, now=60, mirror=True, active=lambda: not studies, handoff=send)
    assert first["pending"] == 2 and not sent and studies == ["first"]
    again = feeds.refresh(feed, now=61, due=True, mirror=True, handoff=send)
    assert not again["pending"] and studies == ["first", "second"]
    assert sorted(sent) == ["first", "second"]


def test_incomplete_draft_resumes_in_next_live_session_without_restudy(indexed, monkeypatch):
    path = library.film_dir(indexed["id"]) / "film.json"
    evidence.save(path, evidence.read(path) | {"arrival": 1234})
    monkeypatch.setattr(library, "capture", lambda *args: pytest.fail("No restudy."))
    calls = []
    def model(film):
        calls.append(film["id"])
        if len(calls) == 1:
            raise ValueError("Model unavailable.")
        return _answer(film), []
    monkeypatch.setattr(vision, "suggest", model)
    session = live.Session(suggest=True)
    session.start()
    session.visited -= 100
    session._refresh()
    assert not calls and session.report["drafts_waiting"] == 1
    session.status()
    session._refresh()
    assert session.report["errors"] and session.report["drafts_waiting"] == 1
    session._refresh()
    assert calls == [indexed["id"]]
    reopened = live.Session(suggest=True)
    reopened.start()
    reopened.status(refresh=True)
    reopened.worker.join(5)
    assert reopened.report["drafts"] == 1 and not reopened.drafts
    assert reopened.status()["drafted"] == [indexed["id"]]
    assert len(calls) == 2 and library.load(indexed["id"])["draft"]["moments"]
    final = live.Session(suggest=True)
    final.start()
    assert not final.drafts


def test_explicit_uoink_handoff_retries_without_a_second_study(zing_workspace, monkeypatch):
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    feed = "https://www.youtube.com/@studio/shorts"
    rows = {}
    monkeypatch.setattr(feeds, "listing", lambda _: dict(rows))
    visits, sends = [], []
    def study(entry, seconds):
        visits.append(entry["url"])
        return dict(id="2" * 16, title="An act", mode="video"), True
    def send(post):
        sends.append(post)
        return dict(ok=True, status="error" if len(sends) == 1 else "queued")
    monkeypatch.setattr(feeds, "_study", study)
    monkeypatch.setattr(uoink_bridge, "capture", send)
    feeds.refresh(feed, mirror=True)
    rows[url] = dict(url=url)
    assert feeds.refresh(feed, mirror=True)["errors"]
    assert feeds.refresh(feed, mirror=True)["uoink"] == ["queued"]
    assert not feeds.refresh(feed, mirror=True)["uoink"]
    assert visits == [url] and sends == [url, url]
    with pytest.raises(ValueError, match="Lowkey"):
        feeds.refresh("lowkey", mirror=True)


def test_local_launcher_handoff_only_runs_for_new_posts_with_explicit_consent(zing_workspace, monkeypatch):
    monkeypatch.delenv("UOINK_TOKEN", raising=False)
    feed = "https://www.youtube.com/@studio/shorts"
    rows = {}
    sent = []
    def send(post):
        sent.append(post)
        return dict(ok=True, status="queued")
    session = live.Session(handoff=send)
    assert session.status()["mirror"] and not sent
    monkeypatch.setattr(feeds, "listing", lambda _: dict(rows))
    monkeypatch.setattr(feeds, "_study", lambda *_: (dict(id="8"*16, title="Scene", mode="video"), False))
    session.post("/api/sources", dict(action="follow", feed=feed))
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    rows[url] = dict(url=url)
    monkeypatch.setattr(feeds, "INTERVAL", 0)
    session._refresh()
    assert not sent
    session.post("/api/sources", dict(action="remove", feed=feed))
    session.post("/api/sources", dict(action="follow", feed=feed, mirror=True))
    assert not sent
    second = "https://www.youtube.com/watch?v=abcdefghij2"
    rows[second] = dict(url=second)
    session._refresh()
    session._refresh()
    assert sent == [second] and not os.environ.get("UOINK_TOKEN")


def test_shelf_appears_after_reopening_and_never_changes_original(zing_workspace, tmp_path):
    shelf = tmp_path / "New"
    shelf.mkdir()
    first = live.Session([shelf])
    first.start()
    assert first.status(refresh=True)["busy"]
    first.worker.join(5)
    assert not first.status()["ids"]
    side = save(shelf)
    os.utime(side, (1, 1))
    body = side.read_bytes()
    paused = live.Session([shelf], ready=lambda: False)
    assert paused.status(refresh=True)["paused"] and not paused.worker
    session = live.Session([shelf], suggest=True)
    session.start()
    session.status(refresh=True)
    session.worker.join(5)
    result = session.status(refresh=True)
    assert not result["busy"] and len(result["ids"]) == 1
    assert result["report"]["drafts"] == 0 and not result["report"]["errors"]
    assert result["report"]["checked"] > 0
    arrival = library.load(result["ids"][0])["arrival"]
    assert arrival > 0
    first.start()
    assert f'"arrival":{arrival}' in (library.folder() / "index.html").read_text("utf-8")
    assert side.read_bytes() == body
    assert "One large mug." in (library.folder() / "index.html").read_text("utf-8")


def test_live_server_origin_token_media_ranges_and_writes(indexed, monkeypatch):
    monkeypatch.delenv("UOINK_TOKEN", raising=False)
    session = live.Session()
    with live.opened(session) as (server, link):
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
        worker.start()
        try:
            base = urlsplit(link)
            def call(path, headers=None, value=None, method="GET"):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    conn.request(method, path, headers=headers or {}, body=json.dumps(value) if value is not None else None)
                    response = conn.getresponse()
                    return response.status, dict(response.getheaders()), response.read()
                finally:
                    conn.close()
            assert call("/")[0] == 403
            assert call("/?" + base.query, {"Host": "outside.invalid"})[0] == 403
            code, headers, _ = call("/?" + base.query)
            assert code == 303 and headers["Location"] == "/"
            assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
            cookie = {"Cookie": headers["Set-Cookie"].split(";")[0]}
            assert b"Creative library" in call("/", cookie)[2]
            assert call("/storyboard.html", cookie)[0] == 200
            assert call("/api/status", cookie)[0] == 200
            file = f"/films/{indexed['id']}/media.mp4"
            assert call(file, cookie | {"Range": "bytes=1-4"})[2] == b"rigi"
            assert call(file, cookie | {"Range": "bytes=-5"})[2] == b"media"
            assert call(file, cookie | {"Range": "bytes=300-"})[0] == 416
            assert call(file, cookie, method="HEAD")[2] == b""
            for path in ("/feedback.json", "/.inbox/shelves.json", file + "/../film.json", "/films/../index.html"):
                assert call(path, cookie)[0] == 404
            body = dict(film=indexed["id"], answer=_answer(indexed))
            local = cookie | {"Origin": "http://" + base.netloc}
            assert call("/api/review", cookie, body, "POST")[0] == 403
            assert call("/api/review", local, body, "POST")[0] == 415
            # A refusal must arrive even when the request was still being sent.
            large = dict(body, padding="x" * 1_500_000)
            assert [call("/api/review", cookie, large, "POST")[0] for _ in range(5)] == [403] * 5
            headers = local | {"Content-Type": "application/json"}
            assert call("/api/review", headers | {"Origin": "https://outside.invalid"}, body, "POST")[0] == 403
            assert call("/api/review", headers, body, "POST")[0] == 200
            mid = library.load(indexed["id"])["director"]["moments"][0]["id"]
            changes = dict(kind="zing-creative-choices", version=1, changes=[dict(id=mid, old="clear", choice="keep")])
            assert call("/api/learn", headers, changes, "POST")[0] == 200
            assert call("/api/learn", headers, [], "POST")[0] == 400
            assert call("/api/sources", headers, dict(action="follow", feed="lowkey", mirror=True), "POST")[0] == 400
            assert call("/api/sync", headers, {}, "POST")[0] == 200
        finally:
            server.shutdown()
            worker.join(5)


@pytest.mark.parametrize("size, sent, code, reason", [
    ("4", b"", 400, "Expecting value"), ("4", TimeoutError("timed out"), 400, "timed out"), ("four", b"", 400, "invalid literal"),
    ("1", b"{", 400, "Expecting property name"), ("0", b"", 413, "request size"), ("2000001", b"", 413, "request size")])
def test_live_server_says_why_a_request_failed(size, sent, code, reason):
    """Reading comes before answering, but a dropped upload is still not called a wrong size."""
    class Upload(io.BytesIO):
        def read(self, *args):
            if isinstance(sent, Exception):
                raise sent
            return sent

    def answers(**headers):
        request = object.__new__(live.handler(live.Session(), 80, "token"))
        request.headers = Message()
        for name, value in ({"Host": "127.0.0.1:80", "Cookie": "zing_creative_80=token", "Origin": "http://127.0.0.1:80",
                             "Content-Type": "application/json", "Content-Length": size} | headers).items():
            request.headers[name] = value
        request.rfile, said = Upload(), []
        request._json = lambda status, value: said.append((status, value["error"]))
        request.do_POST()
        return said

    ((status, error),) = answers()
    assert status == code and reason in error
    assert [status for status, _ in answers(Origin="https://outside.invalid")] == [403]
    assert [status for status, _ in answers(**{"Content-Type": "text/plain"})] == [415]


def test_live_cli_defaults_are_local_and_new_only(zing_workspace, monkeypatch, tmp_path, capsys):
    calls = []
    def record(session, port, open_page):
        calls.append((session.root, session.shelves, session.new_only, session.suggest, port, open_page))
    monkeypatch.setattr(live, "run", record)
    shelf = tmp_path / "Videos"
    assert cli.main(["creative", "live", "--shelf", str(shelf), "--port", "0", "--no-open"]) == 0
    assert calls == [(storage.workspace_root(), [shelf.resolve()], True, False, 0, False)]
    assert cli.main(["creative", "live", "--max-seconds", "0"]) == 1
