"use strict";
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3];
const values = new Map();
function open() {
  const page = vm.createContext({
    localStorage: {
      getItem: k => values.get(k) ?? null,
      setItem: (k, v) => values.set(k, v),
    },
    clearTimeout() {}, toast() {}, render() {}, imLoraSpec: () => "",
    $: () => null, S: { tab: "home" },
  });
  vm.runInContext(script + "\nglobalThis.form = IF;", page);
  return page;
}
const writer = open();
const other = open();
const answer = { prompt: "A boat at sunset", negative: "fog" };
writer.form.assist = { job: "a".repeat(32), before: writer.imAssistSnapshot() };
writer.form.assistAsk = "Закат";
writer.imSave();
if (scenario === "preopen") {
  // The second WebView was already open before the request started.
  other.form.prompt = "Ночная гавань";
  other.imSave();
  const resumed = open();
  assert.equal(resumed.form.assist?.job, writer.form.assist.job, "lost prompt ticket");
  assert.equal(resumed.form.assistAsk, "Закат");
  resumed.imAssistFinish({ text: answer });
  const saved = open().form;
  assert.equal(saved.prompt, "Ночная гавань");
  assert.equal(saved.proposal.prompt, answer.prompt);
  assert.equal(saved.assist, undefined);
}
if (scenario === "completed") {
  const sleeping = open();
  writer.imAssistFinish({ text: answer });
  sleeping.form.size = "4:3";
  sleeping.imSave();
  const saved = open().form;
  assert.equal(saved.assist, undefined, "restored a finished ticket");
  assert.equal(saved.prompt, answer.prompt);
  assert.equal(saved.negative, answer.negative);
  assert.equal(saved.size, "4:3");
}
if (scenario === "resubmit") {
  // Another WebView opens an old dialog and tries to start a second generation.
  let sent = 0;
  Object.assign(other, {
    api: async () => { sent++; }, crypto: require("node:crypto").webcrypto,
    setTimeout: () => 1, closeSheet() {}, go() {},
  });
  other.imAssistGo(false, "Маяк").then(() => {
    assert.equal(sent, 0, "sent a competing request over a pending draft");
    assert.equal(open().form.assist.job, writer.form.assist.job);
    assert.equal(other.form.assist.job, writer.form.assist.job);
  }).catch(e => { console.error(e); process.exitCode = 1; });
}
if (scenario === "stale-apply") {
  writer.form.prompt = "Лодка";
  writer.imSave();
  writer.imAssistFinish({ text: answer });
  const sleeping = open();
  assert.equal(sleeping.form.proposal.prompt, answer.prompt);
  writer.imChoosePrompt(false);
  writer.form.prompt = "Другая идея";
  writer.imSave();
  sleeping.imChoosePrompt(true);
  assert.equal(open().form.prompt, "Другая идея", "applied a dismissed proposal");
  assert.equal(sleeping.form.proposal, undefined);
}
if (scenario === "favorites") {
  writer.form.prompt = "Лодка";
  writer.imSave();
  writer.imAssistFinish({ text: answer });
  other.form.favorites = ["Anima"];
  other.imSave();
  // Refresh first, then explicitly accept the proposal we have just seen.
  other.imChoosePrompt(true);
  assert.equal(other.form.proposal.prompt, answer.prompt);
  other.imChoosePrompt(true);
  const saved = open().form;
  assert.equal(saved.prompt, answer.prompt, "proposal blocked by JSON key order");
  assert.equal(saved.favorites[0], "Anima");
  assert.equal(saved.proposal, undefined);
}
if (scenario === "same-window") {
  writer.form.prompt = "Лодка";
  writer.imSave();
  writer.imAssistFinish({ text: answer });
  writer.form.favorites = ["Anima"];
  writer.imSave();
  writer.imChoosePrompt(true);
  assert.equal(open().form.prompt, answer.prompt, "same window needed two clicks");
}
if (scenario === "expired") {
  const timers = [];
  const ticket = writer.form.assist.job;
  Object.assign(writer, {
    mini: { reopen: "Refresh your login" },
    setTimeout: fn => timers.push(fn),
    api: async () => { throw Object.assign(new Error("expired"), { status: 401 }); },
  });
  writer.imAssistPoll();
  timers.shift()().then(() => {
    assert.equal(open().form.assist?.job, ticket, "discarded ticket on expiry");
    writer.imAssistPoll();
    assert.equal(timers.length, 0, "retried with expired credentials");
  }).catch(e => { console.error(e); process.exitCode = 1; });
}
