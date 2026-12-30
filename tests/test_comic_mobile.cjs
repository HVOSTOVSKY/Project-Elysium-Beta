"use strict";
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const cfg = JSON.parse(require("node:fs").readFileSync(0,"utf8"));

async function check(browser, owner) {
  const page=await browser.newPage({locale:"ru-RU",viewport:{width:360,height:770}});
  page.setDefaultTimeout(8500);
  const errors=[];
  page.on("pageerror",err=>{errors.push(err.message); console.log(err.message);});
  page.on("response",r=>{if(r.status()>=500) errors.push(r.status()+" "+r.url());});
  await page.route("**/*",route=>route.request().url().startsWith(cfg.url)?route.continue():route.fulfill({body:"",contentType:"application/javascript"}));
  await page.addInitScript(init=>{
    window.Telegram={WebApp:{initData:init,initDataUnsafe:{user:{language_code:"ru"}},ready(){},expand(){},isVersionAtLeast(){return false;}}};
  },owner?cfg.init:cfg.guest);
  await page.goto(cfg.url);
  await page.waitForFunction(()=>typeof S.me?.owner==="boolean");
  await page.evaluate(()=>{S.imgSeg="comics";go("imagine");});
  async function visibleRow(selector,count) {
    const row=page.locator(selector);
    await row.waitFor();
    await page.evaluate(()=>document.fonts.ready);
    for(const width of [320,360,430,720]) {
      await page.setViewportSize({width,height:770});
      const stats=await row.evaluate(el=>({
        overflow:el.scrollWidth-el.clientWidth,
        buttons:[...el.querySelectorAll("button")].filter(b=>
          b.scrollWidth<=b.clientWidth+1 && b.offsetWidth>=40 && b.offsetHeight>=40).length,
      }));
      assert.ok(stats.overflow<=1,selector+" is clipped at "+width+"px by "+stats.overflow);
      assert.equal(stats.buttons,count,selector+" at "+width+"px");
    }
    await page.setViewportSize({width:360,height:770});
  }
  if (!owner) {
    await page.waitForFunction(()=>S.imgSeg==="draw");
    await visibleRow(".imagine-tabs",2);
    assert.equal(await page.getByText("Комиксы",{exact:true}).count(),0);
    const status=await page.evaluate(async()=>{try{await st("comic_space",{op:"shelf"});return 200;}catch(e){return e.status;}});
    assert.equal(status,403);
    assert.deepEqual(errors,[]);
    return;
  }
  const btn = name=>page.getByRole("button",{name,exact:true});
  const fit = async()=>assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const capture=async name=>{await page.waitForTimeout(300); if(process.env.COMIC_SHOTS) await page.screenshot({path:process.env.COMIC_SHOTS+"/"+name+".png"});};
  try {
    await page.locator("#cm-idea").fill("Почему на вокзале всегда полночь?");
    await page.locator(".comic select").last().selectOption("test.safetensors");
    await fit();
    await visibleRow(".imagine-tabs",6);
    await capture("idea");
    await btn("Создать раскадровку").click();
    await page.waitForFunction(()=>comic.book?.planned===6 && !comic.book.busy);
    await page.locator(".comic textarea").last().fill("Время пошло!");
    await btn("Сохранить").click();
    await page.getByText("Сохранено",{exact:true}).waitFor();
    await btn("Нарисовать остальные").click();
    await page.waitForFunction(()=>comic.book?.done===6 && !comic.book.busy);
    await page.waitForFunction(()=>document.querySelector("#cm-photo")?.naturalWidth>0);
    await fit();
    await visibleRow(".cm-panels",6);
    await capture("story");
    await btn("Страница 1").click();
    await page.locator("#cm-layer span").first().waitFor();
    assert.equal(await page.locator("#cm-layer span").count(),3);
    assert.equal(await page.locator("#cm-layer span").first().textContent(),"Время пошло!");
    await fit();
    await capture("sheet");
    await page.locator(".comic textarea").last().fill("Это черновик");
    await btn("Отменить правки").click();
    await page.waitForFunction(()=>comic.line==="Время пошло!" && !comic.dirty);
    await btn("Мои книги").click();
    await page.locator(".cm-book").first().waitFor();
    await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
    assert.ok(await page.evaluate(()=>window.scrollY>0));
    await page.locator(".cm-book").first().click();
    await page.getByText("Время пошло!",{exact:true}).first().waitFor();
    assert.equal(await page.evaluate(()=>window.scrollY),0);
    const source=page.locator(".cm-source");
    assert.equal(await source.innerText(),"Test comic");
    assert.equal(await source.getAttribute("title"),"test.safetensors");
    await fit();
    const original=await page.evaluate(()=>comic.book.key);
    for(const start of [6,30]) {
      await btn("Новая глава").click();
      await page.locator("#cm-idea").fill("Продолжение "+start);
      await page.locator(".cm-columns select").first().selectOption({label:"24"});
      await fit();
      await btn("Создать раскадровку").click();
      await page.waitForFunction(n=>comic.book?.planned===n && !comic.book.busy,start+24);
      assert.equal(await page.evaluate(()=>comic.slot),start);
      assert.equal(await page.evaluate(()=>comic.book.key),original);
      await visibleRow(".cm-panels",24);
      await fit();
    }
    await capture("chapters");
    await page.locator(".cm-sub select").selectOption("0");
    await page.waitForFunction(()=>comic.slot===0 && comic.line==="Время пошло!");
    await page.waitForFunction(()=>document.querySelector("#cm-photo")?.naturalWidth>0);
    await btn("Новая глава").click();
    await btn("Вернуться").click();
    assert.equal(await page.evaluate(()=>comic.book.planned),54);
    assert.deepEqual(errors,[]);
  } catch(e) {
    console.error((await page.locator("#main").innerText()).slice(0,420));
    throw e;
  }
}
(async()=>{const b=await chromium.launch();try{await check(b,true);await check(b,false);}finally{await b.close();}})()
  .catch(e=>{console.error(e);process.exitCode=1;});
