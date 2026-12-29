// Browser layout check
//
// Measure the rendered page to catch clipping and overflow
//
// Run node qa.mjs with the HTML file path
//
// Check each input file independently
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join } from 'node:path';
import { pathToFileURL } from 'node:url';
const args = process.argv.slice(2);
const shotsAt = args.indexOf('--shots');
const shots = shotsAt >= 0 ? args.splice(shotsAt, 2)[1] : '';
const files = args.filter(a => /\.html$/i.test(a));
if (!files.length || files.length !== args.length || (shotsAt >= 0 && !shots)) {
  console.error('Usage: node qa.mjs [--shots output-directory] deck.html [other.html ...]');
  process.exit(2);
}
const profile = mkdtempSync(join(tmpdir(), 'deck-qa-'));
process.on('exit', () => { try { rmSync(profile, { recursive: true, force: true }); } catch {} });

if (shots) mkdirSync(shots, { recursive: true });
const CHROME = process.env.CHROME || 'google-chrome-stable';
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function browser() {
  const proc = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0',
    '--no-first-run', '--no-default-browser-check', '--hide-scrollbars',
    `--user-data-dir=${profile}`, 'about:blank'],
    { stdio: 'ignore' });
  let launchError;
  proc.once('error', err => {launchError = err});
  for (let i = 0; i < 50; i++) {
    if (launchError) throw new Error('Cannot start Chrome. Set CHROME to a browser executable.', {cause: launchError});
    if (proc.exitCode !== null || proc.signalCode) break;
    try {
      const port = Number(readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0]);
      if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Waiting for the browser port');
      const list = await (await fetch(`http://127.0.0.1:${port}/json`, {signal: AbortSignal.timeout(1000)})).json();
      const page = list.find(t => t.type === 'page');
      if (page) return { proc, ws: page.webSocketDebuggerUrl };
    } catch { /* Server still starting */ }
    await sleep(200);
  }
  proc.kill(); throw new Error('Chrome did not start. Check the CHROME executable and browser settings.');
}

function client(url) {
  const ws = new WebSocket(url);
  let id = 0; const wait = new Map(); const events = [];
  ws.onmessage = m => {
    const msg = JSON.parse(m.data);
    if (msg.id && wait.has(msg.id)) { wait.get(msg.id)(msg); wait.delete(msg.id); }
    else if (msg.method) events.push(msg);
  };
  const ready = new Promise(r => { ws.onopen = r; });
  const send = (method, params = {}) => new Promise(r => {
    const n = ++id; wait.set(n, r); ws.send(JSON.stringify({ id: n, method, params }));
  });
  return { ready, send, events, close: () => ws.close() };
}

const PROBE = `(() => {
  const out = {};
  const root = document.documentElement;
  out.scroll = root.scrollWidth - innerWidth;
  // Long words in large headings can overflow their text boxes.
  out.overflow = [...document.querySelectorAll('h1,h2,h3,p,li,.display-xl')]
    .filter(el => el.scrollWidth > el.clientWidth + 2 && getComputedStyle(el).overflowX === 'visible'
      && el.clientWidth > 0)
    .slice(0, 5).map(el => el.tagName + ': ' + el.textContent.trim().slice(0, 40));
  const used = new Set();
  document.querySelectorAll('body *').forEach(el => {
    getComputedStyle(el).fontFamily.split(',').forEach(f => used.add(f.trim().replace(/["']/g, '')));
  });
  out.fontsFailed = [...document.fonts].filter(f => f.status === 'error')
    .map(f => f.family.replace(/["']/g, ''));
  out.fontsUnused = [...new Set([...document.fonts].map(f => f.family.replace(/["']/g, '')))]
    .filter(f => !used.has(f));
  // Detect silent fallback to system fonts when the typeface lacks Cyrillic glyphs.
  const covers = r => r.split(',').some(p => {
    const m = p.trim().match(/U\\+([0-9A-F]+)(?:-([0-9A-F]+))?/i);
    if (!m) return false;
    const a = parseInt(m[1], 16), b = m[2] ? parseInt(m[2], 16) : a;
    return a <= 0x0430 && 0x0430 <= b;
  });
  const fams = {};
  [...document.fonts].forEach(f => {
    const k = f.family.replace(/["']/g, '');
    fams[k] = fams[k] || covers(f.unicodeRange || 'U+0-10FFFF');
  });
  out.noCyrillic = /[а-яё]/i.test(document.body.innerText || '')
    ? Object.keys(fams).filter(k => !fams[k] && used.has(k)) : [];
  out.textLength = (document.body.innerText || '').trim().length;
  out.canvases = [...document.querySelectorAll('canvas')]
    .filter(c => c.width === 300 && c.height === 150).length;
  return JSON.stringify(out);
})()`;

async function check(file, b) {
  const c = client(b.ws); await c.ready;
  await c.send('Runtime.enable'); await c.send('Log.enable'); await c.send('Page.enable');
  const report = { file: basename(file), widths: {} };
  for (const width of [1440, 390]) {
    await c.send('Emulation.setDeviceMetricsOverride',
      { width, height: width === 390 ? 844 : 900, deviceScaleFactor: 1, mobile: width < 500 });
    c.events.length = 0;
    const navigation = await c.send('Page.navigate', { url: pathToFileURL(file).href });
    if (navigation.error || navigation.result?.errorText) {
      throw new Error('Cannot load ' + report.file + ': ' + (navigation.error?.message || navigation.result.errorText));
    }
    await sleep(2500);
    // Scroll through the page to trigger deferred content before measuring
    await c.send('Runtime.evaluate', { expression:
      'window.scrollTo(0, document.body.scrollHeight); ' +
      'document.querySelectorAll(".rv,[data-scroll-anim]").forEach(e=>e.classList.add("on"))' });
    await sleep(900);
    await c.send('Runtime.evaluate', { expression: 'window.scrollTo(0,0)' });
    await sleep(400);
    const got = await c.send('Runtime.evaluate', { expression: PROBE, returnByValue: true });
    if (typeof got.result?.result?.value !== 'string') throw new Error('Layout probe failed for ' + report.file);
    const probe = JSON.parse(got.result.result.value);
    const errors = c.events.filter(e =>
      e.method === 'Runtime.exceptionThrown' ||
      (e.method === 'Runtime.consoleAPICalled' && e.params.type === 'error') ||
      (e.method === 'Log.entryAdded' && e.params.entry.level === 'error'
        && !/fonts\.g|favicon/.test(e.params.entry.url || '')))
      .map(e => (e.params.exceptionDetails?.exception?.description ||
        e.params.exceptionDetails?.text || e.params.entry?.text ||
        (e.params.args || []).map(a => a.value).join(' ') || '').slice(0, 160));
    if (shots) {
      const shot = await c.send('Page.captureScreenshot', { format: 'png' });
      const { writeFileSync } = await import('node:fs');
      writeFileSync(`${shots}/${basename(file, '.html')}-${width}.png`,
        Buffer.from(shot.result.data, 'base64'));
    }
    report.widths[width] = { ...probe, errors };
  }
  c.close();
  const bad = [];
  for (const [w, r] of Object.entries(report.widths)) {
    if (r.scroll > 1) bad.push(`${w}: horizontal overflow ${r.scroll}px`);
    if (r.overflow?.length) bad.push(`${w}: text exceeds its container — ${r.overflow.join(' | ')}`);
    if (r.errors?.length) bad.push(`${w}: errors — ${r.errors.join(' | ')}`);
    if (r.fontsFailed?.length) bad.push(`${w}: fonts failed to load — ${r.fontsFailed.join(', ')}`);
    if (r.canvases) bad.push(`${w}: canvas still uses its default size (300×150)`);
    if ((r.textLength || 0) < 40) bad.push(`${w}: page is almost empty`);
  }
  const noCyr = report.widths[1440]?.noCyrillic || [];
  if (noCyr.length) bad.push(`missing Cyrillic coverage: ${noCyr.join(', ')}`);
  const unused = report.widths[1440]?.fontsUnused || [];
  if (unused.length) bad.push(`unused fonts: ${unused.join(', ')}`);
  return { file: report.file, ok: bad.length === 0, problems: bad };
}

const b = await browser();
let failed = 0;
try {
  for (const f of files) {
    const r = await check(f, b);
    if (!r.ok) failed++;
    console.log((r.ok ? 'OK   ' : 'FAIL ') + r.file + (r.ok ? '' : '\n  - ' + r.problems.join('\n  - ')));
  }
} finally { b.proc.kill(); }
process.exit(failed ? 1 : 0);
