"""Original pitches, staging, continuous takes and the boundary between sound and credit."""

from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from myzing import storage
from myzing.creative import brainstorm, director, evidence, library, plan, prepare, sound, storyboard, taste
from myzing.factory import tools
from test_creative import _answer, _json, _save, indexed  # noqa: F401
from test_factory_brand_kit import browser_tools  # noqa: F401


def spec(indexed, style="sketch"):
    return dict(kind="zing-brainstorm", version=1, films=[indexed["id"]], topic="A team meeting about screen sharing",
                format=style, resources="One laptop and a coffee mug")


def answers():
    pitches = {}
    for key, ending in zip(brainstorm.ANGLES, ("They forgot the call", "Try again later", "Where did it go")):
        pitches[key] = dict(final_picture=ending, title=ending, beats=[
            dict(action=f"{ending} {i}. Raise a mug." if i == 1 else f"{ending} {i}. Check the laptop.",
                 line=ending, sound="Click", exit="On the click", seconds=1, source=1, pose="call")
            for i in range(4)])
    return pitches


def draft(indexed, *, checked=False):
    if checked:
        director.review(indexed["id"], _answer(indexed))
    request, _, _, anchors = brainstorm.brief(spec(indexed))
    return brainstorm._boards(request, anchors, answers())[0]


def test_three_ideas_are_editable_and_link_only_to_checked_moments(indexed, capsys, tmp_path):
    director.review(indexed["id"], _answer(indexed))
    req = tmp_path / "from-browser.json"
    evidence.save(req, spec(indexed))
    packet = _json(capsys, "brainstorm", "--brief", req, "--packet-only", "--out", tmp_path / "prompt")
    info = evidence.read(Path(packet["file"]))
    assert info["brief"] == spec(indexed)
    assert "Show a user's post" in info["instructions"] and len(info["anchors"]) == 1
    body = answers()
    body["wildcard"]["title"] = "Real </script><script>bad()</script>"
    reply = tmp_path / "drafts.json"
    evidence.save(reply, body)
    saved = _json(capsys, "brainstorm", "--brief", packet["file"], "--answer", reply, "--out", tmp_path / "try")
    html = Path(saved["ideas"]).read_text("utf-8")
    assert "bad()" in html and "<script>bad()" not in html and "Direct this idea" in html
    assert len(saved["boards"]) == 3
    example = evidence.read(Path(saved["boards"][0]))
    assert [s["continuous"] for s in example["shots"]] == [False, True, True, True]
    assert [s["pose"] for s in example["shots"]] == ["meeting", "mug", "meeting", "meeting"]
    assert all(s["pick"] == info["anchors"][0] for s in example["shots"])
    assert example["shots"][0]["text"] and not example["shots"][1]["text"]
    assert example["shots"][0]["frames"] >= 30
    info["anchors"] = ["0" * 12]
    evidence.save(Path(packet["file"]), info)
    failure = _json(capsys, "brainstorm", "--brief", packet["file"], "--answer", reply, "--out", tmp_path/"stale", code=1)
    assert "references changed" in failure["error"]
    assert not (tmp_path/"stale").exists()


def test_switching_pitches_keeps_separate_edits_and_takes_after_reload(indexed, tmp_path, browser_tools):
    request, films, _, anchors = brainstorm.brief(spec(indexed))
    boards = brainstorm._boards(request, anchors, answers())
    html = storyboard.render(storyboard.records(films), initial=boards[0], pitches=boards)
    page = tmp_path / "ideas.html"
    page.write_text(html, encoding="utf-8")
    script = tmp_path / "switch.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  const page=await browser.newPage({offline:true,viewport:{width:390,height:810}});
  page.setDefaultTimeout(5000);
  const choose=async n=>{
   if(!await page.isVisible('#ideas'))await page.click('#pitch');
   await page.getByRole('button',{name:'Direct this idea'}).nth(n).click();
   assert.equal(await page.isVisible('#ideas'),false);
  };
  await page.goto(process.argv[2]);
  await choose(1);await page.click('#next');await page.click('#edit');
  await page.fill('#editForm [name=line]','My own line');
  await page.click('#editForm button[type=submit]');await page.click('#mark');
  await choose(2);assert.match(await page.textContent('#stats'),/0 of 1/);
  await page.click('#mark');await page.reload();await choose(1);
  assert.match(await page.textContent('#stats'),/1 of 1/);
  assert.match(await page.textContent('#directions'),/My own line/);
  await page.click('#project');page.once('dialog',d=>d.accept());await page.click('#resetBoard');
  assert.equal(await page.textContent('#boardTitle'),process.argv[3]);
  assert.match(await page.textContent('#stats'),/0 of 1/);
  await choose(2);assert.match(await page.textContent('#stats'),/1 of 1/);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    run = tools.run(node, script, page.as_uri(), boards[1]["product"], cwd=sidecar,
                    env=tools.sidecar_env(tmp_path / "browser"), capture_output=True,
                    text=True, encoding="utf-8", timeout=35)
    assert run.returncode == 0, run.stderr


def test_local_pitches_retry_a_near_identical_final_line(indexed, monkeypatch, tmp_path):
    model = tmp_path / "writer.gguf"
    model.write_bytes(b"fake")
    monkeypatch.delenv("ZING_CREATIVE_PROJECTOR", raising=False)
    monkeypatch.setattr(brainstorm.shutil, "which", lambda x: "test-cli")
    a, b, c = answers().values()
    a["beats"][-1]["line"] = "Can everyone see the screen?"
    repeated = deepcopy(b)
    repeated["beats"][-1]["line"] = "Can everybody see the screen!"
    queue = iter([a, repeated, b, c])
    requests = []
    def run(cmd, **opts):
        assert "--offline" in cmd and "--image" not in cmd
        requests.append(Path(cmd[cmd.index("-f")+1]).read_text("utf-8"))
        return SimpleNamespace(returncode=0, stdout=json.dumps(next(queue))+"\n[end of text]\n")
    monkeypatch.setattr(brainstorm.proc, "run", run)
    boards = brainstorm.generate(spec(indexed), model=model)
    assert len(boards) == 3 and len(requests) == 4
    assert "Can everyone see the screen?" in requests[1]
    assert "Can everybody see the screen!" in requests[2]
    assert not list(library.folder().glob(".ideas-*"))


def test_transcript_only_is_prompt_context_never_a_learned_label(zing_workspace, tmp_path):
    film, _ = library.capture(str(_save(tmp_path)))
    request, _, rows, anchors = brainstorm.brief(spec(film))
    assert not rows[0]["visible"] and not rows[0]["possible_audio"]
    assert rows[0]["spoken"] == [[5, "a specific phrase"]]
    assert anchors == [film["id"]]
    board = brainstorm._boards(request, anchors, answers())[0]
    data = storyboard.make_plan(board)
    plan.check_plan(data)
    assert all(not x["tags"] and not x["reference"]["moment"] for x in data["shots"])
    assert not taste.record(data, "completion", 75, 50)["tags"]
    assert not taste.Learning(library.films()).report()["techniques"]


def test_multi_film_panels_keep_numbering_and_checked_frames_with_transcript_first(indexed):
    first = dict(id="2"*16, mode="transcript", frames=[], director={})
    director.review(indexed["id"], _answer(indexed))
    film = library.load(indexed["id"])
    note = film["director"]["moments"][0]
    other = dict(film, id="1"*16, frames=list(range(30)), director={})
    panels = brainstorm._pictures([first, film, other], [first["id"], note["id"], other["id"]])
    assert len(panels) == 12
    assert [name for _, _, name in panels] == ["F2"]*6 + ["F3"]*6
    assert (film, note["frame"], "F2") in panels
    assert len({(f["id"], index) for f, index, _ in panels}) == 12
    assert not brainstorm._pictures([first], [])


def test_local_stage_directions_separate_actor_actions_from_model_fields():
    story = answers()["observation"]
    story["beats"][0]["action"] = "Raise the mug. Sound: tap. Pose: mug. Source: 2."
    story["beats"][1].update(action="React", exit="Lower your cheek to the desk.")
    rows = brainstorm._stage(story)["beats"]
    assert rows[0]["action"] == "Raise the mug." and rows[0]["sound"] == "Click"
    assert rows[1]["action"] == "Lower your cheek to the desk." and rows[1]["exit"] == ""
    rows[2]["action"] = "Stand"
    with pytest.raises(ValueError, match="movement"):
        brainstorm._stage(story)


@pytest.mark.parametrize("pose", ["focus", "peek", "reply", "record"])
def test_phone_sketch_retains_the_actual_staging(indexed, pose):
    board = answers()
    board["observation"]["beats"][0].update(pose=pose, action="Look at the message.")
    request = spec(indexed) | {"resources": "A phone, a pen and a laptop"}
    assert brainstorm._boards(request, [indexed["id"]], board)[0]["shots"][0]["pose"] == pose


def test_pitch_uses_kept_notes_and_excludes_skips_without_losing_credits(indexed):
    director.review(indexed["id"], _answer(indexed, {}, {"title": "Read the room", "tags": ["reaction"]}))
    first, second = library.load(indexed["id"])["director"]["moments"]
    taste.choose(first["id"], "keep")
    taste.choose(second["id"], "skip")
    _, _, rows, anchors = brainstorm.brief(spec(indexed))
    assert anchors == [first["id"]]
    assert rows[0]["examples"][0]["priority"] == "kept"
    assert second["title"] not in str(rows)
    taste.choose(first["id"], "skip")
    assert brainstorm.brief(spec(indexed))[-1] == [indexed["id"]]
    taste.choose(second["id"], "clear")
    assert brainstorm.brief(spec(indexed))[-1] == [second["id"]]


def test_changed_instruction_with_same_moment_ids_rejects_old_brief(indexed, capsys, tmp_path):
    director.review(indexed["id"], _answer(indexed))
    packet = _json(capsys, "brainstorm", indexed["id"], "--topic", "One sketch",
                   "--packet-only", "--out", tmp_path / "brief")
    before = evidence.read(Path(packet["file"]))
    taste.choose(before["anchors"][0], "keep")
    assert before["anchors"] == brainstorm.brief(before["brief"])[3]
    evidence.save(tmp_path / "answer.json", answers())
    result = _json(capsys, "brainstorm", "--brief", packet["file"], "--answer", tmp_path / "answer.json",
                   "--out", tmp_path / "old", code=1)
    assert "references changed" in result["error"]


@pytest.mark.parametrize("change", [dict(films=[]), dict(films=["a"*16]*2), dict(topic=""), dict(resources="x"*241),
                                    dict(format="trend"), dict(films=["../local"]), dict(films=["b"*16]*4)])
def test_invalid_model_requests_do_not_touch_the_model(indexed, change):
    with pytest.raises(ValueError):
        brainstorm.generate(spec(indexed) | change)


def test_pitch_rejects_unknown_evidence_pose_or_repeated_end(indexed):
    s = spec(indexed)
    for patch in (dict(source=3), dict(pose="anything"), dict(seconds=True), dict(seconds=100), dict(action="")):
        result = answers()
        result["observation"]["beats"][0].update(patch)
        with pytest.raises(ValueError):
            brainstorm._boards(s, [indexed["id"]], result)
    repeated = answers()
    repeated["reversal"]["beats"][-1]["line"] = "They forgot the call"
    with pytest.raises(ValueError, match="repeated"):
        brainstorm._boards(s, [indexed["id"]], repeated)


@pytest.mark.parametrize("patch", [dict(continuous=True), dict(flip=None), dict(pose="unknown"),
                                   dict(frames=3.5), dict(frames=2), dict(frames=18000), dict(pick="f"*16),
                                   dict(camera=""), dict(action="x"*601)])
def test_directed_plan_rejects_unknown_reference_or_broken_timing(indexed, patch):
    shot = draft(indexed)
    shot["shots"][0].update(patch)
    with pytest.raises(ValueError):
        storyboard.make_plan(shot)


def test_shot_list_and_assembly_share_one_take_for_several_beats(indexed, tmp_path, capsys):
    board = draft(indexed, checked=True)
    board["shots"][2]["continuous"] = False
    board["shots"][0]["action"] = "Pick up a cup </script>."
    source = tmp_path / "board.json"
    evidence.save(source, board)
    dest = tmp_path / "cut"
    result = _json(capsys, "plan", "The call", "--board", source, "--out", dest)
    assert result["takes"] == 2 and result["shots"] == 4
    html = Path(result["storyboard"]).read_text("utf-8")
    assert "Pick up a cup" in html and "Pick up a cup </script>" not in html
    assert str(tmp_path) not in html and "media.mp4" not in html
    notes = (dest / "shot-list.md").read_text("utf-8")
    assert notes.count("Keep rolling") == 2 and "02.mp4" in notes
    takes = tmp_path / "camera"
    takes.mkdir()
    (takes / "02.mov").write_bytes(b"take two")
    with pytest.raises(ValueError, match="01.mp4"):
        storyboard.numbered(takes, 2)
    (takes / "01.mp4").write_bytes(b"take one")
    edl = tmp_path / "edit.json"
    wrong = _json(capsys, "assemble", result["plan"], "--takes", takes, "--out", edl, code=1)
    assert "Check the order" in wrong["error"] and not edl.exists()
    _json(capsys, "assemble", result["plan"], "--clip", takes / "01.mp4", "--clip", takes / "02.mov",
          "--out", edl)
    edit = evidence.read(edl)
    assert [Path(c["src"]).name for c in edit["clips"]] == ["01.mp4", "02.mov"]
    assert edit["width"] == 1080 and edit["height"] == 1920
    assert edit["clips"][1]["timeline_start"] == edit["clips"][0]["src_out"]
    assert not edit["audio"]
    (takes / "01.mkv").write_bytes(b"ambiguous")
    with pytest.raises(ValueError, match="exactly one"):
        storyboard.numbered(takes, 2)
    result = _json(capsys, "plan", "Changed", "--board", source, "--seconds", 9, "--out", dest, code=1)
    assert "Edit directions" in result["error"]


def test_crew_can_prepare_and_assemble_without_the_private_library(indexed, tmp_path, capsys):
    data = storyboard.make_plan(draft(indexed, checked=True))
    # Keep the plan only. The crew has no saved films, library credentials or notes.
    shoot = tmp_path / "crew"
    takes = shoot / "Takes"
    takes.mkdir(parents=True)
    (takes / "01.mp4").write_bytes(b"crew footage")
    evidence.save(shoot / "plan.json", data)
    with storage.use_workspace(tmp_path / "fresh"):
        result = _json(capsys, "prepare", shoot / "plan.json")
        assert result["ready_to_assemble"]
        _json(capsys, "assemble", shoot / "plan.json", "--takes", takes, "--out", shoot / "crew.json")
        assert len(evidence.read(shoot / "crew.json")["clips"]) == 1
        assert not library.folder().exists()
        with pytest.raises(ValueError, match="film.json"):
            taste.record(data, "completion", 74, 67)
        broken = deepcopy(data)
        broken["shots"][0]["reference"]["film"] = "../wrong"
        broken["id"] = plan._identity(broken)
        with pytest.raises(ValueError, match="Invalid reference"):
            prepare.inspect(broken, takes)
        with pytest.raises(ValueError, match="Invalid reference"):
            plan.assemble(broken, [takes / "01.mp4"])


@pytest.mark.parametrize("failure", ["render", "publish"])
def test_interrupted_pitch_exports_can_retry(tmp_path, monkeypatch, failure):
    from myzing.creative.actions import _publish_pitches
    dest = tmp_path / "ideas"
    pitches = [dict(title=title) for title in ("one", "two", "three")]
    save, move = storage._write_atomic, Path.rename

    def fail_save(path, data):
        if path.name == "ideas.html":
            raise OSError("out of space")
        return save(path, data)

    def fail_move(path, dst):
        if dst == dest / "idea-2.json":
            raise OSError("out of space")
        return move(path, dst)

    with monkeypatch.context() as patch:
        if failure == "render":
            patch.setattr(storage, "_write_atomic", fail_save)
        else:
            patch.setattr(Path, "rename", fail_move)
        with pytest.raises(OSError, match="out of space"):
            _publish_pitches(dest, pitches, "all pitches")
    assert not [p for p in dest.iterdir() if p.name != plan.EXPORT_LOCK]
    result = _publish_pitches(dest, pitches, "all pitches")
    assert Path(result["ideas"]).read_text() == "all pitches"
    assert [evidence.read(Path(name)) for name in result["boards"]] == pitches


def test_pitch_folder_cannot_mix_two_brainstorms(indexed, tmp_path, capsys, monkeypatch):
    request = tmp_path / "request.json"
    evidence.save(request, spec(indexed))
    dest = tmp_path / "out"
    with plan.claim(dest):
        error = _json(capsys, "brainstorm", "--brief", request, "--packet-only", "--out", dest, code=1)
        assert "saving here" in error["error"]
    assert not (dest / "brief.json").exists()
    reply = tmp_path / "answers.json"
    evidence.save(reply, answers())
    packet = _json(capsys, "brainstorm", "--brief", request, "--packet-only", "--out", dest)
    ideas = tmp_path / "ideas"
    original = storyboard.render

    def competing_save(*args, **kwargs):
        page = original(*args, **kwargs)
        ideas.mkdir()
        (ideas / "ideas.html").write_bytes(b"other completed pitches")
        return page

    monkeypatch.setattr(storyboard, "render", competing_save)
    error = _json(capsys, "brainstorm", "--brief", packet["file"], "--answer", reply, "--out", ideas, code=1)
    assert "empty folder" in error["error"]
    assert (ideas / "ideas.html").read_bytes() == b"other completed pitches"
    assert not list(ideas.glob("idea-*.json"))


def test_staged_plan_rechecks_even_if_id_recomputed(indexed):
    record = storyboard.make_plan(draft(indexed, checked=True))
    record["shots"][0]["staging"]["frames"] += 1
    record["id"] = plan._identity(record)
    with pytest.raises(ValueError, match="shooting directions"):
        plan.check_plan(record)


def test_sound_credit_preserves_post_not_download_key():
    value = sound.credit({"track": "  Two  bells ", "artist": "Singer", "extractor_key": "TikTok",
                          "music_id": "123456789", "upload_date": "20261214", "url": "https://cdn/?token=secret"})
    assert value == dict(title="Two bells", artist="Singer", published="2026-12-14",
                         url="https://www.tiktok.com/music/-123456789", source="metadata")
    assert sound.sound_link("https://www.instagram.com/reels/audio/123456/?token=z#share").endswith("/123456/")
    assert not sound.credit({"track": "https://cdn/private", "music_url": "https://elsewhere.test/song.mp3"})
    assert not sound.sound_link("https://www.tiktok.com:444/music/name-123")
    assert not sound.sound_link("https://www.instagram.com/username/12345")


def test_recent_sound_requires_same_platform_and_id_not_title_or_duplicate_creator():
    def post(name, who, when, url="https://www.tiktok.com/music/name-123456"):
        return dict(id=name, author=who, credit=dict(title="Same title", url=url, published=when))
    rows = [
        post("a", "@One", "2026-12-15"), post("b", "one", "2026-12-14"),
        post("c", "two", "2026-12-09", "https://tiktok.com/music/title-123456/"),
        post("d", "three", "2026-12-08"), post("e", "four", "2026-12-01"),
        post("f", "five", "2026-12-16"), post("g", "six", ""),
        post("h", "one", "2026-12-15", "https://instagram.com/reels/audio/123456/"),
        post("i", "seven", "2026-12-15", "https://tiktok.com/music/title-999999/"),
    ]
    result = sound.recent(rows, today=date(2026, 12, 15))
    assert result["b"] == result["c"] == {"week": 2, "previous": 1, "as_of": "2026-12-15"}
    assert result["h"]["week"] == result["i"]["week"] == 1
    assert not set("efg").intersection(result)


def test_audio_windows_merge_boundaries_and_keep_distinct_cues():
    scores = [[0.] * 521 for _ in range(6)]
    scores[0][132] = .55
    scores[0][485], scores[1][485], scores[4][485] = .26, .9, .4
    scores[5][13] = .95
    hits = sound._events(scores, 2.2)
    assert hits == [dict(label="Click", start=0, score=.9, at=.96, end=1.44),
                    dict(label="Click", start=1.92, score=.4, at=2.06, end=2.2)]


def test_sound_credit_survives_rescan_and_unsupported_credits_fail(indexed, monkeypatch):
    fid = indexed["id"]
    link = "https://instagram.com/reels/audio/123456/"
    sound.scan(fid, title="A quick riff", artist="Band", url=link)
    monkeypatch.setattr(sound, "detect", lambda *a: [dict(label="Guitar", start=.5, end=1.5, at=.9, score=.72)])
    data = sound.scan(fid, "local-model")
    assert data["credit"]["url"] == link
    f = library.load(fid)
    assert f["credit"]["source"] == "checked"
    matches = [m for m in library.entries(f) if m["title"] == "Possible guitar"]
    assert len(matches) == 1 and matches[0]["status"] == "candidate"
    with pytest.raises(ValueError, match="sound title"):
        sound.scan(fid, title="Title", url="https://example.com/music")
    assert library.load(fid)["credit"]["title"] == "A quick riff"


def test_detached_order_chooser_requires_a_real_permutation(zing_workspace, tmp_path, monkeypatch, browser_tools):
    from myzing.creative import examples
    info = examples.write("park", tmp_path / "shoot")
    camera = tmp_path / "camera"
    camera.mkdir()
    for i in range(1, 8):
        (camera / f"{i:02}.mp4").touch()
    monkeypatch.setattr(prepare, "_inspect", lambda path, label: dict(seconds=10, width=640, height=360, audio=True))
    report = prepare.inspect(evidence.read(Path(info["plan"])), camera, starts=[0, 2, 0, 0, 0, 0, 0])
    assert report["order_advice"] and not report["ready_to_assemble"]
    page = Path(prepare.write(report, tmp_path / "order.html"))
    script = tmp_path / "order.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  for(const [width,colorScheme] of [[320,"light"],[1280,"dark"]]){
   const page=await browser.newPage({offline:true,viewport:{width,height:800},colorScheme});
   page.setDefaultTimeout(3500);
   const errors=[];
   page.on('pageerror',e=>errors.push(e.message));
   await page.goto(process.argv[2]);
   const picks=page.locator('#pairs select'), confirm=page.locator('#confirm'), output=page.locator('#sequence');
   assert.equal(await picks.count(),7);
   assert(await confirm.isDisabled());
   assert(await picks.evaluateAll(els=>els.every(e=>e.value==="")));
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   for(let i=0;i<7;i++)await picks.nth(i).selectOption(String(i===0?2:i+1));
   assert(await confirm.isDisabled());
   assert.match(await page.innerText('#progress'),/twice/);
   await picks.nth(1).selectOption("1");
   assert(await confirm.isEnabled());
   await confirm.press("Enter");
   assert.match(await output.inputValue(),/^--order "[a-f0-9]{24}:2,1,3,4,5,6,7" --start 2( --start 0){6}$/);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
   await picks.nth(3).selectOption("");
   assert(await output.isHidden());
   assert.equal(await output.inputValue(),"");
   assert(await confirm.isDisabled());
   await page.evaluate(()=>{report.takes[0].required=5;report.takes[1].start=6});
   await picks.nth(3).selectOption("4");
   assert(await confirm.isDisabled());
   assert.match(await page.innerText('#progress'),/too short for shot 01/);
   assert.deepEqual(errors,[]);
   await page.close();
  }
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    result = tools.run(node, script, page.as_uri(), cwd=sidecar, env=tools.sidecar_env(tmp_path / "browser"),
                       capture_output=True, text=True, encoding="utf-8", timeout=35)
    assert result.returncode == 0, result.stderr
