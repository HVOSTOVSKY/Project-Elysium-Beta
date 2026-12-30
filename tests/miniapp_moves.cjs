/* Exercise the packaged Mini App with the local test server in test_miniapp_moves.py. */
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

async function stalledSDK(browser) {
  const page = await browser.newPage({locale:"en-US", viewport:{width:320,height:640}});
  page.setDefaultTimeout(6000);
  let finish, sdkLoads=0, apiCalls=0;
  const held = new Promise(resolve => { finish=resolve; });
  await page.clock.install();
  await page.route("**/*", async route => {
    const url = route.request().url();
    if (url === "https://telegram.org/js/telegram-web-app.js") {
      if (++sdkLoads === 1) {
        await held;
        return route.abort();
      }
      return route.fulfill({contentType:"text/javascript", body:""});
    }
    if (!url.startsWith(cfg.url)) return route.abort();
    if (url.startsWith(cfg.url + "/api/")) apiCalls++;
    return route.continue();
  });
  try {
    await page.goto(cfg.url, {waitUntil:"commit"});
    await page.locator("#main .opening").waitFor();
    const retry = page.getByRole("button", {name:cfg.reconnect, exact:true});
    assert.equal(await retry.count(),0);
    // The opening mark can be painted before the inline retry timer is installed.
    await page.locator('script[src="https://telegram.org/js/telegram-web-app.js"]').waitFor({state:"attached"});
    await page.clock.fastForward(16000);
    await retry.waitFor();
    assert.equal(sdkLoads,1);
    assert.equal(await page.evaluate(()=>document.body.scrollWidth>innerWidth+1),false);
    const loaded = page.waitForEvent("load");
    await retry.click();
    await loaded;
    assert.equal(sdkLoads,2);
    assert.equal(apiCalls,0);
    assert.equal(await retry.count(),0);
    assert.equal(await page.locator("#main .opening").count(),0);
  } finally { finish(); await page.close(); }
}

async function openWithRetry(page) {
  const gate = page.locator("#main .opening");
  const busy = page.locator("#main[aria-busy=true] .opening");
  const animations = () => gate.evaluate(el => el.getAnimations({subtree:true}).length);
  let releaseSDK, releaseHome;
  const sdk = new Promise(resolve => { releaseSDK = resolve; });
  const home = new Promise(resolve => { releaseHome = resolve; });
  await page.route("https://telegram.org/js/telegram-web-app.js", async route => {
    await sdk;
    await route.fulfill({contentType:"text/javascript", body:""});
  }, {times:1});
  await page.route(cfg.url + "/api/home", async route => {
    await home;
    await route.fulfill({status:503, json:{error:"offline"}});
  }, {times:1});
  try {
    if (cfg.lang === "ru") await page.clock.install();
    await page.goto(cfg.url, {waitUntil:"commit"});
    await gate.locator('svg use[href="#asphodel"]').waitFor({state:"attached"});
    await gate.waitFor();
    // The parser can expose the SVG before the external stylesheet has applied.
    await page.waitForFunction(() => {
      const mark = document.querySelector("#main .opening");
      const running = mark?.getAnimations({subtree:true})
        .filter(animation => animation.playState === "running")
        .map(animation => animation.animationName);
      return running?.includes("bloom") && running.includes("orbit");
    });
    if (cfg.lang === "ru") {
      await page.clock.fastForward(16000);
      await gate.getByRole("button", {name:cfg.reconnect, exact:true}).waitFor();
    }
    releaseSDK();
    await busy.waitFor();
    assert.equal(await gate.getAttribute("aria-label"), cfg.opening);
    assert.equal((await page.locator("#main").innerText()).trim(), "");
    releaseHome();
    const retry = page.getByRole("button", {name:cfg.reconnect, exact:true});
    await retry.waitFor();
    if (cfg.lang === "ru") {
      let release, started;
      const pending = new Promise(resolve => { release=resolve; });
      const requested = new Promise(resolve => { started=resolve; });
      await page.route(cfg.url + "/api/home", async route => {
        started();
        await pending;
        await route.abort();
      }, {times:1});
      try {
        await retry.click();
        await busy.waitFor();
        await requested;
        await page.clock.fastForward(16000);
        await retry.waitFor();
        assert.equal(await page.locator("main").getAttribute("aria-busy"), "false");
        assert.ok(await retry.evaluate(el => el === document.activeElement));
      } finally { release(); }
    }
    await page.emulateMedia({reducedMotion:"reduce"});
    let resume;
    const paused = new Promise(resolve => { resume = resolve; });
    await page.route(cfg.url + "/api/home", async route => {
      await paused;
      await route.continue();
    }, {times:1});
    try {
      await retry.click();
      await busy.waitFor();
      assert.equal(await gate.count(), 1);
      assert.equal(await animations(), 0);
    } finally { resume(); }
    await gate.waitFor({state:"detached"});
    await page.emulateMedia({reducedMotion:"no-preference"});
  } finally { releaseSDK(); releaseHome(); }
}

async function run(page) {
  const errors = [], posts = [];
  let rejectNext = "", loseReply = false;
  const t = cfg.labels;
  page.setDefaultTimeout(6000);
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", async route => {
    const request = route.request(), url = new URL(request.url());
    if (!url.href.startsWith(cfg.url)) return route.abort();
    if (url.pathname.endsWith("/game_action")) posts.push(request.postDataJSON());
    if (loseReply && url.pathname.endsWith("/game_action")) {
      loseReply=false;
      const saved=await route.fetch();
      assert.equal(saved.status(),200);
      return route.abort("failed");
    }
    if (rejectNext && url.pathname === "/telegram/api/" + rejectNext) {
      rejectNext = "";
      return route.fulfill({status:503, json:{error:"offline"}});
    }
    return route.continue();
  });
  await page.addInitScript(({init,lang}) => {
    window.Telegram = {WebApp:{initData:init,initDataUnsafe:{user:{language_code:lang}},
      ready(){},expand(){},isVersionAtLeast(){return false;}}};
  }, cfg);
  const button = (scope, name) => scope.getByRole("button", {name, exact:true});
  const field = page.getByRole("textbox", {name:t[15], exact:true});
  const tab = i => button(page.locator(".gm-tabs"), t[i]).click();
  async function hero(name) {
    const btn = button(page.locator(".gm-hero"),name);
    await btn.click();
    await page.locator('.gm-hero button[aria-pressed=true]').filter({hasText:name}).waitFor();
  }
  async function open(name) {
    await page.locator(".gm-party").filter({hasText:name}).click();
    await page.locator(".gm-hero h2").filter({hasText:name}).waitFor();
  }
  const back = () => button(page,"‹ "+t[0]).click();
  async function attempt(route, fn) {
    rejectNext = route;
    const failure = page.waitForResponse(r => r.status() === 503);
    await fn();
    await failure;
    await page.waitForFunction(() => !document.querySelector('#view[aria-busy=true], #view[inert]'));
  }
  await openWithRetry(page);
  await button(page,cfg.game).first().click();
  await open("port");
  await hero("Kai");
  await field.fill("  wait 1h  ");
  await tab(11);
  await tab(10);
  assert.equal(await field.inputValue(), "  wait 1h  ", "sheet discarded the draft");
  await hero("Iris");
  assert.equal(await field.inputValue(), "");
  await field.fill("Iris at port");
  // Simulate a catalogue that can still identify a temporarily unreadable save.
  await page.evaluate(() => {
    const api = timedGameApi;
    window.failedReads = [];
    timedGameApi = async (method, params, ...rest) => {
      if (method === "game" && params.party === "port") window.failedReads.push(params.party);
      const result = await api(method, params, ...rest);
      if (method === "game" && !params.party) {
        const item = result.parties.find(p => p.key === "port");
        Object.assign(item, {unavailable:true, title:"Unreadable", here:"", hero:"—", time:""});
        window.restoreGameApi = () => { timedGameApi = api; };
      }
      return result;
    };
  });
  await back();
  const warning = page.locator(".gm-party").filter({hasText:"Unreadable"});
  await warning.waitFor();
  assert.match(await warning.innerText(), /port/);
  await warning.click();
  await page.getByRole("status").filter({hasText:"Unreadable"}).waitFor();
  assert.equal(await field.count(),0);
  assert.equal(await page.locator("#view [data-gm-move]").count(),0);
  assert.deepEqual(await page.evaluate(() => {
    window.restoreGameApi();
    return window.failedReads;
  }), []);
  await button(page,"↻ "+t[17]).click();
  await page.locator(".gm-hero h2").filter({hasText:"port"}).waitFor();
  assert.equal(await field.inputValue(),"Iris at port");
  await hero("Kai");
  assert.equal(await field.inputValue(),"  wait 1h  ");
  await hero("Iris");

  await back();
  await open("pier");
  await hero("Kai");
  assert.equal(await field.inputValue(), "");
  await field.fill("Kai at pier");
  await back();
  await open("port");
  await hero("Kai");
  assert.equal(await field.inputValue(), "  wait 1h  ");
  await attempt("game", () => button(page.locator(".gm-hero"),"Iris").click());
  await attempt("game_action", () => field.press("Enter"));
  assert.equal(await field.inputValue(), "  wait 1h  ");
  await attempt("game", () => field.press("Enter"));
  assert.equal(await field.inputValue(), "", "accepted move retained after failed refresh");
  await page.locator(".gm-body[inert]").waitFor();
  if (cfg.lang!=="en") await button(page,"↻ "+t[17]).click();
  await page.locator(".gm-hero p").filter({hasText:t[35]+" 2"}).waitFor();
  assert.equal(await field.inputValue(), "");
  await hero("Iris");
  assert.equal(await field.inputValue(), "Iris at port");
  await back();
  await open("pier");
  await hero("Kai");
  assert.equal(await field.inputValue(), "Kai at pier");
  assert.equal(posts.length,2);
  for (const {move_id, created, ...p} of posts)
    assert.deepEqual(p,{party:"port",hero:"Kai",revision:1,action:"say",text:"wait 1h"});

  // The service commits the move, but its response never reaches the phone.
  await field.fill("wait 2h");
  loseReply=true;
  await field.press("Enter");
  const turn=n=>page.locator(".gm-hero p").filter({hasText:t[35]+" "+n}).waitFor();
  await turn(2);
  assert.equal(await field.inputValue(),"","a confirmed move was left as a draft");
  assert.equal(posts.length,3);
  assert.match(posts[2].move_id,/^[a-f0-9]{32}$/);
  assert.equal(typeof posts[2].created,"number");

  // The very same words are now played in another client. They are NOT this draft.
  await field.fill("  wait 2h  ");
  const other=await page.request.post(cfg.url+"/api/game_action",{
    headers:{"X-Telegram-Init-Data":cfg.init},
    data:{party:"pier",hero:"Kai",revision:2,action:"say",text:"wait 2h"}
  });
  assert.equal(other.status(),200);
  await field.press("Enter");
  await turn(3);
  assert.equal(await field.inputValue(),"  wait 2h  ","other client's turn consumed the draft");
  assert.equal(posts.length,4);
  assert.notEqual(posts[2].move_id, posts[3].move_id);
  await field.press("Enter");
  await turn(4);
  assert.equal(await field.inputValue(),"");
  assert.equal(posts.length,5);
  assert.equal(posts[4].revision,3);
  // Lose both the original acknowledgement and the first receipt check.
  await field.fill("wait 1h");
  loseReply=true;
  rejectNext="game";
  await field.press("Enter");
  await page.locator(".gm-body[inert]").waitFor();
  assert.equal(await page.locator("[data-gm-move]").inputValue(),"wait 1h");
  await button(page,"↻ "+t[17]).click();
  await turn(5);
  assert.equal(await field.inputValue(),"");
  assert.equal(posts.length,6);
  assert.equal(await page.evaluate(()=>document.body.scrollWidth>innerWidth+1),false);
  await page.reload();
  await button(page,cfg.game).first().click();
  await open("pier");
  await hero("Kai");
  assert.equal(await field.inputValue(), "");
  await back();
  await open("quay");
  // Identical words in a draft and on a scene button are distinct actions.
  await field.fill("  wait 1h  ");
  await attempt("game_action", () => field.press("Enter"));
  const option=button(page.locator(".gm-options"),"wait 1h");
  await attempt("game_action", () => option.click());
  const choice=posts.at(-1);
  assert.equal(choice.action,"choice");
  assert.match(choice.move_id,/^[a-f0-9]{32}$/);
  assert.notEqual(choice.move_id,posts.at(-2).move_id);
  assert.equal(typeof choice.created,"number");
  loseReply=true;
  await option.click();
  await turn(2);
  assert.deepEqual(posts.at(-1),choice);
  assert.equal(posts.length,9);
  assert.equal(await field.inputValue(),"  wait 1h  ");
  // The gateway times out before the backend commits. The first receipt read is too early.
  const sink=cfg.url+"/api/game_action";
  const commitOnServer=async data=>{
    const res=await page.request.post(sink,{headers:{"X-Telegram-Init-Data":cfg.init},data});
    assert.equal(res.status(),200);
    return res.json();
  };
  await attempt("game_action",()=>field.press("Enter"));
  const late=posts.at(-1);
  assert.equal(late.revision,2);
  await turn(2);
  assert.equal(await field.inputValue(),"  wait 1h  ");
  // Losing a manual refresh must not cancel the receipt watch on the still visible sheet.
  await attempt("game", () => button(page,"↻ "+t[17]).click());
  assert.equal(await field.inputValue(),"  wait 1h  ");
  await commitOnServer(late);
  await turn(3);
  assert.equal(await field.inputValue(),"","the late receipt did not clear its original draft");
  assert.equal(posts.length,10,"the UI replayed a move");

  // A queue acknowledgement is not evidence of a commit. Keep subsequent edits.
  let queued;
  await page.route(sink,async route=>{
    queued=route.request().postDataJSON();
    await route.fulfill({json:{queued:true}});
  },{times:1});
  await field.fill("wait 2h");
  const checked=page.waitForResponse(r=>r.url().includes("/game?") && r.url().includes("receipt="));
  await field.press("Enter");
  await checked;
  await page.locator("#view:not([inert]) .gm-body:not([inert])").waitFor();
  assert.equal(await field.inputValue(),"wait 2h");
  await field.fill("a different draft");
  await commitOnServer(queued);
  await turn(4);
  assert.equal(await field.inputValue(),"a different draft");

  // A late response must not strand a newly opened view on the old revision.
  let release;
  const wait=new Promise(resolve=>{release=resolve;});
  const sent=page.waitForRequest(sink);
  await page.route(sink,async route=>{
    await wait;
    await route.continue();
  },{times:1});
  await field.fill("wait 1h");
  await field.press("Enter");
  await sent;
  try {
    await page.locator('#tabs [data-tab="home"]').click();
    await page.locator(".gm-hero").waitFor({state:"detached"});
    await page.locator('#tabs [data-tab="game"]').click();
    await turn(4);
  } finally { release(); }
  await turn(5);
  assert.equal(await field.inputValue(),"");
  assert.equal(posts.length,10);

  // Stop a receipt read in flight, switch parties, then let the old reply through.
  await field.fill("wait 3h");
  await attempt("game_action",()=>field.press("Enter"));
  const pending=posts.at(-1);
  const match=url=>url.searchParams.get("receipt")===pending.move_id;
  let resume;
  const paused=new Promise(resolve=>{resume=resolve;});
  const lookup=page.waitForRequest(request=>match(new URL(request.url())));
  await page.route(match,async route=>{
    await paused;
    await route.continue();
  },{times:1});
  // Deliver the old receipt either during navigation or after the next sheet opens.
  const inTransit=cfg.lang==="en";
  let showList;
  const holdList=new Promise(resolve=>{showList=resolve;});
  if (inTransit) await page.route(cfg.url+"/api/game",async route=>{
    await holdList;
    await route.continue();
  },{times:1});
  try {
    await lookup;
    await commitOnServer(pending);
    await back();
    if (inTransit) await page.locator("#view[inert]").waitFor();
    else await open("port");
    const finished=page.waitForResponse(response=>match(new URL(response.url())));
    resume();
    const snapshot=await (await finished).json();
    assert.equal(snapshot.move_revision,6);
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    if (inTransit) assert.equal(await page.locator("#view[inert]").count(),1,"receipt interrupted navigation");
  } finally { resume(); showList(); }
  if (inTransit) await open("port");
  assert.equal(await page.locator(".gm-hero h2").textContent(),"port");
  await back();
  await open("quay");
  await turn(6);
  assert.equal(await field.inputValue(),"");

  // Even a failed first receipt check should recover without manual refresh.
  await field.fill("wait 4h");
  rejectNext="game";
  if (cfg.lang==="ru") {
    // The phone has connectivity again, but the original POST is still hanging.
    let resume, committed;
    const hold=new Promise(resolve=>{resume=resolve;});
    const saved=new Promise(resolve=>{committed=resolve;});
    await page.route(sink,async route=>{
      posts.push(route.request().postDataJSON());
      const response=await route.fetch();
      committed(response.status());
      await hold;
      await route.fulfill({response});
    },{times:1});
    try {
      await field.press("Enter");
      assert.equal(await saved,200);
      await page.clock.fastForward(31000);
      await page.locator(".gm-body[inert]").waitFor();
    } finally { resume(); }
  } else {
    loseReply=true;
    await field.press("Enter");
    await page.locator(".gm-body[inert]").waitFor();
  }
  await turn(7);
  assert.equal(await field.inputValue(),"");

  // The second client undoes a saved move while its acknowledgement is in flight.
  await page.route(sink,async route=>{
    posts.push(route.request().postDataJSON());
    const saved=await route.fetch();
    assert.equal((await saved.json()).revision,8);
    const restored=await commitOnServer({party:"quay",action:"turn_undo",revision:8});
    assert.equal(restored.revision,9);
    if (cfg.lang==="ja") rejectNext="game";
    if (cfg.lang==="ru" || cfg.lang==="ja") return route.fulfill({response:saved});
    await route.abort("failed");
  },{times:1});
  await field.fill("  wait 5h  ");
  await field.press("Enter");
  await turn(9);
  assert.equal(await field.inputValue(),"  wait 5h  ","undo in a different client discarded the draft");

  // Another client finishes just the narration. The turn number stays unchanged.
  await back();
  await open("ferry");
  await turn(2);
  await field.fill("My next move");
  if (cfg.lang==="ru") {
    // The scene was saved while the Mini App was waiting for the gateway.
    const label=await page.evaluate(async()=> (await api("game",{party:"ferry"})).scene_retry);
    let arrived, release;
    const saved=new Promise(resolve=>{arrived=resolve;});
    const hold=new Promise(resolve=>{release=resolve;});
    await page.route(sink,async route=>{
      posts.push(route.request().postDataJSON());
      const response=await route.fetch();
      arrived(response.status());
      await hold;
      await route.fulfill({status:524,body:"Timeout"});
    },{times:1});
    const lost=page.waitForResponse(r=>r.status()===524);
    try {
      await button(page,label).click();
      assert.equal(await saved,200);
      await page.clock.fastForward(2500);
    } finally { release(); }
    await lost;
    await page.waitForFunction(()=>!document.querySelector("#view[aria-busy=true]"));
    await page.clock.fastForward(3000);
    await page.getByText("All aboard.",{exact:true}).waitFor({timeout:3500});
    assert.equal(posts.length,14);
    assert.equal(posts.at(-1).action,"retry_narration");
    assert.equal(await field.inputValue(),"My next move");
    await turn(2);
    assert.deepEqual(errors,[]);
    return;
  }
  await field.evaluate(el=>el.setSelectionRange(2,4));
  const scene=await commitOnServer({party:"ferry",action:"retry_narration",revision:2});
  assert.equal(scene.narration,"All aboard.");
  await page.getByText("All aboard.",{exact:true}).waitFor();
  await turn(2);
  assert.equal(await field.inputValue(),"My next move");
  assert.deepEqual(await field.evaluate(el=>[el===document.activeElement,el.selectionStart,el.selectionEnd]),[true,2,4]);
  assert.equal(posts.length,13);
  assert.deepEqual(errors,[]);
}
(async () => {
  const browser=await chromium.launch();
  try {
    if (cfg.lang === "en") await stalledSDK(browser);
    await run(await browser.newPage({viewport:{width:360,height:810}}));
  }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
