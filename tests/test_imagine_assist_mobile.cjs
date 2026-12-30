"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

async function check(browser) {
  const page = await browser.newPage({ locale: "ru-RU", viewport: { width: 360, height: 760 } });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  let starts = 0, polls = 0;
  await page.route("**/*", async route => {
    const request = route.request();
    if (!request.url().startsWith(cfg.url)) return route.fulfill({ body: "", contentType: "application/javascript" });
    if (request.url().endsWith("/api/studio") && request.method() === "POST") {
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
  await page.addInitScript(init => {
    window.Telegram = { WebApp: { initData: init, initDataUnsafe: { user: { id: 72, language_code: "ru" } },
      ready() {}, expand() {}, isVersionAtLeast() { return false; } } };
  }, cfg.init);

  async function open() {
    await page.goto(cfg.url);
    await page.waitForFunction(() => S.me?.owner);
    await page.evaluate(() => { S.imgSeg = "draw"; go("imagine"); });
    await page.locator("#imPrompt").waitFor();
  }
  async function ask(text) {
    await page.locator(".ai-chip").click();
    await page.locator("#imAsk").fill(text);
    await page.locator('button[onclick="imAssistGo(false)"]').click();
    await page.waitForFunction(() => IF.assist?.job);
  }
  await open();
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
