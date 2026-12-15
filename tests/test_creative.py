"""End-to-end creative library tests. All peer/media access is isolated."""

import json
from copy import deepcopy
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import cli, storage, uoink_bridge
from myzing.creative import catalog, director, evidence, frames, library, moments, plan, sources, taste, viewer, vision
from myzing.factory import tools
from myzing.schemas import AudioLayout, Breakdown, CaptionEvent, Shot, VideoMeta, Word
from myzing.study import captions, ingest
from test_factory_brand_kit import browser_tools


def _json(capsys, *args, code=0):
    result = cli.main(["creative", *map(str, args), "--json"])
    stream = capsys.readouterr()
    assert result == code, (stream.out, stream.err)
    return json.loads(stream.out)


def _save(base, **kwargs):
    directory = base / "Saved_clip"
    directory.mkdir(exist_ok=True)
    raw = dict(video_id="1234", title="An example", duration_seconds=20,
               url="https://x.com/example/status/1234?key=private#frag",
               channel="Studio", transcript=[dict(start=5, end=7, text="a specific phrase")])
    evidence.save(directory / "Saved_clip.json", {**raw, **kwargs})
    return directory


def _answer(film, *changes):
    sample = dict(kind="proof", title="Show a user's post", start=3.1, end=4.9, at=4,
                  tags=["tweet-screenshot", "proof-stack"], what="A real post is visible.",
                  why="The exact claim can be checked.", adapt="Show a reply you have permission to use.")
    return dict(sha256=film["sha256"], summary="One example carries the claim.",
                moments=[{**sample, **row} for row in changes or [{}]], dismiss=[])


@pytest.fixture
def indexed(zing_workspace, monkeypatch):
    b = Breakdown(meta=VideoMeta("https://x.com/demo/status/1", "x", title="Launch",
                                  duration=8, media_path="media.mp4"),
                  shots=[Shot(0, 0, 3), Shot(1, 3, 8)],
                  audio=AudioLayout(loudness_curve=[-10, -30, -9, -12]),
                  words=[Word("tweet", .1, .7), Word("screenshots", .8, 1.3), Word("hello", 5, 5.3)],
                  captions=[CaptionEvent("Hello!", 2, 4)])
    base = storage.save_breakdown(b, "demo")
    movie = b"original media"
    (base / "media.mp4").write_bytes(movie)
    evidence.save(base / "creative-screen.json",
                  dict(sha256=hashlib.sha256(movie).hexdigest(),
                       screen=[dict(start=3.5, end=4.5, text="A post @founder · 10h Repost")]))
    monkeypatch.setattr(frames, "collect", lambda *args: ([0., .5, 1., 2., 3., 4., 4.5, 6., 7.9], []))
    monkeypatch.setattr(ingest, "probe", lambda path: {"streams": [
        {"codec_type": "video", "duration": "8", "width": 480, "height": 640}, {"codec_type": "audio"}]})
    monkeypatch.setattr(plan.probe, "probe_file", lambda p: plan.probe.parse_probe(ingest.probe(p)))
    film, created = library.capture("demo", breakdown=True)
    assert created
    return film


def test_split_gallery_script_only_accepts_public_film_objects():
    item = dict(id="10", slug="launch", companySlug="brand-one", company="Brand", title="$$2m",
                sourceUrl="https://x.com/brand/status/123", videoUrl="https://stream.mux.com/abcd01234.m3u8")
    raw = json.dumps([item, dict(item, slug="evil", videoUrl="https://stream.mux.com.evil/id.m3u8"),
                      dict(item, slug="../bad"), item], separators=(",", ":"))
    page = "<script>garbage()</script>" + "".join(
        "<script>self.__next_f.push(" + json.dumps([1, part]) + ")</script>"
        for part in [raw[:81], raw[81:]])
    assert catalog.parse(page) == [dict(ref="lowkey:brand-one/launch", title="$2m", company="Brand",
                                        url=item["sourceUrl"], video=item["videoUrl"])]
    with pytest.raises(ValueError, match="No playable films"):
        catalog.parse("<script>alert('ignored')</script>")


def test_gallery_commands_and_attribution(monkeypatch, capsys, zing_workspace):
    row = dict(ref="lowkey:d/one", company="Desk", title="Launch", url="https://x.com/desk/status/123",
               video="https://stream.mux.com/abcd01234.m3u8")
    monkeypatch.setattr(catalog, "gallery", lambda: [row])
    assert _json(capsys, "catalog", "desk") == [{k: row[k] for k in ("ref", "company", "title", "url")}]
    source = sources.resolve("lowkey:d/one")
    assert source.author == "Desk" and source.video == row["video"]
    assert "gallery" in _json(capsys, "study", "https://lowkey.so/", code=1)["error"]
    with pytest.raises(ValueError, match="Unknown film"):
        sources.resolve("lowkey:d/other")
    assert not sources.link("https://user:password@example.com/private")
    assert not sources.link("javascript:alert(1)")
    assert sources.link("https://www.youtube.com/watch?v=abcdefghijk") == "https://www.youtube.com/watch?v=abcdefghijk"
    assert sources.link("https://youtube.com/watch?key=private&v=abcdefghijk&t=12") == "https://youtube.com/watch?v=abcdefghijk"
    assert sources.link("https://x.com/a/status/1?session=secret") == "https://x.com/a/status/1"


def test_saved_transcript_at_nonopening_time_is_searchable_and_portable(tmp_path, capsys, zing_workspace):
    new_workspace = tmp_path / "second"
    source = _save(tmp_path, title="</script><script>throw Error(42)</script>")
    result = _json(capsys, "study", source, "--workspace", new_workspace)
    assert result["created"] and result["mode"] == "transcript"
    assert result["url"] == "https://x.com/example/status/1234"
    assert result["ref"] == "uoink://item/1234"
    assert result["moments"] and not library.films()
    page = Path(result["library"]).read_text(encoding="utf-8")
    assert "throw Error(42)" in page and "<script>throw" not in page and "key=private" not in page
    assert "__LIBRARY_DATA__" not in page and "default-src 'none'" in page
    assert not _json(capsys, "study", source, "--workspace", new_workspace)["created"]
    found = _json(capsys, "find", "specific phrase", "--workspace", new_workspace)
    assert [(m["kind"], m["start"]) for m in found] == [("dialogue", 5)]
    assert found[0]["jump"].endswith("#" + found[0]["id"])
    assert _json(capsys, "find", "tweet screenshots", "--workspace", new_workspace) == []
    with storage.use_workspace(new_workspace):
        f = library.load(result["id"])
        note = dict(basis="words", start=5, end=7, at=6, tags=["spoken-question"], kind="story")
        assert director.validate(f, _answer(f, note))["moments"][0]["frame"] is None
        with pytest.raises(ValueError, match="picture evidence"):
            director.validate(f, _answer(f, {**note, "tags": ["tweet-screenshot"]}))
        with pytest.raises(ValueError, match="timed dialogue"):
            director.validate(f, _answer(f, {**note, "start": 0, "end": 2, "at": 1}))


@pytest.mark.parametrize("bad", ["../escape.png", "C:\\outside.png", "images/frame.jpg", "\\\\host\\item.png", "x.txt"])
def test_rejects_nonlocal_uoink_screenshots(tmp_path, bad):
    with pytest.raises(ValueError, match="filenames"):
        sources.saved_folder(_save(tmp_path, screenshots=[dict(filename=bad, timestamp=3)]))


@pytest.mark.parametrize("override", [
    {"video_id": ""}, {"duration_seconds": 0}, {"duration_seconds": True}, {"transcript": []},
    {"transcript": [{"start": 6, "end": 1, "text": "backwards"}]},
    {"transcript": [{"start": 40, "end": 45, "text": "too late"}]},
    {"screenshots": [{"filename": "still.png", "timestamp": "0:93:00"}]},
])
def test_invalid_uoink_saves_do_not_publish(zing_workspace, tmp_path, override):
    with pytest.raises(ValueError):
        library.capture(str(_save(tmp_path, **override)))
    assert not library.films()


def test_screenshot_clock_without_movie(tmp_path, zing_workspace, monkeypatch):
    from PIL import Image
    directory = _save(tmp_path, screenshots=[dict(filename="one.jpg", timestamp="00:00:05.250"),
                                            dict(filename="missing.jpg", timestamp=9)])
    (directory / "screenshots").mkdir()
    Image.new("RGB", (180, 120), "blue").save(directory / "screenshots" / "one.jpg")
    monkeypatch.setattr(frames, "_scan", lambda *args: [])
    f, _ = library.capture(str(directory))
    assert f["mode"] == "screenshots" and f["frames"] == [5.25] and not f["has_audio"]
    assert any("missing" in n for n in f["warnings"])
    assert Path(library.packet(f)["sheets"][0]).is_file()
    assert library.packet(f)["media"] is None
    assert frames.nearest(f["frames"], 2, 5.25) is None
    assert taste.search([f], taste.Learning([f]), kind="frame")[0]["start"] == 5.25
    sample = dict(start=5, end=6, at=5.25, tags=["insert"])
    for update, match in [({"kind": "transition"}, "moving footage"),
                          ({"kind": "sound", "basis": "sound"}, "audio track")]:
        with pytest.raises(ValueError, match=match):
            director.validate(f, _answer(f, {**sample, **update}))
    f2, made = library.capture(str(directory))
    assert f2["id"] == f["id"] and not made
    Image.new("RGB", (180, 120), "red").save(directory / "screenshots" / "one.jpg")
    assert library.capture(str(directory))[0]["id"] != f["id"]


def test_handoff_checks_size_and_hash_before_analysis(tmp_path, monkeypatch, zing_workspace):
    file = tmp_path / "kept.mp4"
    file.write_bytes(b"data")
    digest = hashlib.sha256(b"data").hexdigest()
    data = dict(state="available", source_url="https://example.com/v", item_ref="uoink://item/item-1",
                media=dict(path=str(file), sha256=digest, byte_length=4))
    refs = []
    def resolve(ref):
        refs.append(ref)
        return {"ok": True, "data": data}
    monkeypatch.setattr(uoink_bridge, "resolve_kept_media", resolve)
    monkeypatch.setattr(uoink_bridge, "item_metadata", lambda ref: {"title": "My clip", "author": "A"})
    s = sources.resolve("uoink:item-1")
    assert refs == ["uoink://item/item-1"]
    assert s.video == str(file) and s.digest == digest and s.title == "My clip"
    file.write_bytes(b"oops")
    with pytest.raises(ValueError):
        sources.resolve("uoink:item-1")
    data["state"] = "absent"
    with pytest.raises(ValueError, match="no kept video"):
        library.capture("uoink:item-1")


def test_missing_peer_never_refetches(capsys, zing_workspace):
    result = _json(capsys, "study", "uoink:abc", code=1)
    assert "UOINK_TOKEN" in result["error"] and "folder" in result["error"]
    assert not library.films()


def test_ocr_retains_persistent_feed_only_for_creative_observer(tmp_path, monkeypatch):
    sample = "@user · 2h Repost"
    monkeypatch.setattr(captions, "_iter_frames", lambda *args: ((i/4, .25, i) for i in range(80)))
    monkeypatch.setattr(captions, "_changed", lambda *args: False)
    monkeypatch.setattr(captions, "_ocr", lambda *args: [captions.Line(sample, .99, .12)])
    monkeypatch.setattr(captions, "_engine", lambda: (object(), "test"))
    out = []
    old = captions.read_captions(tmp_path / "v.mp4", 20)
    new = captions.read_captions(tmp_path / "v.mp4", 20, observations_out=out)
    assert new == old and not new.captions
    assert len(out) == 80
    assert evidence.screen_track(out, 20) == [dict(start=0, end=20, text=sample)]
    out[1] = captions.Observation(.25, .25, [])
    assert len(evidence.screen_track(out, 20)) == 2


@pytest.mark.parametrize("text", ["tweet screenshots", "original post", "email@user.net · 2h", "Send @demo a message",
                                  "@demo", "20 Reposts", "https://x.com/a/status/9",
                                  "thanks @name for the repost", "retweet my friend @user", "@abc\n· 12h",
                                  "Report · Oct 24", "Review on Oct 24 with @client", "@test · Feb 95",
                                  "client@example.com · Oct 24", "meet @demo tomorrow · Oct 24",
                                  "@demo Uploaded April 1 12:07 AM EST Pending Submission @other 123,456 Views"])
def test_tweet_mention_without_same_sample_identifiers_is_not_a_post(indexed, text):
    indexed["screen"] = [dict(start=1, end=2, text=text), dict(start=2, end=3, text="Repost")]
    assert not any("tweet-screenshot" in item["tags"] for item in moments.detect(indexed))


def test_search_and_packet_use_cached_actual_footage(indexed, capsys, tmp_path):
    for term in ("What videos use tweet screenshots?", "X posts", "screenshots of tweets"):
        hits = _json(capsys, "find", term)
        assert len(hits) == 1 and hits[0]["status"] == "candidate" and hits[0]["start"] == 3.3
        assert "@founder" in hits[0]["what"]
    assert len(_json(capsys, "find", "founder", "--kind", "screen")) == 1
    assert _json(capsys, "find", "audio-drop")[0]["kind"] == "sound"
    assert _json(capsys, "find", "hello")[0]["kind"] == "dialogue"
    assert _json(capsys, "find", "jokes") == []
    info = _json(capsys, "study", "demo", "--breakdown")
    assert not info["created"] and info["id"] == indexed["id"]
    packet = _json(capsys, "packet", indexed["id"])
    assert packet["answer"]["sha256"] == indexed["sha256"]
    assert "setup" in packet["instructions"]
    assert packet["speech"][0]["text"] == "tweet screenshots"
    assert Path(packet["media"]).read_bytes() == b"original media"
    assert packet["cuts"] == [3]
    bad = _json(capsys, "packet", "../escape", code=1)
    assert "film ID" in bad["error"]
    path = tmp_path / "packet.json"
    _json(capsys, "packet", indexed["id"], "--out", path)
    assert evidence.read(path) == packet


def test_cached_study_rejects_mismatched_ocr(indexed):
    (storage.breakdown_dir("demo") / "media.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError, match="no longer match"):
        sources.cached("demo")


def test_tweet_timestamp_needs_the_handle_row_but_not_a_middle_dot(indexed):
    for y, expected in ((.2, True), (.8, False)):
        obs = captions.Observation(1, .25, [captions.Line("@example", .99, .2, .1),
                                             captions.Line("2h", .96, y, .4)])
        indexed["screen"] = evidence.screen_track([obs], 8)
        assert any("tweet-screenshot" in item["tags"] for item in moments.detect(indexed)) is expected


@pytest.mark.parametrize("sample", ["@team·14h", "Designer @studio · Oct 24", "Studio designlab·Oct 24\n@artist",
                                    "A name @team\n12:07 PM · Dec 14, 2026 · 201K Views"])
def test_post_headers_include_calendar_dates_and_expanded_views(indexed, sample):
    indexed["screen"] = [dict(start=2, end=2.2, text=sample)]
    posts = [m for m in moments.detect(indexed) if "tweet-screenshot" in m["tags"]]
    assert len(posts) == 1 and posts[0]["status"] == "candidate"


def test_failed_frame_read_keeps_earlier_screen_samples(tmp_path, monkeypatch):
    def interrupted(*args):
        yield 0, .25, 0
        raise OSError("decode stopped")
    monkeypatch.setattr(captions, "_iter_frames", interrupted)
    monkeypatch.setattr(captions, "_ocr", lambda *args: [captions.Line("Useful sample", .99, .2)])
    monkeypatch.setattr(captions, "_engine", lambda: (object(), "test"))
    samples = []
    result = captions.read_captions(tmp_path / "v.mp4", 20, observations_out=samples)
    assert "decode stopped" in result.warnings[-1]
    assert [s.text for s in samples] == ["Useful sample"]


@pytest.mark.parametrize("source", ["https://example.com/download.mp4?token=private-value", "/private-value/local.mp4"])
def test_no_signed_links_or_input_paths_persist_in_the_library(indexed, source):
    saved = storage.load_breakdown("demo")
    media = storage.breakdown_dir("demo") / "media.mp4"
    saved.meta.source_url = saved.meta.title = source
    saved.warnings = ["Read " + source]
    saved.captions = [CaptionEvent("@demo · 1h Repost", 0, 1)]
    new = library.folder() / "separate"
    new.mkdir()
    s = sources.Source(source, "", url=sources.link(source))
    film = library._make(new, s, saved, media, [], indexed["sha256"])
    assert not film["screen"]
    assert not any("tweet-screenshot" in m["tags"] for m in film["observed"])
    for f in new.rglob("*.json"):
        assert "private-value" not in f.read_text("utf-8")


def test_rescan_preserves_reviews_and_original_measurements(indexed, capsys, monkeypatch):
    fid = indexed["id"]
    d = library.film_dir(fid)
    original = (d / "film.json").read_bytes()
    previous = director.review(fid, _answer(indexed))["director"]
    taste.choose(previous["moments"][0]["id"], "keep")
    def rescan(path, duration, *, local_models_only, observations_out):
        assert path == d / "media.mp4" and local_models_only and duration == 8
        observations_out.append(captions.Observation(1, .25, [captions.Line("@studio 3h", .99, .1)]))
        return captions.CaptionsResult(provenance={"ocr_backend": "test"})
    monkeypatch.setattr(captions, "read_captions", rescan)
    assert _json(capsys, "rescan", fid)["screen_samples"] == 1
    assert _json(capsys, "find", "studio", "--kind", "screen")[0]["start"] == 1
    hits = _json(capsys, "find", "tweets")
    assert [(m["status"], m["choice"]) for m in hits] == [("director", "keep"), ("candidate", None)]
    assert (d / "film.json").read_bytes() == original
    assert library.load(fid)["director"] == previous
    before = (d / "ocr.json").read_bytes()
    monkeypatch.setattr(captions, "read_captions", lambda *a, **kw: captions.CaptionsResult())
    assert "Rescan failed" in _json(capsys, "rescan", fid, code=1)["error"]
    assert (d / "ocr.json").read_bytes() == before


def test_exports_cannot_masquerade_as_internal_reviews(indexed, capsys):
    fid = indexed["id"]
    target = library.film_dir(fid) / "director.json"
    for cmd in ("packet", "suggest"):
        assert "internal files" in _json(capsys, cmd, fid, "--out", target, code=1)["error"]
    assert not target.exists()
    assert "internal files" in _json(capsys, "packet", fid, "--out", library.folder() / "feedback.json", code=1)["error"]


def test_reject_candidate_without_a_positive_then_add_a_note(indexed, tmp_path, capsys):
    fid = indexed["id"]
    post = _json(capsys, "find", "tweets")[0]
    path = tmp_path / "review.json"
    evidence.save(path, dict(sha256=indexed["sha256"], moments=[], dismiss=[post["id"]], summary=""))
    assert not _json(capsys, "review", fid, path)["director_notes"]
    assert not _json(capsys, "find", "X posts")
    assert not _json(capsys, "patterns")["techniques"]
    evidence.save(path, _answer(indexed, {"tags": ["unrelated"]}))
    assert _json(capsys, "review", fid, path, "--append")["director_notes"] == 1
    assert not _json(capsys, "find", "X posts")
    assert library.load(fid)["director"]["dismiss"] == [post["id"]]


def test_review_one_draft_and_finish_the_others_in_later_sessions(indexed, tmp_path, capsys):
    fid = indexed["id"]
    draft = library.film_dir(fid) / "draft.json"
    # Same time, same technique. The first check changes the timing and title.
    evidence.save(draft, _answer(indexed, {}, {"title": "Another reading"}, {"title": "A third"}))
    original = draft.read_bytes()
    first, second, third = [m["id"] for m in library.load(fid)["draft"]["moments"]]
    path = tmp_path / "checked.json"
    evidence.save(path, _answer(indexed, {"title": "A new reading", "start": 3.4, "from_draft": first}))
    for _ in range(2):
        result = _json(capsys, "review", fid, path)
        assert (result["director_notes"], result["draft_notes"]) == (1, 2)
    assert {m["id"] for m in _json(capsys, "find", "--status", "draft")} == {second, third}
    assert [m["id"] for m in _json(capsys, "packet", fid)["draft"]["moments"]] == [second, third]
    film = library.load(fid)
    card = viewer._card(film, taste.Learning([film]))
    assert [m["id"] for m in card["moments"] if m["status"] == "draft"] == [second, third]
    mid = film["director"]["moments"][0]["id"]
    change = _answer(indexed, {"title": "Corrected"}, {"title": "New angle", "from_draft": second})
    change.update(base=card["reviewVersion"], replaces=[mid, None])
    evidence.save(path, change)
    result = _json(capsys, "review", fid, path, "--append")
    assert (result["director_notes"], result["draft_notes"]) == (2, 1)
    assert [m["id"] for m in _json(capsys, "find", "--status", "draft")] == [third]
    assert "changed" in _json(capsys, "review", fid, path, "--append", code=1)["error"]
    evidence.save(path, dict(sha256=indexed["sha256"], moments=[], dismiss=[third]))
    assert _json(capsys, "review", fid, path, "--append")["draft_notes"] == 0
    assert not _json(capsys, "find", "--status", "draft")
    assert len(_json(capsys, "find", "--status", "director")) == 2
    assert draft.read_bytes() == original


def test_plain_review_only_retires_an_exact_draft_match(indexed):
    fid = indexed["id"]
    draft = library.film_dir(fid) / "draft.json"
    evidence.save(draft, _answer(indexed, {}, {"title": "Different explanation"}))
    first, second = library.load(fid)["draft"]["moments"]
    with pytest.raises(ValueError, match="draft from this film"):
        director.review(fid, _answer(indexed, {"from_draft": indexed["observed"][0]["id"]}))
    with pytest.raises(ValueError, match="Unknown note fields"):
        director.validate(indexed, _answer(indexed, {"from_draft": first["id"]}), status="draft")
    film = director.review(fid, _answer(indexed, {"what": "A correction without a source ID."}))
    assert film["draft"]["moments"] == [first, second]
    film = director.review(fid, _answer(indexed), replace=True)
    assert film["draft"]["moments"] == [second]


def test_player_keeps_manual_dismissal_when_replacement_is_removed(indexed, tmp_path, browser_tools):
    fid = indexed["id"]
    evidence.save(library.film_dir(fid) / "draft.json", _answer(indexed, {}, {"title": "Another draft"}))
    first, second = library.load(fid)["draft"]["moments"]
    post = next(m for m in indexed["observed"] if "tweet-screenshot" in m["tags"])
    script = tmp_path / "review.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const [url,post,draft,out]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  const page=await browser.newPage({offline:true,viewport:{width:390,height:810}});
  page.setDefaultTimeout(5000);
  const click=name=>page.getByRole('button',{name,exact:true}).click();
  await page.goto(url+'#'+post);
  await click('Dismiss suggestion');await click('Write a note');
  for(const [name,value] of Object.entries({summary:'A preview.',title:'A label',why:'A reminder.',
      adapt:'Use a label.',tags:'label'}))await page.fill('[name='+name+']',value);
  await click('Save checked note');await page.reload();
  await click('Edit checked note');await click('Remove from export');
  await page.getByRole('button',{name:'Undo dismissal'}).waitFor();
  await page.goto(url+'#'+draft);await click('Review draft');
  await page.fill('[name=title]','Changed after checking');await click('Save checked note');
  const [download]=await Promise.all([page.waitForEvent('download'),click('Export checked notes (1)')]);
  await download.saveAs(out);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    path = tmp_path / "review.json"
    run = tools.run(node, script, viewer.build().as_uri(), post["id"], first["id"], path,
                    cwd=sidecar, env=tools.sidecar_env(tmp_path / "browser"), capture_output=True,
                    text=True, encoding="utf-8", timeout=35)
    assert run.returncode == 0, run.stderr
    answer = evidence.read(path)
    assert answer["dismiss"] == [post["id"]]
    assert answer["moments"][0]["from_draft"] == first["id"]
    assert director.review(fid, answer)["draft"]["moments"] == [second]


def test_corrections_keep_references_and_choices_and_reject_stale_changes(indexed, capsys, tmp_path):
    fid = indexed["id"]
    first = director.review(fid, _answer(indexed))["director"]
    mid = first["moments"][0]["id"]
    taste.choose(mid, "keep")
    old_plan = plan.create("Film")
    corrected = _answer(indexed, {"title": "Show a customer's post", "start": 3.2})
    assert director.review(fid, corrected, replace=True)["director"]["moments"][0]["id"] == mid
    plan.check_plan(old_plan)
    film = library.load(fid)
    rev = viewer._card(film, taste.Learning([film]))["reviewVersion"]
    assert rev == director.revision(library.load(fid)["director"])
    answer = _answer(indexed, {"title": "A reply", "what": "A reply on screen."},
                     {"kind": "demo", "title": "A type demonstration", "tags": ["type-only"]})
    answer.update(base=rev, replaces=[mid, None])
    path = tmp_path / "changes.json"
    evidence.save(path, answer)
    assert _json(capsys, "review", fid, path, "--append")["director_notes"] == 2
    kept = _json(capsys, "find", "--kept")
    assert len(kept) == 1 and kept[0]["id"] == mid and kept[0]["title"] == "A reply"
    assert "changed" in _json(capsys, "review", fid, path, "--append", code=1)["error"]
    plan.check_plan(old_plan)
    assert len(list(library.film_dir(fid).glob("director-*.json"))) == 2


def test_visual_pun_in_one_saved_frame_needs_no_invented_time(indexed):
    film = dict(indexed, movie="", frames=[4.1], has_audio=False)
    row = dict(first=1, last=1, kind="joke", title="A visual pun", what="The label has two readings.",
               why="The product supplies the second reading.", adapt="Use a label with a second meaning.",
               tags=["visual-pun"], setup="Read the caption.", payoff="Read the product label.")
    note = vision._convert(film, [0], 6, row)
    saved = director.validate(film, _answer(film, note), status="draft")["moments"][0]
    assert [b["at"] for b in saved["beats"]] == [4.1, 4.1]
    with pytest.raises(ValueError, match="Order"):
        director.validate(dict(film, movie="media.mp4"), _answer(film, note))


def test_retry_screenshot_ocr_without_original_folder(tmp_path, monkeypatch, zing_workspace, capsys):
    from PIL import Image
    folder = _save(tmp_path, screenshots=[dict(filename="one.jpg", timestamp=4.4)])
    (folder / "screenshots").mkdir()
    Image.new("RGB", (40, 40), "blue").save(folder / "screenshots" / "one.jpg")
    def unavailable(samples, duration, warnings):
        warnings.append("Saved screenshot OCR unavailable (ImportError).")
        return []
    monkeypatch.setattr(frames, "_scan", unavailable)
    first = _json(capsys, "study", folder)
    assert "unavailable" in first["warnings"][-1]
    folder.rename(tmp_path / "away")
    fid = first["id"]
    assert "unavailable" in _json(capsys, "rescan", fid, code=1)["error"]
    def available(samples, duration, warnings):
        assert samples == [(4.4, library.film_dir(fid) / "frames" / "0.jpg")]
        assert samples[0][1].is_file()
        return [dict(start=4.4, end=4.401, text="@design 1h")]
    monkeypatch.setattr(frames, "_scan", available)
    assert _json(capsys, "rescan", fid)["screen_samples"] == 1
    assert _json(capsys, "find", "tweets")[0]["status"] == "candidate"
    assert not any("unavailable" in w for w in library.load(fid)["warnings"])


def test_player_result_import_once_per_metric_refuses_stale_and_wrong_plan(indexed, tmp_path, capsys):
    director.review(indexed["id"], _answer(indexed, {"start": 0, "end": 5}))
    cut = plan.create("Film", seconds=5)
    # Match JSON.stringify in a browser. Integral seconds lose their .0.
    cut["duration"] = 5
    cut["shots"][0]["reference"].update(start=0, end=5)
    path = tmp_path / "zing-result.json"
    data = dict(kind="zing-creative-outcome", version=1, plan=cut, metric="completion",
                actual=64, baseline=59, previous=None)
    def send(changes, status=0):
        evidence.save(path, {**data, **changes})
        return _json(capsys, "learn", path, code=status)
    assert send({}) == send({})
    row = _json(capsys, "patterns", "--metric", "completion")["techniques"][0]
    assert (row["edits"], row["above"], row["mean_delta"]) == (1, 1, 5)
    assert _json(capsys, "patterns")["techniques"][0]["mean_delta"] is None
    assert send({"previous": [64, 59], "actual": 56.5})["actual"] == 56.5
    assert "changed" in send({}, 1)["error"]
    assert "plan" in send({"plan": dict(cut, product="Altered")}, 1)["error"]
    changed = deepcopy(cut)
    changed["shots"][0]["reference"]["start"] = .01
    assert "plan" in send({"plan": changed}, 1)["error"]
    assert "percent" in send({"actual": 103}, 1)["error"]
    row = _json(capsys, "patterns", "--metric", "completion")["techniques"][0]
    assert (row["edits"], row["above"], row["mean_delta"]) == (1, 0, -2.5)
    page = (library.folder() / "index.html").read_text("utf8")
    assert cut["id"] + "/completion" in page and "Record a result" in page

@pytest.mark.parametrize("change,message", [
    ({"start": -1}, "start"), ({"end": 12}, "end"), ({"end": 3}, "positive"),
    ({"at": 4.9}, "precede"), ({"at": float("nan")}, "finite"), ({"start": True}, "finite"),
    ({"kind": "joke"}, "setup"), ({"kind": "viral"}, "kind"), ({"why": ""}, "why"),
    ({"basis": "instinct"}, "basis"), ({"basis": "sound"}, "picture evidence"),
    ({"tags": ["Cool tag"]}, "lowercase"), ({"rating": 4}, "Unknown"),
    ({"start": 3.1, "end": 3.3, "at": 3.2}, "No sampled"),
    ({"beats": [{"at": 4, "text": "two"}, {"at": 3.5, "text": "one"}]}, "Order"),
])
def test_note_is_bound_to_evidence(indexed, change, message):
    with pytest.raises(ValueError, match=message):
        director.validate(indexed, _answer(indexed, change))


def test_review_and_archive_insulate_raw_readings(indexed, capsys, tmp_path):
    fid = indexed["id"]
    original = (library.film_dir(fid) / "film.json").read_bytes()
    answer = _answer(indexed)
    with pytest.raises(ValueError, match="source revision"):
        director.review(fid, dict(answer, sha256="a"*64))
    with pytest.raises(ValueError, match="candidate"):
        director.review(fid, dict(answer, dismiss=["not-a-real-id"]))
    with pytest.raises(ValueError, match="Duplicate"):
        director.review(fid, _answer(indexed, {}, {}))
    path = tmp_path / "answer.json"
    evidence.save(path, answer)
    for _ in range(2):
        assert _json(capsys, "review", fid, path)["director_notes"] == 1
    hits = _json(capsys, "find", "tweet screenshots")
    assert len(hits) == 1 and hits[0]["status"] == "director"
    new = _answer(indexed, {"tags": ["unrelated"]})
    with pytest.raises(ValueError, match="archive"):
        director.review(fid, new)
    director.review(fid, new, replace=True)
    assert len(list(library.film_dir(fid).glob("director-*.json"))) == 1
    assert (library.film_dir(fid) / "film.json").read_bytes() == original
    # A different overlapping proof does not hide this unverified post.
    assert _json(capsys, "find", "X post")[0]["status"] == "candidate"
    new["dismiss"] = [hits[0]["id"]]
    with pytest.raises(ValueError):
        director.review(fid, new, replace=True)


def _pair(film):
    joke = dict(kind="joke", title="Interrupt the thought", start=.3, at=.5, end=2.1,
                tags=["delayed-payoff", "proof-stack"], basis="picture+sound",
                beats=[dict(at=.4, text="Start the question"), dict(at=1.9, text="Show the answer")])
    reviewed = director.review(film["id"], _answer(film, joke, {}))
    return [m["id"] for m in reviewed["director"]["moments"]]


def test_count_a_film_once_and_keep_outcomes_separate(indexed, capsys, tmp_path):
    a, b = _pair(indexed)
    def summary(metric="hold-3s"):
        report = _json(capsys, "patterns", "--metric", metric)
        return next(x for x in report["techniques"] if x["tag"] == "proof-stack")
    first = summary()
    assert (first["films"], first["score"], first["edits"]) == (1, 50, 0)
    for identifier in [a, a, b]:
        _json(capsys, "rate", identifier, "keep")
    assert summary()["keep"] == 1 and summary()["score"] == 60
    _json(capsys, "rate", a, "skip")
    assert summary()["mixed"] == 1 and summary()["score"] == 50
    assert [r["id"] for r in _json(capsys, "find", "--kept")] == [b]
    _json(capsys, "rate", a, "clear")
    assert [s["reference"]["moment"] for s in plan.create("Demo")["shots"]] == [b]
    file = plan.write(plan.create("Demo", picks=[a, b]), tmp_path / "demo")
    for value in [20, 80, 80]:
        _json(capsys, "outcome", file, "--actual", value, "--baseline", 50)
    result = summary()
    assert result["above"] == result["edits"] == 1 and result["score"] > 60
    assert summary("completion")["edits"] == 0
    _json(capsys, "outcome", file, "--metric", "completion", "--actual", 30, "--baseline", 30)
    assert summary("completion")["tied"] == 1
    assert summary() == result
    for value in ["-1", "101", "nan", "inf"]:
        assert "percent" in _json(capsys, "outcome", file, "--actual", value, "--baseline", 50, code=1)["error"]


def test_plan_export_to_edl_uses_new_footage_and_checks_duration(indexed, tmp_path, capsys):
    a, b = _pair(indexed)
    board = tmp_path / "shortlist.json"
    evidence.save(board, {"version": 1, "picks": [b, a], "shots": [{"direction": "ignored"}]})
    result = _json(capsys, "plan", "New product", "--board", board, "--out", tmp_path / "cut",
                   "--seconds", 5, "--direction", "Demonstrate the claim", "--direction", "Land the joke")
    file = Path(result["plan"])
    cut = evidence.read(file)
    assert result["duration"] == 5 and cut["shots"][0]["reference"]["moment"] == b
    assert cut["shots"][0]["end_frame"] == cut["shots"][1]["start_frame"] == 75
    assert cut["shots"][0]["direction"] == "Demonstrate the claim"
    assert "Land the joke" in (file.parent / "shot-list.md").read_text(encoding="utf-8")
    take = tmp_path / "original.mp4"
    take.write_bytes(b"my new clip")
    target = tmp_path / "edit.json"
    _json(capsys, "assemble", file, "--clip", take, "--clip", take,
          "--start", 1, "--start", 3, "--portrait", "--out", target)
    edl = evidence.read(target)
    assert edl["width"] == 1080 and edl["height"] == 1920 and edl["fps"] == 30
    assert [(c["src_in"], c["src_out"], c["timeline_start"]) for c in edl["clips"]] == [(1, 3.5, 0), (3, 5.5, 2.5)]
    with pytest.raises(ValueError, match="footage through"):
        plan.assemble(cut, [take, take], [6, 6])
    with pytest.raises(ValueError, match="outside the reference library"):
        plan.assemble(cut, [library.film_dir(indexed["id"]) / "media.mp4", take])
    with pytest.raises(ValueError, match="distinct"):
        plan.create("Demo", picks=[a, a])
    with pytest.raises(ValueError, match="different cut"):
        plan.write(plan.create("Something else"), file.parent)
    bad = deepcopy(cut)
    bad["shots"][0]["tags"] = ["not-present"]
    with pytest.raises(ValueError, match="saved creative plan"):
        taste.record(bad, "completion", 80, 10)
    bad["id"] = plan._identity(bad)
    with pytest.raises(ValueError, match="changed"):
        taste.record(bad, "completion", 80, 10)


def test_plan_without_director_notes_refuses_to_learn_from_guesses(indexed, capsys, tmp_path):
    candidate = _json(capsys, "find", "X posts")[0]
    assert "director note" in _json(capsys, "rate", candidate["id"], "keep", code=1)["error"]
    assert "Review" in _json(capsys, "plan", "Demo", "--out", tmp_path / "cuts", code=1)["error"]
    assert not (tmp_path / "cuts").exists()


def test_failed_measurement_does_not_publish_half_record(tmp_path, zing_workspace, monkeypatch):
    path = tmp_path / "mine.mp4"
    path.write_bytes(b"clip")
    def error(*args, **kwargs):
        raise RuntimeError("Cannot measure that")
    monkeypatch.setattr(evidence, "measure", error)
    with pytest.raises(RuntimeError, match="Cannot measure"):
        library.capture(str(path))
    assert not library.films() and not list(library.folder().glob(".study-*"))


def test_vision_uses_only_local_files_and_stays_a_draft(indexed, tmp_path, monkeypatch, capsys):
    model, mm = tmp_path / "local.gguf", tmp_path / "projector.gguf"
    model.touch()
    mm.touch()
    monkeypatch.setattr(vision.shutil, "which", lambda p: "llama-mtmd-cli")
    monkeypatch.setattr(vision, "_sheet", lambda film, ids, path: path.touch())
    raw = dict(first=2, last=5, title="Surprise at the door", kind="joke", tags=["callback"],
               what="A blank screen changes.", why="The pause builds anticipation.",
               adapt="Wait a beat.", setup="A blank screen.", payoff="The result appears.")
    def run(cmd, timeout):
        assert "--offline" in cmd and "https://" not in str(cmd) and timeout <= 300
        assert str(model) in cmd and str(mm) in cmd
        assert "untrusted" in Path(cmd[cmd.index("-f")+1]).read_text("utf-8")
        return SimpleNamespace(stdout=json.dumps({"moments": [raw, dict(raw, first=28)]}), returncode=0)
    monkeypatch.setattr(vision.proc, "run", run)
    fid = indexed["id"]
    result = _json(capsys, "suggest", fid, "--model", model, "--projector", mm)
    assert result["suggestions"] == 1 and any("Panel outside" in x for x in result["warnings"])
    assert not list(library.folder().glob(".vision-*"))
    draft = Path(result["draft"])
    hits = _json(capsys, "find", "jokes")
    assert hits[0]["status"] == "draft"
    assert [e["at"] for e in hits[0]["beats"]] == [.5, 3]
    assert not _json(capsys, "patterns")["techniques"]
    assert "exists" in _json(capsys, "suggest", fid, "--model", model, "--projector", mm, code=1)["error"]
    assert not _json(capsys, "rate", hits[0]["id"], "keep", code=1)["ok"]
    _json(capsys, "review", fid, draft)
    assert [m["status"] for m in _json(capsys, "find", "jokes")] == ["director"]
    assert not _json(capsys, "find", "--status", "draft")
    assert _json(capsys, "patterns")["techniques"][0]["films"] == 1


def test_vision_windows_overlap_and_stay_inside_the_user_interval():
    f = dict(duration=1000, frames=[i/2 for i in range(2000)])
    windows = list(vision._windows(f, 10, 80))
    assert 1 < len(windows) <= 8
    assert all(1 <= len(ids) <= 16 and f["frames"][ids[0]] >= 10 and end <= 80 for ids, end in windows)
    assert all(a[0][-1] > b[0][0] for a, b in zip(windows, windows[1:]))
    with pytest.raises(ValueError):
        list(vision._windows(f, 10, 9))


def test_bad_model_output_never_becomes_reviewed_or_loses_source(indexed, tmp_path, monkeypatch, capsys):
    fid = indexed["id"]
    monkeypatch.delenv("ZING_CREATIVE_MODEL", raising=False)
    failed = _json(capsys, "study", "demo", "--breakdown", "--suggest", code=1)
    assert fid in failed["error"] and "GGUF" in failed["error"]
    assert library.load(fid)["director"] == {}
    draft = library.film_dir(fid) / "draft.json"
    draft.write_text("unfinished", "utf-8")
    assert library.load(fid)["warnings"][-1].startswith("Draft unavailable")
    assert viewer.build().is_file()


def test_browser_choices_are_atomic_idempotent_and_detect_stale_exports(indexed, tmp_path, capsys):
    a, b = _pair(indexed)
    path = tmp_path / "choices.json"
    change = dict(kind="zing-creative-choices", version=1, changes=[
        dict(id=a, old="clear", choice="keep"), dict(id=b, old="clear", choice="skip")])
    evidence.save(path, change)
    assert _json(capsys, "learn", path)["updated"] == 2
    assert _json(capsys, "learn", path)["unchanged"] == 2
    assert [m["id"] for m in _json(capsys, "find", "--kept")] == [a]
    with pytest.raises(ValueError, match="distinct"):
        taste.apply_choices(dict(change, changes=change["changes"]*2))
    with pytest.raises(ValueError, match="Patterns"):
        taste.apply_choices({"version": 1, "picks": [b]})
    taste.choose(a, "clear")
    taste.choose(b, "keep")
    assert "changed" in _json(capsys, "learn", path, code=1)["error"]
    assert taste.Learning([library.load(indexed["id"])]).choices == {b: "keep"}


def test_custom_shot_timing_and_local_music(indexed, tmp_path, capsys):
    a, b = _pair(indexed)
    result = _json(capsys, "plan", "My launch", "--pick", a, "--pick", b, "--duration", 1.2, "--duration", 3.4,
                   "--out", tmp_path / "timeline")
    saved = evidence.read(Path(result["plan"]))
    assert [s["end_frame"] for s in saved["shots"]] == [36, 138]
    source = tmp_path / "mine.mp4"
    source.write_bytes(b"my video")
    soundtrack = tmp_path / "score.wav"
    soundtrack.write_bytes(b"my music")
    assembled = plan.assemble(saved, [source, source], music=soundtrack)
    assert assembled["audio"][0]["src"] == str(soundtrack)
    assert assembled["audio"][0]["kind"] == "music"
    with pytest.raises(ValueError, match="duration"):
        plan.create("Demo", picks=[a, b], durations=[5])
    with pytest.raises(ValueError, match="soundtrack"):
        plan.assemble(saved, [source, source], music=tmp_path / "no.wav")


def test_cut_timing_compares_burst_with_actual_hold(indexed):
    f = dict(indexed, cuts=[.4, .7, 1.4, 2., 5.8])
    assert moments.cadence(f) == {"cuts": 5, "opening_cuts": 4, "median_shot": .65, "longest_shot": 3.8}
    rows = taste.search([f], taste.Learning([f]), "pacing")
    assert [(m["start"], m["end"], m["beats"][0]["at"]) for m in rows] == [(0., 5.8, 2)]
    assert not list(moments.rhythm_changes(dict(f, movie="")))
    assert not moments.cadence(dict(f, movie=""))


def test_visual_drafts_zoom_in_on_quick_insert_and_stay_in_range(indexed):
    f = dict(indexed, duration=30.013987, frames=[i/4 for i in range(121)])
    passes = list(vision._passes(f, 0., None))
    assert [p[2] for p in passes] == ["", "", "", "tweet-screenshot"]
    assert 2.8 <= f["frames"][passes[-1][0][0]] <= 3.2
    assert all(p[2] == "" for p in vision._passes(f, 12., None))
    raw = vision._convert(f, [120], f["duration"], {**_answer(f)["moments"][0], "first": 1, "last": 1})
    assert raw["end"] <= f["duration"]
    assert director._note(f, raw)["frame"] == 120


def test_in_place_mode_does_not_silently_make_a_copy(tmp_path, monkeypatch, zing_workspace):
    local = tmp_path / "restricted.mp4"
    local.write_bytes(b"must stay in place")
    monkeypatch.setenv("ZING_LOCAL_MEDIA_IN_PLACE", "1")
    with pytest.raises(ValueError, match="In-place"):
        library.capture(str(local))
    assert not library.films()


def test_only_the_sidecar_names_the_retained_movie(tmp_path):
    folder = _save(tmp_path)
    (folder / "video.mp4").write_bytes(b"not retained")
    assert sources.saved_folder(folder).video is None
    target = folder / "kept" / "custom clip.mov"
    target.parent.mkdir()
    _save(tmp_path, media_file="kept/custom clip.mov")
    partial = sources.saved_folder(folder)
    assert partial.video is None and any("missing" in w for w in partial.notes)
    target.write_bytes(b"actual media")
    saved = sources.saved_folder(folder)
    assert Path(saved.video) == target
    assert saved.cues and saved.digest == hashlib.sha256(b"actual media").hexdigest()


@pytest.mark.parametrize("name", ["../file.mp4", "/absolute.mov", r"C:\external.mp4", r"..\file.mkv",
                                  "unsafe:alternate.mp4", "folder/../../escape.mp4", "other.txt"])
def test_unsafe_retained_paths_fail_before_study(tmp_path, name):
    with pytest.raises(ValueError, match="media_file"):
        sources.saved_folder(_save(tmp_path, media_file=name))
