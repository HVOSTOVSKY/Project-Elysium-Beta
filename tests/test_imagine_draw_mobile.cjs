"use strict";
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3];
const values = new Map();
const timers = new Map();
const calls = [];
let now = 0, serial = 0;

async function advance(ms) {
  const until = now + ms;
  for (;;) {
    const first = [...timers].sort((a, b) => a[1].at - b[1].at)[0];
    if (!first || first[1].at > until) break;
    const [id, { at, fn }] = first;
    now = at;
    timers.delete(id);
    fn();
    await new Promise(setImmediate);
  }
  now = until;
}
const context = vm.createContext({
  AbortController,
  setTimeout(fn, delay) {
    timers.set(++serial, { at: now + delay, fn });
    return serial;
  },
  clearTimeout(id) { timers.delete(id); },
  localStorage: {
    getItem(k) {
      if (scenario === "storage") throw new Error("storage disabled");
      return values.get(k) ?? null;
    },
    setItem(k, v) {
      if (scenario === "storage") throw new Error("storage disabled");
      values.set(k, v);
    },
    removeItem: k => values.delete(k),
  },
  toast() {}, render() {}, haptic() {}, imBundleFlush() {}, imLoraSpec: () => "", $: () => null, clip: text => text, S: { tab: "home" },
  async api(route, query, body, signal) {
    const action = route === "studio" ? body.action : route;
    calls.push(action);
    if (scenario === "draw" || scenario === "edit") {
      if (action === "draw") return { job: "j2" };
      assert.equal(body.job, "j2");
      return { state: "ошибка", text: "failed" };
    }
    if (scenario === action && calls.filter(c => c === action).length === 1) {
      // The WebView never delivers this response, even if the server has finished.
      return new Promise((_, reject) => {
        signal?.addEventListener("abort", () => reject(new Error("timeout")), { once: true });
      });
    }
    if (action === "image") {
      if (scenario === "newer" || scenario === "denied") {
        // A second WebView saved its own job while this one was receiving its preview.
        context.imPending("j2");
        if (scenario === "denied") throw Object.assign(new Error("denied"), { status: 403 });
      }
      return { src: "preview" };
    }
    assert.equal(action, "job");
    assert.equal(body.job, "j1");
    return { state: "готово", path: "art.png", text: "ok" };
  },
});
vm.runInContext(script + "\nI.job = imPending('j1'); globalThis.state = I;", context);
async function check() {
  if (scenario === "sizes") {
    vm.runInContext(`
      I.job = null;
      I.cat = { models: [{ name: "red", sizes: [[1408, 2496]], auto_size: [768,1344],
                           example_size: [1408,2496] }] };
      Object.assign(IF, { model: "red", prompt: "Harbor", w: "832", h: "1216" });
    `, context);
    const frames = [];
    context.api = async (_, query, body) => {
      frames.push([body.width, body.height]);
      throw new Error("no renderer");
    };
    for (const size of ["", "example", "custom", "1:1", "quick"]) {
      context.imSize(size);
      await context.imDrawGo();
    }
    assert.deepEqual(frames, [["", ""], [1408,2496], [832,1216], [1856,1856], [768,768]]);
    context.imSize("example");
    vm.runInContext("I.cat.models[0].example_size = null", context);
    await context.imDrawGo();
    assert.equal(frames.length, 5);
    return;
  }
  if (scenario === "draw" || scenario === "edit") {
    vm.runInContext(`
      I.job = imPending(null, "j1");
      I.last = "previous.png";
      I.lastSrc = "previous-preview";
      I.cat = { models: [{ name: "demo" }] };
      IF.model = "demo";
      IF.prompt = QE.prompt = "Harbor";
      QE.photos = [{ id: "img1" }];
    `, context);
    await (scenario === "draw" ? context.imDrawGo() : context.qeGo());
    context.imPoll();
    await advance(5000);
    assert.deepEqual(calls, ["draw", "job"]);
    assert.equal(context.state.job, null);
    assert.equal(context.state.lastSrc, "");
    assert.equal(context.state.last, "", "actions refer to a hidden previous image");
    return;
  }
  context.imPoll();
  if (scenario === "controls") {
    for (let i = 0; i < 15; i++) {
      await advance(400);
      if (context.state.job) context.imPoll();
    }
    assert.deepEqual(calls, ["job", "image"], "control changes starved the status timer");
  }
  if (scenario === "job" || scenario === "image") {
    await advance(3000);
    assert.equal(context.state.last, "", "published a file without a preview");
    assert.equal(context.imPending(), "j1");
    context.imPoll();
    await advance(40000);
    assert.equal(calls.filter(c => c === scenario).length, 2, "no retry after a stalled request");
    assert.ok(!calls.includes("draw"));
  }
  if (scenario === "newer" || scenario === "denied" || scenario === "storage") {
    await advance(5000);
    assert.equal(context.state.job, null);
    if (scenario !== "storage") {
      assert.equal(context.imPending(), "j2", "old window discarded the newer job");
      assert.equal(context.state.last, scenario === "denied" ? "" : "art.png");
      return;
    }
  }
  assert.equal(context.state.job, null);
  assert.equal(context.state.lastSrc, "preview");
  assert.equal(context.state.last, "art.png");
  assert.equal(context.imPending(), null);
  assert.equal(timers.size, 0);
}
check().catch(e => { console.error(e); process.exitCode = 1; });
