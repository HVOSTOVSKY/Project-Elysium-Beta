"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

async function check(browser) {
  const context = await browser.newContext({ locale: "ru-RU", viewport: { width: 360, height: 760 } });
  const page = await context.newPage();
  context.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  let starts = 0, polls = 0;
  await context.route("**/*", async route => {
    const request = route.request();
    if (!request.url().startsWith(cfg.url)) return route.fulfill({ body: "", contentType: "application/javascript" });
    if (cfg.scenario === "gateway" && request.url().endsWith("/api/studio") && request.method() === "POST") {
      const { action } = request.postDataJSON();
      if (action === "assist_start" && ++starts === 2) {
        // The server accepted the work but the initial acknowledgement was lost.
        const ack = await route.fetch();
        assert.equal(ack.status(), 200);
        return route.fulfill({ status: 524, body: "Timeout" });
      }
      if (action === "assist_status" && ++polls === 1) return route.fulfill({ status: 524, body: "Timeout" });
    }
    return route.continue();
  });
  await context.addInitScript(init => {
    window.Telegram = { WebApp: { initData: init, initDataUnsafe: { user: { id: 72, language_code: "ru" } },
      ready() {}, expand() {}, isVersionAtLeast() { return false; } } };
  }, cfg.init);

  async function open(tab = page) {
    await tab.goto(cfg.url);
    await tab.waitForFunction(() => S.me?.owner);
    await tab.evaluate(() => { S.imgSeg = "draw"; go("imagine"); });
    await tab.locator("#imPrompt").waitFor();
  }
  async function ask(text) {
    await page.locator(".ai-chip").click();
    await page.locator("#imAsk").fill(text);
    await page.locator('button[onclick="imAssistGo(false)"]').click();
    await page.waitForFunction(() => IF.assist?.job);
  }
  await open();
  if (cfg.scenario === "expired") {
    // The user comes back to an old WebView after losing the acknowledgement.
    const actions = [];
    await page.route("**/api/studio", async route => {
      const req = route.request();
      const { action, job } = req.postDataJSON();
      if (action === "assist_start") {
        actions.push([action, job]);
        const ack = await route.fetch();
        assert.equal(ack.status(), 200);
        return route.fulfill({ status: 524, body: "Timeout" });
      }
      if (action === "assist_status") {
        actions.push([action, job]);
        if (actions.length === 2) {
          return route.continue({ headers: { ...req.headers(), "x-telegram-init-data": cfg.expired } });
        }
      }
      return route.continue();
    });
    const expired = page.waitForResponse(r => r.url().endsWith("/api/studio") && r.status() === 401);
    await ask("Море");
    await page.locator("#imPrompt").fill("Мой вариант");
    await expired;
    await page.waitForFunction(() => !IF.assist || I.status.includes(mini.reopen));
    assert.equal(await page.evaluate(() => IF.assist?.job), actions[0][1], "lost ticket after login expired");
    await page.waitForFunction(() => document.querySelector("#imStatus")?.textContent.includes(mini.reopen));
    assert.ok(await page.locator(".ai-chip").isDisabled());
    await open();
    await page.locator("#imProposal").waitFor();
    assert.equal(await page.locator("#imPrompt").inputValue(), "Мой вариант");
    assert.match(await page.locator("#imProposal").textContent(), /harbor at sunset/);
    assert.deepEqual(actions.map(([op]) => op), ["assist_start", "assist_status", "assist_status"]);
    assert.equal(new Set(actions.map(([, job]) => job)).size, 1);
    assert.deepEqual(errors, []);
    return;
  }
  if (cfg.scenario === "controls") {
    // Choosing a frame size re-renders the form while the status timer is pending.
    await ask("Море");
    await page.evaluate(() => {
      const changes = setInterval(() => {
        if (!IF.assist) return clearInterval(changes);
        imSize(IF.size === "1:1" ? "3:4" : "1:1");
      }, 450);
    });
    await page.waitForFunction(() => !IF.assist, undefined, { timeout: 6000 });
    assert.equal(await page.locator("#imPrompt").inputValue(), "harbor at sunset");
    assert.deepEqual(errors, []);
    return;
  }
  if (cfg.scenario === "overlap") {
    // The old WebView receives the answer after the reopened one saved a new draft.
    let release;
    const hold = new Promise(resolve => { release = resolve; });
    await page.route("**/api/studio", async route => {
      if (route.request().postDataJSON()?.action === "assist_status") await hold;
      return route.continue();
    });
    await ask("Море");
    const other = await context.newPage();
    await open(other);
    await other.locator("#imPrompt").fill("Из второго окна");
    await other.close();
    release();
    await page.waitForFunction(() => !IF.assist);
    await open();
    assert.equal(await page.locator("#imPrompt").inputValue(), "Из второго окна");
    assert.match(await page.locator("#imProposal").textContent(), /harbor at sunset/);
    assert.deepEqual(errors, []);
    return;
  }
  if (cfg.scenario === "stalled") {
    // The server completed both requests but the WebView never received the responses.
    await page.evaluate(() => {
      const fetch = window.fetch.bind(window);
      window.attempts = [];
      window.fetch = async (url, options) => {
        const response = await fetch(url, options);
        if (url !== "/telegram/api/studio" || !options?.body) return response;
        const { action, job } = JSON.parse(options.body);
        if (!action.startsWith("assist_")) return response;
        window.attempts.push({ action, job });
        if (window.attempts.length <= 2) {
          await new Promise((_, reject) => {
            const abort = () => reject(new DOMException("No response", "AbortError"));
            if (options.signal?.aborted) abort();
            else options.signal?.addEventListener("abort", abort, { once: true });
          });
        }
        return response;
      };
    });
    await ask("Море");
    await page.waitForFunction(() => window.attempts.length === 1);
    await page.locator("#imPrompt").fill("Свой текст");
    await page.locator("#imProposal").waitFor({ timeout: 42000 });
    assert.equal(await page.locator("#imPrompt").inputValue(), "Свой текст");
    const attempts = await page.evaluate(() => window.attempts);
    assert.deepEqual(attempts.map(r => r.action), ["assist_start", "assist_status", "assist_status"]);
    assert.equal(new Set(attempts.map(r => r.job)).size, 1);
    assert.deepEqual(errors, []);
    return;
  }
  const timeout = page.waitForResponse(response => response.status() === 524);
  await ask("Море");
  await timeout;
  await open();
  await page.waitForFunction(() => document.querySelector("#imPrompt")?.value === "harbor at sunset");
  assert.equal(await page.evaluate(() => IF.negative), "fog");
  await ask("Маяк");
  await page.locator("#imPrompt").fill("Свой текст");
  await page.locator("#imProposal").waitFor();
  assert.equal(await page.locator("#imPrompt").inputValue(), "Свой текст");
  await page.locator("#imProposal summary").click();
  await page.locator("#imProposal button").first().click();
  await page.waitForFunction(() => document.querySelector("#imPrompt")?.value === "harbor at sunset");
  assert.equal(starts, 2);
  assert.ok(polls >= 3);
  assert.deepEqual(errors, []);
}
(async () => {
  const browser = await chromium.launch();
  try { await check(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
