"""Browser proof from an exact reference through the edited take to another session."""

import json
from pathlib import Path
from threading import Thread

from myzing.creative import handoff, live, shoot
from myzing.factory import tools
from test_creative_focus import REF, choices, peer  # noqa: F401
from test_factory_brand_kit import browser_tools  # noqa: F401


def test_open_edit_rehearse_save_and_recover_same_cue(peer, browser_tools, tmp_path, monkeypatch):
    monkeypatch.delenv("ZING_CREATIVE_MODEL", raising=False)
    card, _ = handoff.selected(REF, 7.2, 8.5)
    script = tmp_path / "focus.cjs"
    script.write_text(r"""
const {chromium}=require(require.resolve('playwright-core',{paths:[process.cwd()]}));
const assert=require('node:assert/strict'), fs=require('node:fs');
const address=process.env.FOCUS_TEST_URL, origin=new URL(address).origin;
delete process.env.FOCUS_TEST_URL;
const example=JSON.parse(process.env.FOCUS_TEST_ANSWER);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.ZING_BROWSER_PATH,args:['--disable-gpu']});
 const errors=[],outside=[];
 try{
  async function open(){
   const p=await browser.newPage({viewport:{width:390,height:844},reducedMotion:'reduce'});
   p.setDefaultTimeout(8500);
   p.on('pageerror',error=>errors.push(error.message));
   await p.route('**/*',r=>{
    const u=new URL(r.request().url());
    if(u.origin===origin||u.protocol==='data:')return r.continue();
    outside.push(u.hostname);return r.abort();
   });
   await p.goto(address);
   await p.locator('#ideaFocus .stamp').waitFor();
   assert.equal(new URL(p.url()).search,'');
   assert.equal(await p.innerText('#ideaFocus .stamp'),'0:07.2–0:08.5');
   assert.match(await p.innerText('#ideaFocus'),/Who ordered that bell/);
   assert.match(await p.innerText('#ideaFocus'),/transcript timing/);
   assert.match(await p.innerText('#pitchIntro'),/Uoink saved this moment.*three scripts/);
   return p;
  }
  const p=await open();
  for(const width of [320,1440,390]){
   await p.setViewportSize({width,height:844});
   assert(await p.locator('#ideas').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  }
  assert.equal(await p.isVisible('#generate'),false);
  await p.fill('#ideaForm [name=topic]','A coffee break');
  await p.fill('#ideaForm [name=resources]','Just me and a cup');
  await p.fill('#ideaForm [name=voice]','Overly polite');
  const [download]=await Promise.all([p.waitForEvent('download'),p.click('#getPacket')]);
  const packet=JSON.parse(fs.readFileSync(await download.path(),'utf8'));
  assert.equal(packet.focus.ref,'uoink://item/studio00001');
  assert.equal(packet.brief.voice,'Overly polite');
  assert.deepEqual(packet.brief.focus,{start:7.2,end:8.5});
  assert(!packet.instructions.includes('38.4'));
  assert(!packet.instructions.includes('different surprise'));
  const invalid=structuredClone(example);
  invalid.observation.turn=5;
  await p.setViewportSize({width:320,height:720});
  await p.fill('#answer',JSON.stringify(invalid));await p.click('#openAnswer');
  await p.waitForFunction(()=>document.querySelector('#brainInfo').textContent.includes('Identify'));
  assert.match(await p.innerText('#brainInfo'),/Idea 1/);
  assert.deepEqual(JSON.parse(await p.inputValue('#answer')),invalid);
  await p.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{
   async writeText(s){ window.correction=s }
  }}));
  await p.click('#copyFix');
  const correction=await p.evaluate(()=>window.correction);
  assert.match(correction,/Idea 1 \(observation\).*complete corrected JSON/);
  assert(!correction.includes('Who ordered that bell')&&!correction.includes('uoink:'));
  assert(await p.locator('#brainInfo').evaluate(el=>{
   const msg=el.getBoundingClientRect(),modal=el.closest('dialog');
   return msg.top>=modal.querySelector('.pitchHead').getBoundingClientRect().bottom
      &&msg.bottom<=Math.min(window.innerHeight,modal.getBoundingClientRect().bottom)+1;
  }));
  assert.equal(await p.locator('#ideaList article').count(),0);
  await p.fill('#answer',JSON.stringify(example));await p.click('#openAnswer');
  await p.locator('#ideaList article').last().waitFor();
  assert(!await p.isVisible('#copyFix'));
  assert.equal(await p.locator('#ideaList article').count(),3);
  assert.equal(await p.isVisible('#answer'),false);
  await p.getByRole('button',{name:'Direct this idea'}).first().click();
  await p.waitForFunction(()=>document.querySelector('#railHelp').innerText.includes('Swipe'));
  await p.setViewportSize({width:1440,height:900});
  await p.waitForFunction(()=>!document.querySelector('#railHelp').innerText.includes('Swipe'));
  await p.setViewportSize({width:390,height:844});
  await p.waitForFunction(()=>document.querySelector('#railHelp').innerText.includes('Swipe'));
  assert(await p.isVisible('.moveCue'));
  await p.click('#edit');await p.fill('#editForm [name=line]','Can I take four?');
  await p.click('#editForm button[type=submit]');
  const [phone]=await Promise.all([p.waitForEvent('download'),p.click('#phone')]);
  assert.equal(phone.suggestedFilename(),'zing-rehearsal.html');
  const copy=fs.readFileSync(await phone.path(),'utf8');
  assert(!copy.includes('Who ordered that bell')&&!copy.includes('uoink:')&&!copy.includes(origin));
  for(const js of [false,true]){
   const preview=await browser.newPage({javaScriptEnabled:js,viewport:{width:320,height:680}});
   preview.on('pageerror',e=>errors.push(e.message));
   await preview.route('**/*',r=>{outside.push('phone');return r.abort()});
   await preview.setContent(copy);
   assert.match(await preview.innerText('main'),/01\.mp4[\s\S]*Can I take four\?/);
   assert(await preview.locator('details').first().isVisible());
   if(js){
    assert.equal(await preview.locator('main button').count(),1);
    await preview.click('main button');
    assert.equal(await preview.innerText('#cue-words'),'Can I take four?');
    await preview.click('#cue-next');
    assert.match(await preview.innerText('#cue-timing'),/^Beat 2/);
   }
   await preview.close();
  }
  await p.click('#rehearse');
  assert.equal(await p.innerText('#cue-words'),'Can I take four?');
  assert.equal(await p.innerText('#cue-now'),'Get in position');
  assert(await p.isDisabled('#cue-prev'));
  await p.click('#cue-next');
  assert.match(await p.innerText('#cue-timing'),/^Beat 2/);
  assert.equal(await p.innerText('#cue-play'),'Play from here');
  await p.click('#cue-play');assert.equal(await p.innerText('#cue-play'),'Pause');
  await p.click('#cue-prev');assert.equal(await p.innerText('#cue-words'),'Can I take four?');
  await p.click('#cue-restart');assert.equal(await p.innerText('#cue-play'),'Start count-in');
  await p.click('#cue-play');assert.match(await p.innerText('#cue-now'),/Get in position · [123]/);
  await p.waitForFunction(()=>document.querySelector('#cue-now').textContent===document.querySelector('#beatTitle').textContent);
  await p.click('#cue-mirror');assert.equal(await p.getAttribute('#cue-mirror','aria-pressed'),'true');
  await p.click('#cue-close');await p.click('#saveShoot');
  await p.locator('#shootState .path').waitFor();
  assert.match(await p.innerText('#shootState'),/01\.mp4/);
  // A lost response doesn't tell us whether the helper saved this cut.
  const originalPath=await p.innerText('#shootState .path');
  for(const sent of [false,true]){
   await p.route('**/api/shoot',async r=>{
    if(sent)assert.equal((await r.fetch()).status(),200);
    await r.abort('connectionreset');
   },{times:1});
   await p.getByText('Check takes again',{exact:true}).click();
   await p.locator('#shootState .error').waitFor();
   assert.match(await p.innerText('#shootState .error'),/export board/i);
   assert.equal(await p.innerText('#setNotes .lineCue'),'Can I take four?');
   await p.getByRole('button',{name:'Retry save'}).click();
   await p.locator('#shootState .path').waitFor();
   assert.equal(await p.innerText('#shootState .path'),originalPath);
  }
  await p.close();
  const next=await open();
  await next.click('#resumeShoot');
  assert.equal(await next.innerText('#setNotes .lineCue'),'Can I take four?');
  await next.click('#rehearse');assert.equal(await next.innerText('#cue-words'),'Can I take four?');
  await next.click('#cue-close');
  await next.click('#edit');await next.fill('#editForm [name=line]','Can I take three?');
  await next.click('#editForm button[type=submit]');await next.click('#saveShoot');
  await next.locator('#shootState .path').waitFor();
  const older=await open();
  await older.click('#earlierShoots summary');
  assert.equal(await older.locator('#earlierCuts button').count(),1);
  assert.match(await older.innerText('#earlierCuts button'),/Can I take four/);
  await older.click('#earlierCuts button');await older.click('#rehearse');
  assert.equal(await older.innerText('#cue-words'),'Can I take four?');
  await older.close();
  // A wide camera isn't a park. An insert isn't necessarily a phone.
  const demo=await open();
  await demo.fill('#ideaForm [name=topic]','Show a one-click demo');
  await demo.fill('#ideaForm [name=resources]','One person, laptop, a mug, sticky notes and a phone to film');
  await demo.selectOption('#ideaForm [name=format]','launch');
  const [brief]=await Promise.all([demo.waitForEvent('download'),demo.click('#getPacket')]);
  assert.equal(JSON.parse(fs.readFileSync(await brief.path(),'utf8')).brief.format,'launch');
  const launch=structuredClone(example);
  const moves=[
   ['desk','Tap the desk and grip the mug without lifting it.'],
   ['insert','Peel two sticky notes apart.'],
   ['wide','Use the second hand to lower a finger onto the laptop trackpad.'],
   ['insert','Hover one finger over the trackpad.']
  ];
  moves.forEach(([pose,action],i)=>Object.assign(launch.observation.beats[i],{pose,action}));
  await demo.fill('#answer',JSON.stringify(launch));
  await demo.click('#openAnswer');
  await demo.getByRole('button',{name:'Direct this idea'}).first().click();
  const thumbs=demo.locator('#rail .mini svg');
  assert.equal(await thumbs.count(),4);
  for(const [i,prop] of ['cup','note','laptop','trackpad'].entries()){
   await demo.locator('#rail button').nth(i).click();
   const onStage=demo.locator('#frame svg');
   assert.equal(await onStage.locator('[data-prop="'+prop+'"]').count(),1,'Missing staged '+prop);
   assert.equal(await thumbs.nth(i).locator('[data-prop="'+prop+'"]').count(),1);
   assert(!await onStage.locator('[data-prop="phone"]').count());
  }
  const change=async(i,place,action,pose)=>{
   await demo.locator('#rail button').nth(i).click();await demo.click('#edit');
   await demo.fill('#editForm [name=place]',place);await demo.fill('#editForm [name=action]',action);
   if(pose)await demo.selectOption('#editForm [name=pose]',pose);
   await demo.click('#editForm button[type=submit]');
  };
  await change(2,'Desk','Cup the first wrist with the other hand and press the trackpad.');
  assert.equal(await demo.locator('#frame [data-prop="cup"]').count(),0);
  assert.equal(await demo.locator('#frame [data-prop="laptop"]').count(),1);
  await change(2,'Park','Step away from the bench and take in the trees.');
  assert.equal(await demo.locator('#frame svg [data-prop="laptop"]').count(),0);
  assert.equal(await demo.locator('#frame svg [data-setting="outdoors"]').count(),1);
  await change(3,'Table','Show a message on a second phone.');
  assert.equal(await demo.locator('#frame svg [data-prop="phone"]').count(),1);
  await change(3,'Table','Frame a rectangle in the air between your fingers.');
  assert.equal(await demo.locator('#frame svg [data-prop="phone"]').count(),0);
  assert.equal(await demo.locator('#frame svg [data-prop="hands"]').count(),1);
  await change(0,'Desk','Hold three fingers up and lower one on each count.');
  assert.equal(await demo.locator('#frame [data-gesture="count"] path').count(),6);
  await change(1,'Screen','Pick the second match in the two results.','screen');
  assert.equal(await demo.locator('#frame [data-screen="second"]').count(),1);
  await change(1,'Screen','Pull back to show all three ideas.');
  assert.equal(await demo.locator('#frame [data-screen="choices"]').count(),1);
  await change(1,'Screen','Wait with the pointer over Pause in rehearsal.');
  assert.equal(await demo.locator('#frame [data-screen="pause"]').count(),1);
  // Match the direction in both the full frame and the phone strip.
  const stage=async(pose,action,selector,n=1)=>{
   await change(0,'Studio',action,pose);
   assert.equal(await demo.locator('#frame '+selector).count(),n,action);
   assert.equal(await thumbs.first().locator(selector).count(),n);
  };
  await stage('present','Raise three fingers on the left.','[data-gesture="count"] path',6);
  await stage('present','Make a window around one eye with your fingers.','[data-prop="hands"]');
  await stage('insert','Lay three sticky notes in a row.','[data-prop="note"]',3);
  await stage('desk','Set a sticky note by the laptop.','[data-prop="note"]');
  await stage('desk','Tap the first line with your pen.','[data-prop="pen"]');
  await stage('screen','Cut to a reaction from a saved clip.','[data-screen="reaction"]');
  await stage('screen','Show two more reactions on the same eye line.','[data-screen="match"]');
  await stage('screen','Widen to show the full gallery.','[data-screen="gallery"]');
  await stage('screen','Reveal the surrounding text under the hit.','[data-screen="context"]');
  await stage('screen','Cut to the editing workspace and show the timeline.','[data-screen="timeline"]');
  assert.deepEqual(outside,[]);assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(error=>{console.error(String(error).replaceAll(address,'[local page]'));process.exitCode=1});
""", encoding="utf-8")
    node, sidecar = tools.node_sidecar()
    env = tools.sidecar_env(tmp_path / "browser")
    env.pop("UOINK_TOKEN", None)
    with live.opened(live.Session(selection=card)) as (server, address):
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            env.update(FOCUS_TEST_URL=address, FOCUS_TEST_ANSWER=json.dumps(choices()))
            run = tools.run(node, script, cwd=sidecar, env=env, capture_output=True, check=False,
                            text=True, encoding="utf-8", timeout=50)
            assert run.returncode == 0, run.stderr.replace(address, "[local page]")
        finally:
            server.shutdown()
            worker.join()
    saved = shoot.resume(card)
    assert saved["focus"] == card and saved["shots"][0]["line"] == "Can I take three?"
    previous = shoot.recent(card)[1]["board"]
    folder = Path(shoot.save(previous)["folder"])
    for name in ("shot-list.md", "rehearse.html"):
        assert "Can I take four?" in (folder / name).read_text(encoding="utf-8")
