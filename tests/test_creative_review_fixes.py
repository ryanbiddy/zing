"""Each case here broke in an independent review. Keep the real failure, not the helper that fixed it."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from myzing import mcp_server as mcp, uoink_bridge
from myzing.creative import (brainstorm, director, direction, evidence, examples, focus, frames, handoff, library, live,
                             plan, shoot, sound, sources, storyboard, viewer)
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
        pytest.skip("node is needed to run the page's JavaScript")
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


def run_library(tmp_path, body):
    """The real library page on a loopback address in a real browser. Storage and locks are the browser's own."""
    script = tmp_path / "library.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  const context=await browser.newContext({viewport:{width:390,height:810}}),errors=[];
  let html=fs.readFileSync(process.argv[2],'utf8'),api=()=>({status:200,json:{}});
  await context.route('**/*',async route=>{
   const url=new URL(route.request().url());
   if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:html});
   if(url.pathname.startsWith('/api/'))return route.fulfill(await api(url.pathname,route.request()));
   return route.fulfill({status:404,body:''});
  });
  const data=JSON.parse(/<script type="application\/json" id="data">(.*?)<\/script>/s.exec(html)[1]);
  const film=data.films[0],note=film.moments.find(m=>m.status==='note'||m.choice!==undefined&&m.why)||film.moments[0];
  const open=async(hash='')=>{
   const p=await context.newPage();p.setDefaultTimeout(12000);p.on('pageerror',e=>errors.push(String(e)));
   await p.goto('http://127.0.0.1:9/'+hash);return p;
  };
  const key=name=>'zing.'+name+'.v1.'+data.libraryKey;
  const read=(p,name)=>p.evaluate(k=>JSON.parse(localStorage.getItem(k)||'null'),key(name));
""" + body + r"""
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    run = tools.run(node, script, library.folder() / "index.html", tmp_path / "shot.png", cwd=sidecar,
                    env=tools.sidecar_env(tmp_path / "browser"), capture_output=True, text=True, encoding="utf-8", timeout=50, check=False)
    assert run.returncode == 0, run.stderr


@pytest.fixture
def noted(indexed, browser_tools):
    director.review(indexed["id"], _answer(indexed))
    viewer.build()
    return library.load(indexed["id"])


def test_one_window_edits_the_library_and_the_next_one_reads(noted, tmp_path):
    run_library(tmp_path, r"""
  const a=await open('#'+note.id);
  await a.click('text=+ Add to my cut');await a.click('text=Keep idea');
  const b=await open('#'+note.id);await b.waitForSelector('#windowNote:not([hidden])');
  assert.match(await b.textContent('#windowNote'),/Another window is editing/);
  await b.screenshot({path:process.argv[3]});
  for(const name of ['Keep idea','Skip idea','Correct this note','✓ In my cut'])
   assert.equal(await b.locator('button:visible',{hasText:name}).count(),0,name);
  const before=await b.evaluate(()=>JSON.stringify({...localStorage}));
  await b.click('[data-tab=board]');await b.click('[data-tab=patterns]');
  assert.equal(await b.evaluate(()=>JSON.stringify({...localStorage})),before);
  await a.click('text=Skip idea');
  assert.equal((await read(a,'choices'))[0].choice,'skip');
  // Reading again does not take over from an open editor.
  await b.reload();await b.waitForSelector('#windowNote:not([hidden])');
  await a.close();await b.reload();
  await b.waitForSelector('body:not(.readonly)');
  assert.equal(await b.isVisible('#windowNote'),false);
  await b.click('[data-tab=board]');assert.match(await b.textContent('#counts'),/^1 of 24/);
  await b.click('.take button:has-text("Remove")');
  assert.deepEqual([await read(b,'shortlist'),(await read(b,'choices'))[0].choice],[[],'skip']);
""")


def test_a_slow_reload_becomes_editable_in_place(noted, tmp_path):
    run_library(tmp_path, r"""
  const a=await open(),b=await open('#'+note.id);
  await b.waitForSelector('#windowNote:not([hidden])');
  await a.evaluate(([k,id])=>localStorage.setItem(k,JSON.stringify([id])),[key('shortlist'),note.id]);
  await a.close();
  await b.waitForSelector('body:not(.readonly)');
  assert.equal(await b.isVisible('#windowNote'),false);
  assert.equal(await b.isVisible('text=✓ In my cut'),true);   // read after the lock, not before
""")


def test_nothing_can_change_while_notes_are_being_applied(noted, tmp_path):
    run_library(tmp_path, r"""
  let finish,seen=[];
  api=async(path,request)=>{
   if(path!=='/api/learn')return {status:200,json:{}};
   seen.push(request.postDataJSON());return new Promise(resolve=>finish=resolve);
  };
  const p=await open('#'+note.id);
  await p.click('text=Keep idea');await p.click('[data-tab=patterns]');
  const save=p.locator('button',{hasText:'Save choices'});
  await save.click();
  await p.waitForFunction(()=>document.querySelector('main').inert&&document.querySelector('header').inert);
  await assert.rejects(p.click('[data-tab=moments]',{timeout:400}));
  finish({status:400,json:{error:'The library is busy.'}});
  await p.waitForFunction(()=>!document.querySelector('main').inert);
  assert.match(await p.textContent('#results'),/The library is busy/);
  assert.equal((await read(p,'choices')).length,1);
  await save.click();while(seen.length<2)await p.waitForTimeout(20);
  const loaded=p.waitForEvent('load');finish({status:200,json:{}});await loaded;
  await p.waitForSelector('body:not(.readonly)');
  assert.deepEqual(await read(p,'choices'),[]);
""")


def test_a_page_loaded_before_the_last_apply_reloads_once(noted, tmp_path):
    run_library(tmp_path, r"""
  const a=await open();
  await a.evaluate(k=>localStorage.setItem(k,String(Date.now()+600000)),key('applied'));
  await a.close();
  let loads=0;context.on('page',p=>p.on('load',()=>loads++));
  const b=await open();await b.waitForSelector('body:not(.readonly)');await b.waitForTimeout(300);
  assert.equal(loads,2);
""")


def test_drafts_for_older_notes_are_set_aside_whole(noted, tmp_path):
    run_library(tmp_path, r"""
  const draft={base:'older',notes:{x:{title:'Mine'}},summary:'S',dismiss:['gone-1','gone-2'],edits:{}};
  let p=await open();
  await p.evaluate(([review,choices,film,id,draft])=>{
   localStorage.setItem(review,JSON.stringify({[film]:draft,'missing-film':draft}));
   localStorage.setItem(choices,JSON.stringify([{id,old:'skip',choice:'keep'}]));
  },[key('review'),key('choices'),film.id,note.id,draft]);
  await p.reload();await p.waitForSelector('#setAside:not([hidden])');
  assert.match(await p.textContent('#setAside'),/set aside 2 drafts/);
  await p.screenshot({path:process.argv[3]});
  let kept=await read(p,'recovered');
  assert.deepEqual(kept.map(r=>r.film).sort(),[film.id,'missing-film'].sort());
  for(const row of kept)assert.deepEqual(row.draft,draft);
  assert.deepEqual(await read(p,'review'),{});
  assert.deepEqual(await read(p,'choices'),[{id:note.id,old:'clear',choice:'keep'}]);   // the vote still stands
  await p.reload();await p.waitForSelector('#setAside:not([hidden])');
  assert.equal((await read(p,'recovered')).length,2);
  p.once('dialog',d=>d.accept());await p.click('text=Delete them');
  assert.equal(await p.isVisible('#setAside'),false);assert.equal(await read(p,'recovered'),null);
""")


def test_full_storage_leaves_older_drafts_where_they_were(noted, tmp_path):
    run_library(tmp_path, r"""
  const draft={base:'older',notes:{x:{title:'Mine'}},summary:'S',dismiss:[],edits:{}};
  let p=await open();
  await p.evaluate(([k,film,draft])=>localStorage.setItem(k,JSON.stringify({[film]:draft})),[key('review'),film.id,draft]);
  await p.close();
  await context.addInitScript(()=>{Storage.prototype.setItem=()=>{throw new DOMException('full','QuotaExceededError')}});
  p=await open('#'+note.id);await p.waitForSelector('#setAside:not([hidden])');
  await p.click('text=Keep idea');
  assert.match(await p.textContent('#reading'),/Saved for this session/);
  assert.deepEqual(await read(p,'review'),{[film.id]:draft});
""")


def test_without_browser_locks_edits_are_for_export_only(noted, tmp_path):
    run_library(tmp_path, r"""
  await context.addInitScript(()=>Object.defineProperty(navigator,'locks',{value:undefined}));
  const p=await open('#'+note.id);
  assert.match(await p.textContent('#windowNote'),/can't protect drafts/);
  await p.click('text=Keep idea');await p.click('text=+ Add to my cut');
  assert.match(await p.textContent('#reading'),/Saved for this session/);
  assert.equal(await read(p,'choices'),null);
  await p.click('[data-tab=patterns]');await p.click('button:has-text("Save choices")');
  await p.waitForFunction(()=>/Export your other edits/.test(document.querySelector('#results').textContent));
  await p.click('[data-tab=board]');assert.match(await p.textContent('#counts'),/^1 of 24/);
""")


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


ON_CAMERA = [
    "Film the presenter speaking to camera in front of a desk.", "Cut to a talking head.",
    "The founder walks in holding a phone.", "She looks straight into the lens.", "Film someone at a desk.",
    "No voice, presenter speaks to camera.",
]
INTERFACE = [
    "No presenter. Fill the frame with the app.", "Never cut to a talking head.", "Open the camera roll.",
    "The cursor points to the camera icon.", "Record the host name field as it fills in.",
    "Turn the camera toggle on in the call window.", "Record the app while the actor list loads.",
]


def screen_board(words, **extra):
    beat = dict(pick="original", title="Beat", place="Screen edit", pose="screen", camera=storyboard.SCREEN_CAMERA,
                action="Zoom in.", layout="Fill the frame.", line="", text="", sound="Click", cut="Last key.",
                frames=60, continuous=False, flip=False)
    return dict(kind="zing-storyboard", version=1, product="Test", format="launch", aspect="16:9",
                shots=[beat, dict(beat, action=words)], **extra)


@pytest.mark.parametrize("words", ON_CAMERA)
def test_screen_only_warns_about_a_person_on_camera(words):
    notes = direction.warnings(screen_board(words))
    assert notes and all(n.startswith("Beat 2 says") for n in notes)
    assert direction.warnings(screen_board("Zoom in.", final_picture=words))[0].startswith("The final picture says")
    # Wording alone never refuses a board. A person decides.
    assert storyboard.make_plan(screen_board(words))["id"]


@pytest.mark.parametrize("words", INTERFACE)
def test_screen_only_keeps_interface_directions(words):
    board = screen_board(words, treatment=words, final_picture=words)
    board["shots"][1].update(layout=words, cut=words)
    assert direction.warnings(board) == []


def test_a_phrase_list_misses_physical_staging():
    """The known limit. The docs tell people to read every beat, because this one needs a camera."""
    assert direction.warnings(screen_board("Put a tripod at eye level. Step into frame.")) == []


def test_a_board_with_a_camera_gets_no_screen_notes():
    board = screen_board(ON_CAMERA[0])
    for shot in board["shots"]:
        del shot["layout"]
    assert direction.warnings(board) == []


def test_layout_is_not_a_camera_position_and_needs_a_screen_beat():
    board = screen_board("Zoom in.")
    saved = storyboard.validate(board, {"original"})
    assert saved["shots"][0]["layout"] == "Fill the frame." and saved["shots"][0]["camera"] == storyboard.SCREEN_CAMERA
    board["shots"][1]["pose"] = "desk"
    with pytest.raises(ValueError, match="layout"):
        storyboard.validate(board, {"original"})


def test_the_player_gives_the_same_notes_as_the_terminal():
    boards = [screen_board(words, treatment=words, final_picture="Hold the result.") for words in ON_CAMERA + INTERFACE]
    code = between("storyboard.html", "function checks(board)", "const button=")
    found = run_node(f"const onSet={json.dumps(direction.ON_SET)};{code}\n"
                     f"console.log(JSON.stringify({json.dumps(boards)}.map(checks)))")
    assert found == [direction.warnings(b) for b in boards] and any(found)


def test_player_edits_the_layout_and_updates_its_notes(tmp_path, browser_tools):
    page = tmp_path / "board.html"
    board = screen_board("Cut to a talking head.", final_picture="Film someone at a desk.")
    page.write_text(storyboard.render(storyboard.records([]), initial=board), encoding="utf-8")
    script = tmp_path / "layout.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH});
 try{
  const context=await browser.newContext({offline:true,acceptDownloads:true,viewport:{width:390,height:810}});
  const p=await context.newPage();p.setDefaultTimeout(5000);
  const errors=[];p.on('pageerror',e=>errors.push(String(e)));
  await p.goto(process.argv[2]);
  assert.match(await p.textContent('#checks'),/Beat 2 says "talking head"/);
  assert.match(await p.textContent('#checks'),/final picture says "Film someone"/);
  assert.match(await p.textContent('#directions'),/LayoutFill the frame\./);
  assert.doesNotMatch(await p.textContent('#directions'),/Camera/);
  await p.screenshot({path:process.argv[3]});
  await p.click('#next');await p.click('#edit');
  assert.equal(await p.textContent('#framingLabel'),'Layout, crop and type');
  await p.fill('#editForm [name=action]','Cut to the finished clip.');
  await p.fill('#editForm [name=camera]','Lower third.');
  await p.click('#editForm button[type=submit]');
  assert.doesNotMatch(await p.textContent('#checks'),/Beat 2/);
  await p.reload();
  assert.match(await p.textContent('#checks'),/final picture/);
  await p.click('#project');await p.fill('#setupForm [name=final_picture]','The result fills the frame.');
  await p.click('#setupForm button[type=submit]');
  assert.equal(await p.isVisible('#checks'),false);
  const exported=async()=>{
   const [file]=await Promise.all([p.waitForEvent('download'),p.click('#download')]);
   return JSON.parse(require('fs').readFileSync(await file.path(),'utf8'));
  };
  let board=await exported();
  assert.equal(board.shots[1].layout,'Lower third.');assert.match(board.shots[1].camera,/^No camera/);
  assert.equal(board.final_picture,'The result fills the frame.');
  await p.click('#edit');await p.selectOption('#editForm [name=pose]','desk');
  assert.equal(await p.textContent('#framingLabel'),'Camera position and framing');
  await p.click('#editForm button[type=submit]');
  board=await exported();
  const changed=board.shots.find(s=>s.pose==='desk');
  assert.equal('layout' in changed,false);
  assert.match(changed.camera,/side angle/);assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    run = tools.run(node, script, page.as_uri(), tmp_path / "layout.png", cwd=sidecar,
                    env=tools.sidecar_env(tmp_path / "browser"), capture_output=True, text=True, encoding="utf-8", timeout=35)
    assert run.returncode == 0, run.stderr


def test_notes_travel_with_every_export(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ZING_HOME", str(tmp_path / "home"))
    board = screen_board(ON_CAMERA[1], final_picture=ON_CAMERA[4])
    file = tmp_path / "board.json"
    file.write_text(json.dumps(board), encoding="utf-8")
    from myzing.creative import command
    assert command.run(["plan", "Test", "--board", str(file), "--out", str(tmp_path / "shoot")]) == 0
    printed = capsys.readouterr().out
    assert 'Note: Beat 2 says "talking head"' in printed and "Note: The final picture says" in printed
    listing = (tmp_path / "shoot" / "shot-list.md").read_text("utf-8")
    assert "**Layout**  Fill the frame." in listing and storyboard.SCREEN_CAMERA not in listing
    assert plan.CHECK + 'Beat 2 says "talking head"' in listing
    data = json.loads((tmp_path / "shoot" / "plan.json").read_text("utf-8"))
    again = storyboard.from_plan(data, {"original"})
    assert direction.warnings(again) == plan.notes(data) and len(plan.notes(data)) == 2
    # Changing only how Zing words its advice must not block saving the same shoot again.
    monkeypatch.setattr(direction, "warnings", lambda board: ["Reworded."])
    plan.write(data, tmp_path / "shoot")
    assert "Reworded." in (tmp_path / "shoot" / "shot-list.md").read_text("utf-8")


def screen_pitches():
    body = choices()
    for pitch in body.values():
        for beat in pitch["beats"]:
            beat.update(pose="screen", layout="Fill the frame.", overlay="", line="", heading="Test")
    return body


def test_agent_hears_about_a_presenter_in_a_screen_only_launch(peer, tmp_path):
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    ask = dict(films=[fid], format="launch", resources="screen only, app recordings", topic="A coffee break", at=7.2, until=8.5)
    brief = mcp.h_creative_brainstorm(**ask)
    answer = screen_pitches()
    clean = mcp.h_creative_brainstorm(**ask, revision=brief["revision"], answer=answer, out=str(tmp_path / "clean"))
    assert clean["ok"] and "warnings" not in clean
    answer["reversal"]["beats"][0]["action"] = ON_CAMERA[0]
    answer["wildcard"]["final_picture"] = "Film someone at a desk."
    out = mcp.h_creative_brainstorm(**ask, revision=brief["revision"], answer=answer, out=str(tmp_path / "pitch"))
    assert out["ok"] and out["next"].startswith("Revise the ideas named in warnings")
    assert any(n.startswith("Idea 2. Beat 1 says") for n in out["warnings"])
    assert any(n.startswith("Idea 3. The final picture says") for n in out["warnings"])
    saved = json.loads(Path(out["boards"][1]).read_text("utf-8"))
    shoot = mcp.h_creative_plan(board=saved)
    assert shoot["ok"] and shoot["warnings"] == direction.warnings(saved)
    assert mcp.h_creative_plan(resume=shoot["id"])["warnings"] == shoot["warnings"]


def test_screen_only_still_refuses_a_missing_layout_or_another_pose(peer, tmp_path):
    fid = mcp.h_creative_open_moment(uoink=REF, at=7.2, until=8.5)["focus"]["film"]
    ask = dict(films=[fid], format="launch", resources="screen only, app recordings", topic="A coffee break", at=7.2, until=8.5)
    brief = mcp.h_creative_brainstorm(**ask)
    for change in (dict(layout=""), dict(sound=""), dict(exit=""), dict(overlay=None), dict(pose="desk")):
        answer = screen_pitches()
        answer["observation"]["beats"][1].update(change)
        assert not mcp.h_creative_brainstorm(**ask, revision=brief["revision"], answer=answer, out=str(tmp_path / "x"))["ok"]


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
    urls = ["https://x.com/a", "HTTP://x.com", "javascript:alert(1)", " javascript:alert(1)", "java\nscript:alert(1)",
            "data:text/html,x", "https://", "x.com/a", "", None]
    out = run_node(f"{code};console.log(JSON.stringify({json.dumps(urls)}.map(web)))")
    assert out == ["https://x.com/a", "http://x.com/"] + ["about:blank"] * 8
    out = run_node(f"{code};console.log(JSON.stringify(['0123456789ab','a b\"><img src=x>'].map(moment)))")
    assert out == ["index.html#0123456789ab", "index.html#a%20b%22%3E%3Cimg%20src%3Dx%3E"]


def test_board_pictures_come_only_from_the_library_or_the_page():
    code = between("storyboard.html", "const picture=", "function frame(")
    kept = ["films/0123456789abcdef/frames/3.jpg", "data:image/jpeg;base64,AA==", "data:image/webp;base64,AA=="]
    refused = ["https://elsewhere.test/a.jpg", "//elsewhere.test/a.jpg", "javascript:alert(1)", "data:text/html,x",
               "data:image/svg+xml;base64,AA==", "films/../../a.jpg", "", None]
    out = run_node(f"const el=()=>({{}});{code};"
                   f"console.log(JSON.stringify({json.dumps(kept + refused)}.map(s=>image(s,'x').src??null)))")
    assert out == kept + [None] * len(refused)


def test_no_creative_page_turns_text_into_html():
    """Text goes in as text. The drawings are the only markup a page writes, and they hold no user words."""
    for path in PAGES.glob("*.html"):
        page = path.read_text("utf-8")
        assert not re.search(r"DOMParser|insertAdjacentHTML|document\.write|createContextualFragment|outerHTML *=", page)
        writes = re.findall(r"innerHTML *\+?=(?!=)(.{0,12})", page)
        assert all(w.startswith(("sketch(", "'<svg ")) for w in writes), (path.name, writes)


def test_phone_page_shows_cue_text_as_text(browser_tools, tmp_path):
    examples.write("mugs", tmp_path / "shoot")
    script = tmp_path / "phone.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH,args:['--disable-gpu']});
 try{
  const line='</script><script>window.hit=1</script><img src=x onerror="window.hit=1"> & "tea"';
  const page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(process.argv[2]);
  await page.click('#edit');await page.fill('#editForm [name=line]',line);await page.click('#editForm button[type=submit]');
  const [saved]=await Promise.all([page.waitForEvent('download'),page.click('#phone')]);
  const copy=fs.readFileSync(await saved.path(),'utf8');
  for(const js of [true,false]){
   const phone=await browser.newPage({javaScriptEnabled:js});phone.on('pageerror',e=>errors.push(e.message));
   await phone.setContent(copy);
   assert.equal(await phone.locator('main .line').first().textContent(),line);
   assert.equal(await phone.locator('main noscript p').count(),js?0:1);
   assert.equal(await phone.locator('main img').count(),0);
   if(!js)continue;
   assert.equal(await phone.evaluate(()=>window.hit),undefined);
   assert.deepEqual(await phone.evaluate(()=>[document.compatMode,document.documentElement.lang,document.title,
    [...document.head.children].map(n=>n.tagName).join(' '),[...document.body.children].map(n=>n.tagName).join(' ')]),
    ['CSS1Compat','en','Zing · Phone rehearsal','META META META TITLE STYLE STYLE',
     'MAIN DIALOG SCRIPT SCRIPT SCRIPT']);
   await phone.locator('main button').first().click();
   assert.equal(await phone.textContent('#cue-words'),line);
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    run = tools.run(node, script, (tmp_path / "shoot" / "storyboard.html").as_uri(), cwd=sidecar,
                    env=tools.sidecar_env(tmp_path / "browser"), capture_output=True, text=True, encoding="utf-8", timeout=45)
    assert run.returncode == 0, run.stderr
