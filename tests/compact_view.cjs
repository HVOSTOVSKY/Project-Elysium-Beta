// Check computed layout in Chromium. All requests are served from the checkout.
const { chromium } = require("playwright");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const config = JSON.parse(fs.readFileSync(0,"utf8"));
const mini = config.surface === "mini";
const assets = config.root + (mini ? "/miniapp/static/" : "/local_web/static/");
const tabs = ["Главная","Игра","Студия","Память","Ещё"].map((name,i) =>
  `<button class="${i===2?"on":""}"><svg class="i"></svg><span>${name}</span></button>`).join("");
const shell = `<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
 ${["app","game","comics"].map(name=>`<link rel="stylesheet" href="/static/${name}.css">`).join("")}
 <body><div class="sky"></div><header class="top"><h1>Студия</h1><span class="chip dot live">Элиза свободна</span></header>
 <main><div class="view"><div class="seg imagine-tabs"><button>Рисовать</button><button>Галерея</button><button class="on">Комиксы</button></div>
 <div class="comic"><div class="cm-head"><h2>Маяк на краю бухты</h2><button class="btn ghost small">Назад</button></div>
 <div class="cm-body"><label>Идея главы<textarea class="field">На рассвете зажигается старый маяк.</textarea></label>
 <div class="cm-columns"><label>Кадры<select class="field"><option>12</option></select></label>
 <label>На странице<select class="field"><option>4</option></select></label></div>
 <label>Модель<select class="field"><option>Qwen Image 2.1</option></select></label>
 <button class="btn wide">Создать главу</button></div></div>
 <div class="card"><button class="btn small">Сохранить</button></div></div></main>
 <nav class="tabs">${tabs}</nav></body></html>`;
(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport:{width:360,height:760}});
    page.setDefaultTimeout(5000);
    await page.route("**/*", r => {
      const path = new URL(r.request().url()).pathname;
      if(path==="/") return r.fulfill({contentType:"text/html", body:mini ? shell : config.html});
      if(/^\/static\/(fonts\/)?[\w.-]+\.(css|woff2)$/.test(path))
        return r.fulfill({path:assets+path.slice(8)});
      return r.fulfill({json:{messages:[],revision:0,runtime:{},model:{},mark:0}});
    });
    await page.goto("http://localhost/");
    await page.evaluate(()=>document.fonts.ready);
    await page.waitForTimeout(700);
    for (const width of [360,320,768]) {
      await page.setViewportSize({width,height:760});
      if (mini) {
        assert.equal(await page.locator(".top h1").innerText(), "Студия");
        assert.equal(await page.locator(".view .card").evaluate(e=>getComputedStyle(e).animationName),"none","cards must not replay the entrance of the view");
        assert.ok(await page.locator(".seg button").first().evaluate(e=>e.offsetHeight >= 44),"compact touch target");
      } else {
        await page.evaluate(()=>{
          const box = document.querySelector("#chatlog");
          box.parentNode.classList.remove("empty");
          const markdown = ["|Синтезатор".repeat(16), "|---".repeat(16), "|Звук".repeat(16)].join("\n");
          box.innerHTML = '<div class="bubble her"><div class="text">' + md(markdown) + '</div></div>';
        });
        assert.ok(await page.locator(".table-scroll").evaluate(e=>e.scrollWidth>e.clientWidth && getComputedStyle(e).overflowX==="auto"), "wide table must scroll independently");
      }
      assert.ok(await page.evaluate(()=> document.documentElement.scrollWidth<=innerWidth),"viewport overflow");
    }
    await page.setViewportSize({width:320,height:380});
    if (!mini) {
      const input = page.locator("#say");
      await input.fill("Шаг".repeat(400));
      await input.press("Control+End");
      assert.ok(await input.evaluate(e=>e.scrollHeight>e.clientHeight && e.scrollTop>0 && e.scrollWidth<=e.clientWidth+1));
    }
    await page.emulateMedia({reducedMotion:"reduce"});
    const target = page.locator(mini?".btn.wide":"#chatgo");
    await target.focus();
    assert.ok(await target.evaluate(el=>getComputedStyle(el).transitionDuration==="0s"));
    await target.hover();
    await page.mouse.down();
    assert.equal(await target.evaluate(el=>getComputedStyle(el).transform),"none");
    await page.mouse.move(1,1);
    await page.mouse.up();
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
