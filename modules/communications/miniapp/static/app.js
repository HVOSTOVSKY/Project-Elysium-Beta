/* Elysium navigation and screens in Telegram */
"use strict";

const tg = window.Telegram?.WebApp;
document.title = mini.brand;
document.getElementById("title").textContent = mini.brand;
document.getElementById("tabs").setAttribute("aria-label", mini.tabs);
document.querySelector("#playerDock button").setAttribute("aria-label",mini.close_player);
const init = tg?.initData || "";

/* Reuse desktop icon paths. */
const ICON = {
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4M8 22h8",
  home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z",
  game: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9",
  play: "M6 4l13 8-13 8z",
  music: "M9 17V5l11-2v12M9 9l11-2M9 17a3 3 0 1 1-6 0 3 3 0 0 1 6 0M20 15a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  image: "M4 5h16v14H4zM4 16l5-5 4 4 2-2 5 5M15.5 8.5h.01",
  memory: "M5 4h11l3 3v13H5zM9 9h6M9 13h6M9 17h4",
  system: "M15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1",
  more: "M4 7h16M4 12h16M4 17h10",
  tasks: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
  skills: "M12 3l2.5 5.5L20 9l-4 4 1 6-5-3-5 3 1-6-4-4 5.5-.5z",
  journal: "M4 19V5M4 19h16M8 15l3-4 3 2 5-6",
  palette: "M12 21a9 9 0 1 1 9-9c0 2-1.5 3-3.5 3H15a2 2 0 0 0-1.4 3.4A1.7 1.7 0 0 1 12 21zM7.5 11h.01M10 7.5h.01M14.5 7.5h.01",
  key: "M15 9a4 4 0 1 1-3.5 6L4 22v-3h3v-3h3l1.5-1.5A4 4 0 0 1 15 9zM16.5 7.5h.01",
  sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z",
  chev: "M9 6l6 6-6 6",
  close: "M6 6l12 12M18 6L6 18",
  shirt: "M8 4l4 2 4-2 4 3-2 4h-2v9H8v-9H6L4 7z",
  potion: "M9 3h6M10 3v5l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3",
  bag: "M5 8h14l-1 12H6zM9 8V6a3 3 0 0 1 6 0v2",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  sword: "M14.5 4H20v5.5L9 20.5 3.5 15zM6 13l5 5",
  pin: "M12 21s7-6.2 7-11a7 7 0 0 0-14 0c0 4.8 7 11 7 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  refresh: "M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7",
  copy: "M8 8h12v12H8zM4 16V4h12",
  power: "M12 3v8M6.3 7.3a8 8 0 1 0 11.4 0",
  check: "M5 12l5 5 9-10",
  clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
  chip: "M7 7h10v10H7zM9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4",
  send: "M4 12l16-8-6 16-2.5-6.5zM11.5 13.5L20 4",
  eye: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  moon: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z",
  seat: "M6 10V5h12v5M5 10h14v4H5zM7 14v6M17 14v6",
  layers: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5",
  download: "M12 4v11M7 10l5 5 5-5M5 20h14",
  search: "M10.5 18a7.5 7.5 0 1 1 0-15 7.5 7.5 0 0 1 0 15zM16 16l5 5",
  plus: "M12 5v14M5 12h14",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
  news: "M5 4h12v16H5zM17 8h2v10a2 2 0 0 1-2 2M8 8h6M8 12h6M8 16h4",
};
const icon = (name, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[name] || ""}"/></svg>`;
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const J = (x) => esc(JSON.stringify(x));
const $ = (sel, root = document) => root.querySelector(sel);
const has = (v) => { try { return !!tg?.isVersionAtLeast?.(v); } catch (_) { return false; } };
const haptic = (kind) => { if (!has("6.1")) return; try { kind === "tap" ? tg?.HapticFeedback?.selectionChanged() : tg?.HapticFeedback?.notificationOccurred(kind); } catch (_) { /* Legacy client */ } };

/* Eliza connection */
async function api(name, params = {}, body = null, signal = undefined) {
  const q = new URLSearchParams(params).toString();
  const opt = { headers: { "X-Telegram-Init-Data": init }, signal };
  if (body !== null) { opt.method = "POST"; opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(`/telegram/api/${name}${q ? "?" + q : ""}`, opt); }
  catch (_) { throw new Error(mini.network); }
  let j = {};
  try { j = await r.json(); }
  catch (_) {
    if (r.ok) throw new Error(mini.retry_read);
  }
  if (j === null || typeof j !== "object") throw new Error(mini.read_failed);
  if (!r.ok) throw Object.assign(new Error(j.error || `${esc(mini.http_error)} ${r.status}`), { status: r.status });
  return j;
}

document.addEventListener("keydown", (event) => {
  if (!["Enter", " "].includes(event.key)) return;
  const target = event.target.closest('[role="button"][tabindex="0"]');
  if (!target || event.target.closest("button, input, textarea, select, a")) return;
  event.preventDefault();
  target.click();
});

function toast(text, err = false) {
  document.querySelectorAll(".toast").forEach((t) => t.remove());  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.setAttribute("role", err ? "alert" : "status");
  t.textContent = text;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), err ? 4200 : 2600);
  haptic(err ? "error" : "success");
}

/* Match the five desktop palettes. */
const PALS = [[mini.dusk, "#7c4dff", "#e0709a"], [mini.garnet, "#b3264e", "#ff7a59"], [mini.lagoon, "#0fa3a3", "#ff9e7a"],
  [mini.frost, "#4a78ff", "#b79cff"], [mini.pearl, "#c9b2ff", "#ffc1d3"]];
const BG = ["#0e0a1c", "#160810", "#051317", "#0a1020", "#f4eff7"];
function setPal(n, save = true) {
  n = Math.max(0, Math.min(4, Number(n) || 0));
  document.documentElement.dataset.pal = String(n);
  S.pal = n;
  try { if (has("6.1")) { tg.setHeaderColor(BG[n]); tg.setBackgroundColor(BG[n]); } if (has("7.10")) tg.setBottomBarColor(BG[n]); } catch (_) { /* Legacy client */ }
  drawStars();
  if (save) {
    try { localStorage.setItem("ely.pal", String(n)); } catch (_) { /* Private mode */ }
    if (has("6.9")) try { tg.CloudStorage.setItem("pal", String(n)); } catch (_) { /* Cloud unavailable */ }
  }
}
function loadPal() {
  let local = null;
  try { local = localStorage.getItem("ely.pal"); } catch (_) { /* Private mode */ }
  if (local !== null) setPal(local, false);
  if (has("6.9")) try { tg.CloudStorage.getItem("pal", (e, v) => { if (!e && v !== null && v !== "" && v !== String(S.pal)) setPal(v, false); }); } catch (_) { /* Cloud unavailable */ }
}

/* Draw stars once to avoid a continuous animation loop. */
function drawStars() {
  const c = $("#stars"); if (!c) return;
  const dpr = Math.min(2, window.devicePixelRatio || 1), w = innerWidth, h = innerHeight;
  c.width = w * dpr; c.height = h * dpr; c.style.width = w + "px"; c.style.height = h + "px";
  const g = c.getContext("2d"); g.scale(dpr, dpr);
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const ink = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim() || "#fff";
  const n = Math.round((w * h) / 5200);
  for (let i = 0; i < n; i++) {
    const x = rnd() * w, y = rnd() * h, r = rnd() < 0.08 ? 1.3 : 0.4 + rnd() * 0.7;
    g.globalAlpha = 0.25 + rnd() * 0.6; g.fillStyle = ink;
    g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fill();
  }
}

/* State and sections */
const S = { pal: 0, tab: "home", sub: null, me: null, state: null, game: null, party: null,
  memSeg: "facts", memQ: "", imgSeg: "draw", veil: true };
try { S.veil = localStorage.getItem("ely.veil") !== "0"; } catch (_) { /* Private mode */ }

const TABS = () => [
  ["home", mini.home, "home"], ["studio", mini.studio, "layers"], ["game", mini.game, "game"],
  ["memory", mini.memory, "memory"], ["more", mini.more, "more"],
];
const TITLES = { studio: mini.studio, voice: mini.voice, home: mini.brand, game: mini.game, imagine: mini.images, music: mini.music, memory: mini.memory, more: mini.more };

function renderTabs() {
  const nav = $("#tabs");
  nav.hidden = false;
  const active = studioChild(S.tab) ? "studio" : S.tab;
  nav.innerHTML = TABS().map(([id, name, ic]) => `<button data-tab="${id}" class="${active === id ? "on" : ""}" ${active === id ? 'aria-current="page"' : ""}>${icon(ic)}<span>${name}</span></button>`).join("");
  nav.onclick = (e) => { const b = e.target.closest("button"); if (b) go(b.dataset.tab); };
}

function setStatus() {
  const st = $("#status"), e = S.me?.eliza || {};
  st.className = "chip dot " + (e.alive ? "live" : "off");
  st.innerHTML = e.alive ? (e.profile ? `<b>${esc(e.profile)}</b>` : `<b>${esc(mini.online)}</b>`) : `<b>${esc(mini.offline)}</b>`;
}

function go(tab, sub = null) {
  if (tab === "imagine" && S.tab !== tab) I.refresh = true;
  if (S.tab !== tab || S.sub !== sub) haptic("tap");
  S.tab = tab; S.sub = sub; document.body.classList.remove("hide-top");
  $("#title").textContent = sub ? SUBTITLE[sub] || TITLES[tab] : TITLES[tab];
  renderTabs();
  backBtn(!!sub || studioChild(tab));
  window.scrollTo({ top: 0 });
  $("#main").focus({ preventScroll: true });
  render();
}

let viewEpoch = 0;
async function render() {
  const epoch = ++viewEpoch;
  afterHooks = [];
  const main = $("#main");
  main.setAttribute("aria-busy", "true");
  const view = { home: viewHome, studio: viewStudio, voice: viewVoice, game: viewGame, imagine: viewImagine, music: () => viewMusic(), memory: viewMemory, more: viewMore }[S.tab];
  const slow = setTimeout(() => { if(epoch !== viewEpoch) return; main.innerHTML = `<div class="view"><div class="skel"></div><div class="skel"></div><div class="skel" style="height:200px"></div></div>`; }, 150);
  try { const html = await view(); clearTimeout(slow); if(epoch !== viewEpoch) return; main.innerHTML = `<div class="view">${html}</div>`; }
  catch (e) { clearTimeout(slow); if(epoch !== viewEpoch) return; main.innerHTML = `<div class="view">${emptyBox("refresh", esc(e.message))}<button class="btn ghost wide" onclick="render()">${icon("refresh")}${esc(mini.retry)}</button></div>`; }
  main.setAttribute("aria-busy", "false");
  after();
}
let afterHooks = [];
function after() { const hooks = afterHooks; afterHooks = []; hooks.forEach((f) => f()); }
const emptyBox = (ic, text) => `<div class="empty">${icon(ic)}<div>${text}</div></div>`;

/* Home */
function hello() {
  const h = new Date().getHours();
  return h < 5 ? mini.night : h < 12 ? mini.morning : h < 18 ? mini.afternoon : h < 23 ? mini.evening : mini.night;
}
function workCards(me, labelsPack = globalThis.mini) {
  if (!me.owner || !me.work?.length) return "";
  const labels = { active: labelsPack?.active ?? "В работе", paused: labelsPack?.paused ?? "На паузе", blocked: labelsPack?.blocked ?? "Нужна помощь",
    done: labelsPack?.work_done ?? "Выполнено", abandoned: labelsPack?.work_abandoned ?? "Закрыто" };
  const current = [], history = [];
  for (const w of me.work) {
    const closed = ["done", "abandoned"].includes(w.status);
    const complete = w.total > 0 && w.done === w.total && !w.next;
    const button = (op, label, kind = "ghost") =>
      `<button type="button" class="btn small ${kind}" onclick="workAction(${Number(w.id)},'${op}',this)">${esc(label)}</button>`;
    const actions = closed ? button("delete", labelsPack?.work_delete ?? "Удалить", "danger") :
      (w.status === "active" ? button("pause", labelsPack?.work_pause ?? "На паузу") : button("resume", labelsPack?.work_resume ?? "Продолжить", complete ? "ghost" : "")) +
      (complete ? button("finish", labelsPack?.work_finish ?? "Завершить", "") : button("cancel", labelsPack?.work_cancel ?? "Закрыть"));
    (closed ? history : current).push(`<article>
      <div class="row between"><strong>${esc(labels[w.status])}</strong>
        <span class="num">${Number(w.done)} / ${Number(w.total)}</span></div>
      <h3>${esc(w.title)}</h3>
      ${closed ? "" : `<progress max="${Math.max(1, w.total)}" value="${Number(w.done)}" aria-label="${esc(labelsPack?.steps ?? "Выполнено этапов")}"></progress>
        <p class="muted">${w.next ? esc(labelsPack?.next ?? "Дальше · ") + esc(w.next) : esc(labelsPack?.checking ?? "Проверка результата")}</p>`}
      <div class="work-actions">${actions}</div></article>`);
  }
  return `<section class="card work-list"><div class="row between"><span class="eyebrow">${esc(labelsPack?.assignments ?? "Поручения Элизе")}</span>
    <button type="button" class="btn ghost small" onclick="render()">${esc(labelsPack?.refresh ?? "Обновить")}</button></div>
    ${current.join("")}${history.length ? `<details ${!current.length || me.showHistory ? "open" : ""}>
      <summary>${esc(labelsPack?.work_finished ?? "Завершённые")} · ${history.length}</summary>${history.join("")}</details>` : ""}</section>`;
}

async function workAction(id, action, button) {
  const w = S.me?.work?.find(item => item.id === id);
  if (!w || button.disabled) return;
  const questions = {
    finish: mini.work_confirm_finish,
    cancel: mini.work_confirm_cancel,
    delete: mini.work_confirm_delete,
  };
  const controls = button.closest("article").querySelectorAll("button");
  controls.forEach(b => b.disabled = true);
  try {
    if (questions[action] && !await confirmAsk(`${questions[action]} «${w.title}»?`)) return;
    const result = await api("work", {}, { id, action, status: w.status });
    toast(result.result);
    if (S.tab === "home" && button.isConnected) {
      const home = await api("home");
      home.showHistory = !!questions[action] || !!$(".work-list details[open]");
      S.me = home;
      if (button.isConnected) button.closest(".work-list").outerHTML = workCards(home, mini);
    }
  } catch (err) {
    toast(err.message, true);
    if (button.isConnected) render();
  } finally {
    controls.forEach(b => b.disabled = false);
  }
}

async function viewHome() {
  const me = S.firstHome || await api("home"); S.firstHome=null; S.me=me;
  setStatus(); renderTabs();
  let html = `<section class="hello"><h2>${hello()},<br><em>${esc(me.name || mini.friend)}</em></h2>
    <p>${me.eliza.alive ? mini.online_note : mini.offline_note}</p></section>`;
  const tools = toolsGrid();
  if (tools) html += tools + queueBox();
  else {
    html += `<div class="tools-grid">
      ${installed("game") ? `<button onclick="go('game')">${icon("game")}<strong>${esc(miniGame[0])}</strong><small>${esc(miniGame[1])}</small></button>` : ""}
      <button onclick="go('memory')">${icon("memory")}<strong>${esc(mini.memory)}</strong><small>${esc(mini.search_memory)}</small></button>
      <button onclick="go('more','tasks')">${icon("tasks")}<strong>${esc(mini.tasks)}</strong><small>${esc(mini.reminders)}</small></button>
    </div>`;
  }
  html += workCards(me, mini);
  if (me.party) {
    html += `<button type="button" class="card tap" onclick="openParty(${J(me.party.key)})"><span class="eyebrow">${esc(mini.last_party)}</span>
      <h2>${esc(me.party.title)}</h2>${me.party.hero ? `<p class="muted">${esc(mini.hero)} ${esc(me.party.hero)}</p>` : ""}
      ${me.party.here ? `<div class="chips"><span class="chip">${icon("pin")}${esc(me.party.here)}</span></div>` : ""}
      <div class="row between party-resume" style="margin-top:12px"><span class="faint">${esc(clip(me.party.scene, 90))}</span>
      <span class="btn small">${me.owner ? mini.play : mini.sheet}</span></div></button>`;
    if (me.owner && typeof G !== "undefined" && !G.key) G.key = me.party.key;
  }
  if (me.owner) {
    const t = me.today || {}, v = me.vram;
    const pct = v ? Math.round((v.used_mb / Math.max(1, v.total_mb)) * 100) : 0;
    html += `<div class="grid2">
      <div class="card"><span class="eyebrow">${esc(mini.today)}</span><div class="big num">${t.turns ?? 0}</div>
        <p class="faint">${esc(mini.messages)} ${t.sessions ?? 0}</p>
        ${t.waiting ? `<p style="margin-top:8px"><button type="button" class="chip warn" onclick="S.memSeg='wait';go('memory')">${esc(mini.pending)} ${t.waiting}</button></p>` : ""}</div>
      <div class="card"><span class="eyebrow">${esc(mini.machine)}</span>${v ? `<div class="row">${ring(pct)}<div><div class="num" style="font-weight:600">${(v.used_mb / 1024).toFixed(1)} ${esc(mini.gb)}</div><p class="faint">${esc(mini.video_memory)} ${(v.total_mb / 1024).toFixed(0)}</p></div></div>` : `<p class="faint">${esc(mini.no_memory)}</p>`}</div>
    </div>`;
    if (installed("imagine")) {
    const pics = me.pictures || [];
    html += `<div class="card"><div class="row between"><span class="eyebrow">${esc(mini.pictures)}</span>
      <button class="btn small ghost" onclick="S.imgSeg='gallery';go('imagine')">${esc(mini.all)}</button></div>
      ${pics.length ? `<div class="thumbs ${S.veil ? "veiled" : ""}">${pics.slice(0, 3).map((p) => thumbCell(p.path)).join("")}</div>` : `<p class="faint">${esc(mini.no_drawings)}</p>`}
      <button class="btn wide" style="margin-top:12px" onclick="S.imgSeg='draw';go('imagine')">${icon("sparkle")}${esc(mini.draw)}</button></div>`;
    afterHooks.push(loadThumbs);
    }
  }
  html += `<div class="card"><span class="eyebrow">${esc(mini.help)}</span>
    <p class="muted">${esc(mini.help_text)}${me.owner ? mini.more_tools : ""}.</p></div>`;
  return html;
}
const clip = (s, n) => { s = String(s || ""); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
function ring(pct) {
  const r = 30, c = 2 * Math.PI * r;
  return `<svg class="ring" viewBox="0 0 76 76"><circle class="bgc" cx="38" cy="38" r="${r}"/>
    <circle class="fg" cx="38" cy="38" r="${r}" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - pct / 100)}" transform="rotate(-90 38 38)"/>
    <text x="38" y="43" text-anchor="middle">${pct}%</text></svg>`;
}

/* Load and cache thumbnails one at a time. */
const thumbCache = new Map();
const thumbCell = (path) => `<button type="button" class="ph" data-path="${esc(path)}" onclick="openImage(this.dataset.path)"><img alt=""></button>`;
function loadThumbs() {
  const cells = [...document.querySelectorAll(".ph[data-path]")].filter((c) => !c.classList.contains("loaded"));
  const io = "IntersectionObserver" in window ? new IntersectionObserver((list) => {
    list.forEach((en) => { if (en.isIntersecting) { io.unobserve(en.target); fillThumb(en.target); } });
  }, { rootMargin: "200px" }) : null;
  cells.forEach((c) => (io ? io.observe(c) : fillThumb(c)));
}
async function fillThumb(cell) {
  const path = cell.dataset.path;
  try {
    if (!thumbCache.has(path)) thumbCache.set(path, (await api("thumb", { path })).src);
    const img = cell.querySelector("img");
    img.onload = () => { img.classList.add("ok"); cell.classList.add("loaded"); };
    img.src = thumbCache.get(path);
  } catch (_) { cell.classList.add("loaded"); }
}

/* Game */
function openParty(key) {
  S.party = key; closeSheet(true);
  if (S.me?.owner && typeof G !== "undefined" && G.key !== key) { G.key = key; G.hero = ""; G.state = null; }
  go("game");
}
async function viewGame() {
  if (!installed("game")) return emptyBox("game",esc(mini.game_disabled));
  afterHooks.push(() => gameView(S.party || '').catch(e => toast(e.message, true)));
  return '<div id="view"></div>';
}
async function gameAct(body, btn) {
  if (body.action === "drop" && btn && !btn.classList.contains("armed")) {
    btn.classList.add("armed"); btn.textContent = mini.discard_confirm; haptic("warning");
    setTimeout(() => { if (btn.isConnected) { btn.classList.remove("armed"); btn.textContent = mini.discard; } }, 4000);
    return;
  }
  try { const r = await api("game_action", {}, body); closeSheet(); toast(r.result || mini.done); render(); }
  catch (e) { toast(e.message, true); }
}

const partyPills = (parties, key) => parties.length > 1 ? `<div class="scroller">${parties.map((x) => `<button class="pill ${x.key === key ? "on" : ""}" onclick="openParty(${J(x.key)})">${esc(clip(x.title || mini.campaign, 26))}</button>`).join("")}</div>` : "";

/* Imagine lives in imagine.js. */

/* Memory */
async function loadState() { S.state = await api("state"); return S.state; }
async function viewMemory() {
  const { memory } = await loadState();
  const tabs = { facts: mini.facts, wait: mini.waiting, conflicts: mini.disputes, notes: mini.self_notes };
  const lists = { facts: [...memory.facts, ...memory.known], wait: memory.candidates,
    conflicts: memory.conflicts, notes: memory.notes };
  const labels = { claim_keep: mini.mem_yes, claim_drop: mini.mem_no,
    candidate_approve: mini.mem_yes, candidate_reject: mini.mem_no,
    fact_delete: mini.mem_forget, conflict_choose: mini.mem_choose, note_close: mini.mem_close };
  const q = S.memQ.trim().toLowerCase();
  const rows = lists[S.memSeg].filter(x => !q || (x.text + " " + x.detail).toLowerCase().includes(q));
  const seg = '<div class="seg memory-tabs">' + Object.entries(tabs).map(([key, title]) =>
    `<button class="${S.memSeg === key ? 'on' : ''}" aria-pressed="${S.memSeg === key}" onclick="S.memSeg=${J(key)};render()">${esc(title)} ${lists[key].length}</button>`).join("") + "</div>";
  const search = `<input class="field" aria-label="${esc(mini.search_memory)}" placeholder="${esc(mini.search_memory)}" value="${esc(S.memQ)}" oninput="S.memQ=this.value;clearTimeout(window._mq);window._mq=setTimeout(()=>render().then(()=>{const f=document.querySelector('main input.field');f&&(f.focus(),f.setSelectionRange(f.value.length,f.value.length))}),250)">`;
  if (!rows.length) return seg + search + emptyBox("memory", q ? mini.no_results : S.memSeg === "wait" ? mini.no_requests : mini.empty_yet);
  const cards = rows.map(x => {
    const extra = J({scope:x.scope, revision:x.revision});
    const buttons = (x.actions || []).map((a,i) =>
      `<button class="btn small ${i || a === "fact_delete" ? "ghost" : ""}" onclick="act(${J(a)},${J(x.id)},this,${extra})">${esc(labels[a])}</button>`).join("");
    return `<div class="item"><div class="grow"><div class="t">${esc(x.text)}</div>${x.detail ? `<div class="s">${esc(x.detail)}</div>` : ""}</div>${buttons ? `<div class="acts">${buttons}</div>` : ""}</div>`;
  });
  return seg + search + '<div class="list memory-list">' + cards.join("") + '</div>';
}
const CONFIRM = { note_close: mini.close_note_prompt, fact_delete: mini.delete_fact, task_remove: mini.delete_task, reminder_cancel: mini.delete_reminder, skill_drop: mini.delete_skill };
async function act(action, id, btn, extra = {}) {
  if (CONFIRM[action] && !(await confirmAsk(CONFIRM[action]))) return;
  if (btn) btn.disabled = true;
  try { const r = await api("action", {}, { action, id, ...extra }); toast(String(r.result || mini.done)); render(); }
  catch (e) {
    if (btn) btn.disabled = false;
    if (extra.revision && e.status === 400) { toast(mini.mem_changed, true); render(); }
    else toast(e.message, true);
  }
}

/* More tools, logs and themes */
const SUBTITLE = { tasks: mini.tasks, skills: mini.skills, journal: mini.journal, system: mini.system, look: mini.appearance, access: mini.access,
  settings: mini.settings, news: mini.news };
async function viewMore() {
  if (S.sub) return { tasks: viewTasks, skills: viewSkills, journal: viewJournal, system: viewSystem, look: viewLook, access: viewAccess,
    settings: viewSettings, news: viewNews }[S.sub]();
  const items = [["settings", mini.settings, mini.personal_settings + (S.me?.owner ? mini.owner_settings : ""), "gear"],
    ["tasks", mini.tasks_and_reminders, mini.task_hint, "tasks"],
    ["skills", mini.skills, mini.skill_hint, "skills"], ["journal", mini.journal, mini.conversations, "journal"],
    ...(S.me?.owner ? [["system", mini.system, mini.models, "system"]] : []),
    ["news", mini.news, mini.releases, "news"],
    ["look", mini.appearance, PALS[S.pal][0] + (S.veil ? mini.hidden : ""), "palette"],
    ["access", mini.access, S.me?.owner ? mini.owner_requests : roleName(S.me?.role), "key"]];
  return `<div class="list">${items.map(([id, t, s, ic]) => `<button type="button" class="item nav" onclick="go('more','${id}')"><div class="ico">${icon(ic)}</div>
    <div class="grow"><div class="t">${t}</div><div class="s">${esc(s)}</div></div>${icon("chev")}</button>`).join("")}</div>
    <button class="btn ghost wide" style="margin-top:14px" onclick="fresh()">${icon("refresh")}${esc(mini.reset)}</button>
    <p class="faint" style="margin:8px 4px">${esc(mini.keep_memory)}</p>`;
}
async function fresh() {
  if (!(await confirmAsk(mini.reset_confirm))) return;
  try { toast((await api("fresh", {}, {})).result); } catch (e) { toast(e.message, true); }
}

/* Use the same keys as /menu. */
const sw = (on, call, label) => `<button class="switch ${on ? "on" : ""}" onclick="${call}" role="switch" aria-checked="${on ? "true" : "false"}" aria-label="${esc(label)}"></button>`;
const setRow = (title, about, right) => `<div class="item"><div class="grow"><div class="t">${title}</div>${about ? `<div class="s">${about}</div>` : ""}</div>${right}</div>`;
async function viewSettings() {
  const st = (S.settings = await api("settings"));
  const p = st.personal;
  let h = `<h3>${esc(mini.personal)}</h3><div class="list">
    ${setRow(mini.morning_brief, mini.morning_hint, sw(p.morning_toggle, "setting('morning_toggle')", mini.morning_switch))}
    ${p.morning_toggle ? setRow(mini.brief_time, "", `<input class="field time" aria-label="${esc(mini.brief_time)}" type="time" value="${esc(p.morning_time)}" onchange="setting('morning_time',this.value)">`) : ""}
    ${setRow(mini.evening_brief, mini.evening_hint, sw(p.daily_evening, "setting('daily_evening')", mini.evening_switch))}
    ${p.daily_evening ? setRow(mini.evening_time, "", `<input class="field time" aria-label="${esc(mini.evening_time)}" type="time" value="${esc(p.daily_time)}" onchange="setting('daily_time',this.value)">`) : ""}
    ${setRow(mini.longread, mini.public_page, sw(p.longread, "setting('longread')", "Telegraph"))}
  </div>`;
  if (st.shared) {
    const g = st.shared;
    const segOf = (key, vals, cur, names = {}) => `<div class="seg small">${vals.map((v) => `<button class="${cur === v ? "on" : ""}" onclick="setting(${J(key)},${J(v)})">${esc(names[v] || v)}</button>`).join("")}</div>`;
    h += `<h3>${esc(mini.everyone)}</h3><div class="card stack">
      <div><span class="eyebrow">${esc(mini.length)}</span>${segOf("verbosity", ["коротко", "обычно", "подробно"], g.verbosity, {"коротко":mini.short,"обычно":mini.standard,"подробно":mini.detailed})}</div>
      <div><span class="eyebrow">${esc(mini.routing)}</span>${segOf("router_mode", ["preset", "ask", "auto", "off"], g.router_mode,
        { preset: mini.preset, ask: mini.ask, auto: mini.auto, off: mini.never })}</div></div>
      <div class="list">
      ${setRow(mini.streaming, "", sw(g.stream, "setting('stream')", mini.stream))}
      ${setRow(mini.progress, mini.tool_updates, sw(g.progress, "setting('progress')", mini.report))}
      ${setRow(mini.voice_reply, "", sw(g.voice_reply, "setting('voice_reply')", mini.audio))}
      ${setRow(mini.promise_reminders, "", sw(g.daily_promises, "setting('daily_promises')", mini.promises))}
      ${setRow(mini.brief_start, "", sw(g.morning_raise, "setting('morning_raise')", mini.brief_start_switch))}
      ${setRow(mini.memory_swap, mini.memory_swap_hint, sw(g.digest_swap, "setting('digest_swap')", mini.memory_processing))}
      ${setRow(mini.owner_only, mini.groups, sw(g.solo, "setting('solo')", mini.owner_switch))}
      ${setRow(mini.confirm, g.approvals === "off" ? `<b class='warn-ink'>${esc(mini.no_confirm)}</b>` : mini.confirm_hint,
        sw(g.approvals !== "off", "approvals()", mini.confirmations))}
      </div>`;
    h += `<h3>${esc(mini.systems)}</h3><div class="list">${(st.flags || []).map((f) => setRow(esc(f.label), esc(f.about), sw(f.on, `setting('flag',${J(f.key)})`, f.label))).join("")}</div>`;
  }
  return h;
}
async function setting(key, value = "") {
  try { const r = await api("setting", {}, { key, value }); toast(String(r.result || mini.done)); render(); }
  catch (e) { toast(e.message, true); }
}
async function approvals() {
  if (S.settings?.shared?.approvals !== "off" && !(await confirmAsk(mini.confirm_disable))) return;
  setting("approvals");
}
async function viewNews() {
  const n = await api("news");
  return (n.versions || []).map((v) => `<div class="card"><div class="row between"><h2 style="margin:0">${esc(v.version)}</h2><span class="faint">${esc(v.date)}</span></div>
    <ul class="log">${v.entries.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`).join("") || emptyBox("news", mini.empty_news);
}
async function decide(chat, action, btn) {
  if (action === "revoke" && !(await confirmAsk(mini.revoke_confirm))) return;
  if (btn) btn.disabled = true;
  try { toast((await api("access", {}, { chat_id: chat, action })).result); render(); }
  catch (e) { if (btn) btn.disabled = false; toast(e.message, true); }
}
const roleName = (r) => ({ admin: mini.admin, moderator: mini.moderator, guest: mini.guest }[r] || r || "—");
function listOf(rows, ic) {
  if (!rows.length) return emptyBox(ic, mini.empty);
  return `<div class="list">${rows.map((x) => `<div class="item"><div class="grow"><div class="t">${esc(x.title || x.text || x.name || x.id)}</div>
    <div class="s">${esc([x.schedule, x.detail || x.stage].filter(Boolean).join(" · "))}</div></div>
    ${(x.actions || []).length ? `<div class="acts">${x.actions.map(([a, label]) => `<button class="btn small ghost" onclick="act(${J(a)},${J(String(x.id))},this)">${esc(label)}</button>`).join("")}</div>` : ""}</div>`).join("")}</div>`;
}
async function viewTasks() { const st = await loadState(); return `<h3>${esc(mini.tasks)}</h3>${listOf(st.tasks || [], "tasks")}<h3>${esc(mini.reminders)}</h3>${listOf(st.reminders || [], "clock")}`; }
async function viewSkills() { const st = await loadState(); return listOf(st.skills || [], "skills"); }
async function viewJournal() {
  const st = await loadState();
  return `<input class="field" type="search" aria-label="${esc(mini.search_journal)}" placeholder="${esc(mini.search_journal)}" oninput="document.querySelectorAll('#journal .item').forEach(n=>n.hidden=!n.textContent.toLowerCase().includes(this.value.toLowerCase()))">
    <section id="journal">${listOf(st.journal || [], "journal")}</section>`;
}
async function viewSystem() {
  const st = await loadState();
  const sys = st.system || {};
  return `<div class="card"><span class="eyebrow">${esc(mini.eliza)}</span><div class="row between"><h2 style="margin:0">${sys.ok ? mini.online : mini.offline}</h2>
      <span class="chip dot ${sys.ok ? "live" : "off"}">${esc(sys.profile || "—")}</span></div>
      <p class="faint">${esc(sys.summary || "")}${sys.queue !== undefined ? ` · ${esc(mini.queue)} ${sys.queue}` : ""}${sys.sessions !== undefined ? ` · ${esc(mini.sessions)} ${sys.sessions}` : ""}</p>
      ${S.me?.owner && sys.ok ? `<button class="btn ghost wide" style="margin-top:12px" onclick="model('stop')">${icon("power")}${esc(mini.unload)}</button>` : ""}</div>
    <h3>${esc(mini.profiles)}</h3><div class="list">${(st.profiles || []).map((p) => `<div class="item"><div class="grow"><div class="t">${esc(p.name)}</div><div class="s">${esc(p.detail==="текущий" ? mini.current : p.detail)}</div></div>
      ${S.me?.owner && !(p.detail === "текущий" && sys.ok) ? `<button class="btn small" onclick="model('start',${J(p.name)},this)">${esc(mini.load)}</button>` : ""}</div>`).join("") || `<div class="item faint">${esc(mini.no_profiles)}</div>`}</div>
    ${S.me?.owner ? "" : `<p class="faint" style="margin:10px 4px">${esc(mini.owner_control)}</p>`}`;
}
async function model(op, profile = "", btn) {
  if (op === "stop" && !(await confirmAsk(mini.unload_confirm))) return;
  if (btn) { btn.disabled = true; btn.textContent = mini.loading; }
  toast(op === "stop" ? mini.unloading : mini.loading_hint);
  try { const r = await api("model", {}, { op, profile }); toast(String(r.result || mini.done)); render(); }
  catch (e) { toast(e.message, true); render(); }
}
function setVeil(on) { S.veil = on; try { localStorage.setItem("ely.veil", on ? "1" : "0"); } catch (_) { /* Private mode */ } render(); }
function viewLook() {
  return `<div class="card"><div class="row between"><div class="grow"><span class="eyebrow">${esc(mini.hide_pictures)}</span>
      <p class="muted">${esc(mini.blur)}</p></div>
      <button class="switch ${S.veil ? "on" : ""}" onclick="setVeil(${!S.veil})" role="switch" aria-checked="${S.veil}" aria-label="${esc(mini.hide)}"></button></div></div>
    <div class="card"><span class="eyebrow">${esc(mini.palette)}</span><p class="muted">${esc(mini.palette_hint)}</p>
    <div class="pals" style="margin-top:12px">${PALS.map(([n, a, b], i) => `<button class="pal ${S.pal === i ? "on" : ""}" onclick="setPal(${i});render()"><i style="background:linear-gradient(135deg,${a},${b})"></i>${n}</button>`).join("")}</div></div>`;
}
async function viewAccess() {
  const r = S.me?.role, owner = S.me?.owner;
  let reqs = "";
  if (owner) {
    const acc = (await api("settings")).access || [];
    const pending = acc.filter((a) => a.status === "pending"), inside = acc.filter((a) => a.status === "approved");
    reqs = `<h3>${esc(mini.requests)}${pending.length ? ` · ${pending.length}` : ""}</h3>${pending.length ? `<div class="list">${pending.map((a) => `<div class="item"><div class="grow"><div class="t">${esc(a.label || a.chat_id)}</div><div class="s">${esc(a.note || a.chat_id)}</div></div>
        <div class="acts"><button class="btn small" onclick="decide(${J(String(a.chat_id))},'grant',this)">${esc(mini.allow)}</button><button class="btn small ghost" onclick="decide(${J(String(a.chat_id))},'deny',this)">${esc(mini.reject)}</button></div></div>`).join("")}</div>` : `<div class="card faint">${esc(mini.no_pending)}</div>`}
      ${inside.length ? `<h3>${esc(mini.allowed)}</h3><div class="list">${inside.map((a) => `<div class="item"><div class="grow"><div class="t">${esc(a.label || a.chat_id)}</div><div class="s num">${esc(a.chat_id)}</div></div>
        <button class="btn small ghost" onclick="decide(${J(String(a.chat_id))},'revoke',this)">${esc(mini.revoke)}</button></div>`).join("")}</div>` : ""}`;
  }
  const text = owner ? mini.owner_help
    : r === "admin" ? mini.admin_help
      : mini.guest_help;
  return `<div class="card"><span class="eyebrow">${esc(mini.role)}</span><h2>${esc(roleName(r))}${owner ? mini.owner : ""}</h2><p class="muted">${text}</p></div>
    <div class="card"><span class="eyebrow">${esc(mini.security)}</span><p class="muted">${esc(mini.security_hint)}</p></div>${reqs}`;
}

/* Bottom sheets and questions */
function backBtn(show) { if (has("6.1")) try { tg.BackButton[show ? "show" : "hide"](); } catch (_) { /* Legacy client */ } }
let sheetFocus = null;
const SHEET_CONTROLS = "button, input, textarea, select, [tabindex]:not([tabindex='-1'])";
document.addEventListener("keydown", (event) => {
  const box = document.querySelector(".sheet");
  if (!box) return;
  if (event.key === "Escape") { event.preventDefault(); closeSheet(); return; }
  if (event.key !== "Tab") return;
  const items = [...box.querySelectorAll(SHEET_CONTROLS)]
    .filter((el) => !el.disabled && el.getClientRects().length);
  if (!items.length) { event.preventDefault(); box.focus(); return; }
  const first = items[0], last = items[items.length - 1];
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
});
function sheet(html, cls = "") {
  closeSheet(true);
  sheetFocus = document.activeElement;
  const veil = document.createElement("div"); veil.className = "veil"; veil.onclick = () => closeSheet();
  const s = document.createElement("div"); s.className = "sheet " + cls; s.innerHTML = `<div class="grip"></div>${html}`;
  s.tabIndex = -1;
  s.setAttribute("role", "dialog");
  s.setAttribute("aria-modal", "true");
  const heading = s.querySelector("h2");
  if (heading) { heading.id = "sheet-title"; s.setAttribute("aria-labelledby", "sheet-title"); }
  else s.setAttribute("aria-label", mini.action);
  document.body.append(veil, s);
  const first = [...s.querySelectorAll(SHEET_CONTROLS)].find((el) => !el.disabled && el.getClientRects().length);
  (first || s).focus();
  backBtn(true);
}
function closeSheet(quiet = false) {
  document.querySelectorAll(".veil,.sheet").forEach((n) => n.remove());
  if (sheetFocus instanceof HTMLElement && sheetFocus.isConnected) sheetFocus.focus({ preventScroll: true });
  sheetFocus = null;
  if (!quiet && !S.sub) backBtn(studioChild(S.tab));
}
function confirmAsk(text) {
  return new Promise((res) => {
    if (has("6.2") && tg.platform !== "unknown") { try { return tg.showConfirm(text, (ok) => res(!!ok)); } catch (_) { /* See below */ } }
    res(window.confirm(text));
  });
}
function promptSheet(title, hint) {
  return new Promise((res) => {
    sheet(`<h2>${esc(title)}</h2><p class="faint">${esc(hint)}</p>
      <textarea class="field" id="ask" aria-label="${esc(mini.prompt)}" style="margin-top:10px;min-height:90px" placeholder="${esc(mini.prompt_example)}"></textarea>
      <div class="row" style="margin-top:12px;gap:8px"><button class="btn ghost grow" id="askNo">${esc(mini.cancel)}</button><button class="btn grow" id="askYes">${icon("sparkle")}${esc(mini.create)}</button></div>`);
    $("#ask").focus();
    $("#askNo").onclick = () => { closeSheet(); res(null); };
    $("#askYes").onclick = () => { const v = $("#ask").value.trim(); closeSheet(); res(v); };
  });
}

/* Startup */
function back() {
  if ($(".sheet")) return closeSheet();
  if (S.sub) return go(S.tab);
  if (studioChild(S.tab)) return go("studio");
}
async function boot() {
  tg?.ready(); tg?.expand();
  if (has("7.7")) try { tg.disableVerticalSwipes(); } catch (_) { /* Legacy client */ }
  if (has("6.1")) tg.BackButton.onClick(back);
  loadPal();
  drawStars();
  addEventListener("resize", () => { clearTimeout(window._rs); window._rs = setTimeout(drawStars, 200); });
  const typing = (t) => t && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && !["range", "checkbox", "time"].includes(t.type)));
  let lastY = scrollY;
  addEventListener("scroll", () => {
    const y = scrollY, d = y - lastY;
    if (Math.abs(d) < 10) return;
    document.body.classList.toggle("hide-top", d > 0 && y > 120);
    lastY = y;
  }, { passive: true });
  addEventListener("focusin", (e) => { if (typing(e.target) && matchMedia("(pointer:coarse)").matches) document.body.classList.add("kb"); });
  addEventListener("focusout", () => setTimeout(() => { if (!typing(document.activeElement)) document.body.classList.remove("kb"); }, 60));
  if (!init) {
    $("#status").textContent = mini.login;
    $("#main").innerHTML = `<div class="gate"><div>${$(".mark").outerHTML}<h2>${esc(mini.brand)}</h2><p class="muted">${esc(mini.open_mini)}</p></div></div>`;
    return;
  }
  document.getElementById("bootRetry")?.remove();
  await connectHome();
}

const openingGate = $("#main .opening");
openingGate.setAttribute("aria-label", mini.opening);

async function connectHome() {
  const main = $("#main"), status = $("#status");
  if (main.getAttribute("aria-busy") === "true") return;
  main.setAttribute("aria-busy", "true");
  status.textContent = mini.connecting;
  if (main.firstElementChild !== openingGate) main.replaceChildren(openingGate);
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  let timer;
  try {
    const deadline = new Promise((_, reject) => {
      timer = setTimeout(() => {
        reject(new Error(mini.network));
        controller?.abort();
      }, 15000);
    });
    const home = await Promise.race([api("home", {}, null, controller?.signal), deadline]);
    if (!home.eliza) throw new Error(mini.load_error);
    S.firstHome = S.me = home;
    setStatus();
  }
  catch (e) {
    const denied = e.status === 401 || e.status === 403;
    status.textContent = denied ? mini.denied : mini.disconnected;
    main.innerHTML = `<div class="gate"><div>${$(".mark").outerHTML}
      <h2>${denied ? mini.telegram_login : mini.no_connection}</h2>
      <p class="muted">${esc(e.message)}</p>
      ${denied ? `<p>${esc(mini.reopen)}</p>` :
        `<button class="btn" onclick="connectHome()">${esc(mini.reconnect)}</button>`}</div></div>`;
    main.querySelector("button")?.focus();
    return;
  } finally {
    clearTimeout(timer);
    main.setAttribute("aria-busy", "false");
  }
  go(S.tab);
}
boot();
