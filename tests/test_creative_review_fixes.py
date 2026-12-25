"""Each case here broke in an independent review. Keep the real failure, not the helper that fixed it."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from myzing import mcp_server as mcp, uoink_bridge
from myzing.creative import (brainstorm, director, direction, evidence, examples, focus, frames, handoff, library, live,
                             plan, shoot, sound, sources, storyboard)
from myzing.schemas import AudioLayout, Breakdown, Shot, VideoMeta
from myzing.factory import tools
from test_creative import _answer, indexed  # noqa: F401
from test_creative_directing import answers, spec
from test_creative_focus import DETAILS, REF, choices, peer  # noqa: F401
from test_factory_brand_kit import browser_tools  # noqa: F401

PAGES = Path(library.__file__).parents[1] / "_data" / "creative"
LINK = "https://www.instagram.com/reels/audio/123456/"


def movie(monkeypatch, tmp_path, *, duration=45, name="kept.mp4"):
    """A kept Uoink movie whose measured clock is known."""
    media = tmp_path / name
    media.write_bytes(b"reference movie")
    digest = hashlib.sha256(media.read_bytes()).hexdigest()
    seen = Breakdown(meta=VideoMeta("", "x", title="sample", duration=duration, media_path="media.mp4"),
                     shots=[Shot(0, 0, duration)], audio=AudioLayout(), provenance={"source_sha256": digest})
    monkeypatch.setattr(handoff, "_kept_media", lambda ref: (media, {"media": {"sha256": digest}}))
    monkeypatch.setattr(evidence, "measure", lambda *a, **k: (seen, media, []))
    monkeypatch.setattr(frames, "collect", lambda *a: ([], []))
    monkeypatch.setattr(plan.probe, "probe_file", lambda p: plan.probe.parse_probe(
        {"streams": [dict(codec_type="video", duration="60", width=500, height=500)]}))
    return media


def run_node(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    done = subprocess.run([node], input=script, text=True, encoding="utf-8", capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def between(name, start, end):
    page = (PAGES / name).read_text("utf-8")
    first = page.index(start)
    return page[first:page.index(end, first)]


def test_a_stale_board_window_never_replaces_newer_work():
    code = between("storyboard.html", "let stored=null", "function download(")
    out = run_node("""
const vm=require('vm'),store=new Map(),code=%s;
function tab(){
 const notes={},at=k=>notes[k]=notes[k]||{};
 const ctx=vm.createContext({project:{shots:[{action:'Old'},{action:'End'}]},filmed:new Set(),active:0,picked:null,
  drafts:[],pitches:[],choices:[],saved:true,storageKey:'same',clone:v=>JSON.parse(JSON.stringify(v)),
  localStorage:{getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,v)},$:at});
 vm.runInContext(code+';stored=localStorage.getItem(storageKey)',ctx);
 return {ctx,save:()=>vm.runInContext('persist()',ctx),said:()=>notes.persistence.textContent,alert:()=>!notes.conflict.hidden};
}
const now=()=>JSON.parse(store.get('same')),a=tab();
a.save();
const b=tab();
b.ctx.active=1;b.save();a.ctx.active=0;a.save();          // moving between beats is not a conflict
const moved=a.said(),calm=a.alert();
a.ctx.project.shots[0].action='New';a.save();
b.ctx.active=0;b.save();
const kept=now().project.shots[0].action,warned=b.alert();
b.ctx.project.shots[0].action='Stale edit';b.save();b.save();
const still=now().project.shots[0].action;
a.ctx.project.shots[0].action='Newest';a.save();
const c=tab();c.ctx.project=now().project;c.ctx.project.shots[1].action='After reload';c.save();
console.log(JSON.stringify({moved,calm,kept,warned,still,newest:now().project.shots}));
""" % json.dumps(code))
    assert out["moved"].startswith("Saved in this browser.")
    assert out["kept"] == out["still"] == "New"
    assert out["warned"] and not out["calm"]
    assert [s["action"] for s in out["newest"]] == ["Newest", "After reload"]


def test_two_real_tabs_keep_the_newest_board_and_say_so(indexed, tmp_path, browser_tools):
    request, films, _, anchors = brainstorm.brief(spec(indexed))
    boards = brainstorm._boards(request, anchors, answers())
    page = tmp_path / "board.html"
    page.write_text(storyboard.render(storyboard.records(films), initial=boards[0]), encoding="utf-8")
    script = tmp_path / "tabs.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  const context=await browser.newContext({offline:true,viewport:{width:390,height:810}});
  const open=async()=>{const p=await context.newPage();p.setDefaultTimeout(5000);await p.goto(process.argv[2]);return p};
  const line=async(p,text)=>{
   await p.click('#edit');await p.fill('#editForm [name=line]',text);await p.click('#editForm button[type=submit]');
  };
  const a=await open(),b=await open();
  await line(a,'Newest line');
  await b.click('#next');
  assert.equal(await b.isVisible('#conflict'),true);
  assert.match(await b.textContent('#conflict'),/changed in another window/);
  await b.screenshot({path:process.argv[3]});
  await line(b,'Stale line');
  assert.equal(await a.isVisible('#conflict'),false);
  await a.reload();assert.match(await a.textContent('#directions'),/Newest line/);
  await b.reload();
  assert.equal(await b.isVisible('#conflict'),false);
  assert.match(await b.textContent('body'),/Newest line/);
  assert.doesNotMatch(await b.textContent('#directions'),/Stale line/);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    run = tools.run(node, script, page.as_uri(), tmp_path / "conflict.png", cwd=sidecar,
                    env=tools.sidecar_env(tmp_path / "browser"), capture_output=True, text=True, encoding="utf-8", timeout=35)
    assert run.returncode == 0, run.stderr


def test_two_library_windows_combine_votes_notes_and_picks():
    code = between("library.html", "function readSaved()", "try{adopt(readSaved())}")
    save = between("library.html", "  let theirs;", " }catch")
    out = run_node("""
const vm=require('vm'),store=new Map(),code=%s,save=%s;
function tab(){
 const films=[{id:'F',reviewVersion:''},{id:'G',reviewVersion:''}];
 const momentById=new Map(['a','b','c'].map(id=>[id,{id}]));
 const ctx=vm.createContext({films,momentById,authored:()=>true,storageKey:'b',reviewKey:'r',voteKey:'v',
  localStorage:{getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,v)},local:true,Map,Set});
 vm.runInContext('let board=[],checked={},pending=new Map();'+code+';adopt(readSaved());function go(){'+save+'}',ctx);
 return code=>vm.runInContext(code,ctx);
}
const a=tab(),b=tab();
a("board=['a','b'];pending.set('a',{id:'a',old:'clear',choice:'keep'});checked.F={notes:'mine',base:''};go()");
b("board=['c'];pending.set('b',{id:'b',old:'clear',choice:'skip'});checked.G={notes:'other',base:''};go()");
const both=tab()("JSON.stringify([board,[...pending.keys()].sort(),Object.keys(checked).sort()])");
a("board=board.filter(x=>x!=='a');pending.delete('a');go()");
const after=tab()("JSON.stringify([board,[...pending.keys()].sort(),Object.keys(checked).sort()])");
console.log(JSON.stringify([both,after].map(JSON.parse)));
""" % (json.dumps(code), json.dumps(save)))
    both, after = out
    assert sorted(both[0]) == ["a", "b", "c"] and both[1:] == [["a", "b"], ["F", "G"]]
    assert sorted(after[0]) == ["b", "c"] and after[1:] == [["b"], ["F", "G"]]


def test_a_moment_past_the_measured_movie_publishes_nothing(peer, monkeypatch, tmp_path):
    movie(monkeypatch, tmp_path)
    before = library.films()
    refused = mcp.h_creative_open_moment(uoink=REF, at=45)
    assert not refused["ok"]
    assert library.films() == before
    opened = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)
    assert opened["ok"] and [f["mode"] for f in library.films()] == ["video"]


def test_a_dialogue_link_means_one_line_and_ends_when_that_line_changes(peer, monkeypatch):
    details = dict(DETAILS, transcript=[dict(start=7, end=8, text="Wrong speaker."), dict(start=7, end=8, text="Right speaker.")])
    monkeypatch.setattr(handoff, "_details", lambda ref: details)
    fid = mcp.h_creative_open_moment(uoink=REF, at=7, until=8, line="Right speaker.")["focus"]["film"]
    found = mcp.h_creative_find("Right speaker", kind="dialogue")["moments"][0]
    assert mcp.h_creative_open_moment(film=fid, moment=found["id"])["focus"]["quote"] == "Right speaker."
    film = library.load(fid)
    film["speech"][1]["text"] = "Changed words."
    with pytest.raises(ValueError, match="isn't in the first film"):
        focus.describe(film, {"moment": found["id"]})


@pytest.mark.parametrize("words", [
    "Film the presenter speaking to camera in front of a desk.", "Cut to a talking head.",
    "The founder walks in holding a phone.", "She looks straight into the lens.", "Film someone at a desk.",
    "No voice, presenter speaks to camera.",
])
def test_screen_only_refuses_a_person_on_camera(words):
    idea = dict(treatment="", final_picture="", beats=[dict(action="Zoom in.", layout="", exit=""),
                                                       dict(action=words, layout="", exit="")])
    with pytest.raises(ValueError, match="screen only"):
        direction.check_screen_only(idea)


@pytest.mark.parametrize("words", [
    "No presenter. Fill the frame with the app.", "Never cut to a talking head.", "Open the camera roll.",
    "The cursor points to the camera icon.", "Record the host name field as it fills in.",
    "Turn the camera toggle on in the call window.", "Record the app while the actor list loads.",
])
def test_screen_only_keeps_interface_directions(words):
    direction.check_screen_only(dict(treatment=words, final_picture=words, beats=[dict(action=words, layout=words, exit=words)]))


def screen_pitches():
    body = choices()
    for pitch in body.values():
        for beat in pitch["beats"]:
            beat.update(pose="screen", layout="Fill the frame.", overlay="", line="", heading="Test")
    return body


def test_agent_pitch_cannot_put_a_presenter_in_a_screen_only_launch(peer, tmp_path):
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    ask = dict(films=[fid], format="launch", resources="screen only, app recordings", topic="A coffee break", at=7.2, until=8.5)
    brief = mcp.h_creative_brainstorm(**ask)
    answer = screen_pitches()
    answer["observation"]["beats"][0]["action"] = "Film the presenter speaking to camera in front of a desk."
    out = mcp.h_creative_brainstorm(**ask, revision=brief["revision"], answer=answer, out=str(tmp_path / "pitch"))
    assert not out["ok"] and "screen only" in json.dumps(out)


def test_checked_notes_never_become_dialogue_even_without_a_selected_moment(peer, tmp_path):
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    note = dict(kind="proof", basis="words", start=7.2, end=8.5, at=7.5, tags=["proof"],
                why="Hold the empty frame until the next line lands.", what="The speaker changes the subject without warning.")
    director.review(fid, _answer(library.load(fid), note))
    ask = dict(films=[fid], format="launch", resources="screen only, app recordings", topic="A coffee break")
    brief = mcp.h_creative_brainstorm(**ask)
    answer = screen_pitches()
    for pitch in answer.values():
        del pitch["turn"], pitch["treatment"]
        for beat in pitch["beats"]:
            del beat["heading"]
    answer["observation"]["beats"][0].update(line=note["why"], overlay=note["what"], action="Pan over the table.")
    out = mcp.h_creative_brainstorm(**ask, revision=brief["revision"], answer=answer, out=str(tmp_path / "second"))
    assert not out["ok"] and "directing note" in json.dumps(out)


def test_an_edited_board_cannot_speak_its_directing_note(indexed):
    director.review(indexed["id"], _answer(indexed))
    film = library.load(indexed["id"])
    card = focus.describe(film, {"moment": film["director"]["moments"][0]["id"]})
    board = examples.boards()["mugs"]
    board.update(focus=card, treatment="Let the mug interrupt.")
    for shot in board["shots"]:
        shot.update(pick=card["pick"], line="", text="")
    storyboard.make_plan(board)
    note = max((card["adapt"], card["why"], card["observation"]), key=lambda t: len(focus.words(t)))
    assert len(focus.words(note)) >= 5
    for field in ("line", "text"):
        edited = json.loads(json.dumps(board))
        edited["shots"][0][field] = note[:200]
        with pytest.raises(ValueError, match="directing note"):
            storyboard.make_plan(edited)


def test_every_note_on_a_board_stays_out_of_the_script(indexed):
    first = dict(start=1, at=1, end=2, title="First note")
    second = dict(start=5, at=6, end=7, title="Second note", adapt="Put the blue chair beside the door.")
    director.review(indexed["id"], _answer(indexed, first, second))
    notes = {m["title"]: m for m in library.load(indexed["id"])["director"]["moments"]}
    card = focus.describe(library.load(indexed["id"]), {"moment": notes["First note"]["id"]})
    board = examples.boards()["mugs"]
    for shot in board["shots"]:
        shot.update(pick=card["pick"], line="", text="")
    board["shots"][1]["pick"] = notes["Second note"]["id"]
    for focused in (True, False):
        if focused:
            board.update(focus=card, treatment="Let the mug interrupt.")
        else:
            del board["focus"], board["treatment"]
        storyboard.make_plan(board)
        for field in ("line", "text"):
            edited = json.loads(json.dumps(board))
            edited["shots"][1][field] = second["adapt"]
            with pytest.raises(ValueError, match="directing note"):
                storyboard.make_plan(edited)


def test_credit_that_arrives_later_is_kept_and_never_replaces_a_checked_one(peer, monkeypatch):
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    assert not library.load(fid).get("credit")
    def from_uoink(**row):
        monkeypatch.setattr(handoff, "_details", lambda ref: dict(DETAILS, **row))
        assert mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"] == fid
        return {k: library.load(fid)["credit"][k] for k in ("title", "artist", "url")}
    rain = dict(title="Rain", artist="Sky", url=LINK)
    assert from_uoink(track="Rain", artist="Sky", music_url=LINK) == rain
    sound.scan(fid, title="Checked title")
    assert from_uoink(track="Other", artist="Other")["title"] == "Checked title"


def test_sound_credit_survives_the_handoff_and_a_partial_update(peer, monkeypatch):
    monkeypatch.setattr(handoff, "_details", lambda ref: dict(DETAILS, track="Rain", artist="Sky", music_url=LINK))
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    credit = library.load(fid)["credit"]
    assert (credit["title"], credit["artist"], credit["url"]) == ("Rain", "Sky", LINK)
    sound.scan(fid, title="Rain")
    credit = library.load(fid)["credit"]
    assert (credit["title"], credit["artist"], credit["url"]) == ("Rain", "Sky", LINK)
    sound.scan(fid, title="Snow")                                   # another song never inherits an artist
    credit = library.load(fid)["credit"]
    assert (credit["title"], credit["artist"], credit["url"]) == ("Snow", "", "")


def test_a_credit_holding_the_helper_token_is_dropped(monkeypatch):
    monkeypatch.setenv("UOINK_TOKEN", "test-local-secret")
    assert handoff._credit(dict(track="Rain test-local-secret", artist="Sky")) == {}


def test_an_export_never_embeds_a_still_from_outside_the_library(indexed, tmp_path):
    film = library.load(indexed["id"])
    folder = library.film_dir(film["id"]) / "frames"
    folder.mkdir(exist_ok=True)
    (folder / "0.jpg").write_bytes(b"still")
    assert storyboard._picture(film, 0, True).startswith("data:image/jpeg")
    outside = tmp_path / "outside"
    folder.rename(outside)
    if os.name == "nt":
        from _winapi import CreateJunction
        CreateJunction(str(outside), str(folder))
    else:
        folder.symlink_to(outside, target_is_directory=True)
    assert (folder / "0.jpg").is_file()
    assert storyboard._picture(film, 0, True) == ""


@pytest.mark.parametrize("how", ["link", "copy"])
def test_a_reference_movie_under_another_name_is_not_your_footage(peer, monkeypatch, tmp_path, how):
    movie(monkeypatch, tmp_path)
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    kept = library.film_dir(fid) / "media.mp4"
    take, own = tmp_path / "01.mp4", tmp_path / "02.mp4"
    take.hardlink_to(kept) if how == "link" else shutil.copyfile(kept, take)
    own.write_bytes(b"my own recording")
    with pytest.raises(ValueError, match="outside the reference library"):
        plan.footage(take, "Take 1")
    plan.footage(own, "Take 1")


def test_the_browser_does_not_inherit_the_uoink_token(monkeypatch):
    monkeypatch.setenv("UOINK_TOKEN", "test-local-secret")
    seen = []

    def launch(address):
        seen.append(os.environ.get("UOINK_TOKEN"))
        raise OSError("no browser")

    monkeypatch.setattr(live.webbrowser, "open", launch)
    with pytest.raises(OSError):
        live._open("http://127.0.0.1:1/")
    assert seen == [None] and os.environ["UOINK_TOKEN"] == "test-local-secret"


def test_uoink_media_path_with_the_token_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("UOINK_TOKEN", "test-local-secret")
    media = tmp_path / "test-local-secret.mp4"
    media.write_bytes(b"movie")
    item = dict(path=str(media), sha256=hashlib.sha256(b"movie").hexdigest(), byte_length=5)
    monkeypatch.setattr(uoink_bridge, "resolve_kept_media",
                        lambda ref: dict(ok=True, data=dict(state="available", media=item)))
    monkeypatch.setattr(uoink_bridge, "item_metadata", lambda ref: {})
    with pytest.raises(ValueError, match="unsafe media path") as error:
        sources.resolve(REF)
    assert "test-local-secret" not in str(error.value)


def test_a_retry_after_a_crash_keeps_the_new_shoot_newest(peer, monkeypatch):
    card = focus.describe(library.load(mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]),
                          dict(start=7.2, end=8.5))
    board = examples.boards()["mugs"]
    board.update(focus=card, treatment="Let the mug interrupt.")
    for shot in board["shots"]:
        shot["pick"] = card["pick"]
    first = shoot.save(board, agent=True)
    changed = json.loads(json.dumps(board))
    changed["shots"][0]["action"] = "Slide the mug into the frame."
    inspect = shoot._inspect
    monkeypatch.setattr(shoot, "_inspect", lambda *a: (_ for _ in ()).throw(OSError("disk went away")))
    with pytest.raises(OSError):
        shoot.save(changed, agent=True)                       # plan.json landed, the list did not
    monkeypatch.setattr(shoot, "_inspect", inspect)
    second = shoot.save(changed, agent=True)
    assert second["id"] != first["id"] and second["current"]
    assert not shoot.save(board, agent=True)["current"]       # a late retry of the older cut stays older
    assert shoot.save(changed, agent=True)["current"]


def test_a_late_retry_never_brings_back_a_cut_older_than_the_shown_history(peer):
    card = focus.describe(library.load(mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]),
                          dict(start=7.2, end=8.5))
    def cut(n):
        board = examples.boards()["mugs"]
        board.update(focus=card, treatment="Let the mug interrupt.")
        for shot in board["shots"]:
            shot["pick"] = card["pick"]
        board["shots"][0]["action"] = f"Slide mug number {n} into the frame."
        return board
    shoot.save(cut(0), agent=True)
    for n in range(1, shoot.RECENT_CUTS + 3):
        shoot.save(cut(n))
    newest = shoot.recent(card)[0]["id"]
    assert not shoot.save(cut(0), agent=True)["current"]
    assert shoot.recent(card)[0]["id"] == newest and len(shoot.recent(card)) == shoot.RECENT_CUTS
    assert shoot.save(cut(0))                                  # a person can still choose it again
    assert shoot.recent(card)[0]["id"] != newest


def test_board_links_open_only_web_pages():
    code = between("storyboard.html", "const web=", "function image(")
    urls = ["https://x.com/a", "HTTP://x.com", "javascript:alert(1)", " javascript:alert(1)", "data:text/html,x", "", None]
    out = run_node(f"{code};console.log(JSON.stringify({json.dumps(urls)}.map(web)))")
    assert out == ["https://x.com/a", "HTTP://x.com"] + ["about:blank"] * 5
