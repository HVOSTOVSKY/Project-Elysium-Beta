/* Imagine in the Mini App */
"use strict";

const jobKey = "ely.imagine.job." + (globalThis.Telegram?.WebApp?.initDataUnsafe?.user?.id || "local");
function imPending(job, finished) {
  try {
    if (job === undefined) return localStorage.getItem(jobKey);
    if (job) localStorage.setItem(jobKey, job);
    // A second window may have saved a newer drawing during the preview request.
    else if (localStorage.getItem(jobKey) === finished) localStorage.removeItem(jobKey);
  } catch (_) { /* Use window state when storage is unavailable. */ }
  return job || null;
}

const I = {
  cat: null, job: imPending(), retries: 0, starting: false, jobSec: 0, status: "", last: "", lastSrc: "", aiBusy: false,
  gal: { by: "", images: [], total: 0, loaded: false },
  civ: "feed", jobs: {}, techs: null,
  feed: { sort: "Newest", period: "Day", nsfw: "X", base: "", prompt: false, items: null, cursor: "", busy: false },
  shop: { kind: "lora", base: "", period: "Week", sort: "Most Downloaded", query: "", items: null, cursor: "", busy: false },
  inst: { by: "", items: null, confirm: "" },
};
const imDraftKey = jobKey + ".draft";
function imReadDraft(raw) {
  try {
    const draft = JSON.parse(raw === undefined ? localStorage.getItem(imDraftKey) : raw);
    if (typeof draft?.prompt === "string" && (!("on" in draft) || Array.isArray(draft.on))) return draft;
  } catch (_) { /* Storage can be unavailable in a WebView. */ }
  return null;
}
const IF = Object.assign({ prompt: "", negative: "", model: "", engine: "imagine", size: "", w: "", h: "", seed: "", steps: "",
  on: [], weights: {}, reference: "", refSrc: "", hold: "" }, imReadDraft());
let imDraftSaved = true;
let imDraftBase = JSON.stringify(IF);
function imSave() {
  try {
    const local = JSON.stringify(IF);
    let merged = local;
    const raw = localStorage.getItem(imDraftKey);
    if (raw && raw !== imDraftBase) {
      // Publish only this window's edits. Another window may have started
      // or finished a prompt since our last save, even while we were asleep.
      const latest = imReadDraft(raw);
      if (latest) {
        const base = JSON.parse(imDraftBase);
        for (const key of new Set([...Object.keys(base), ...Object.keys(IF)])) {
          if (JSON.stringify(base[key]) !== JSON.stringify(IF[key])) latest[key] = IF[key];
        }
        merged = JSON.stringify(latest);
      }
    }
    localStorage.setItem(imDraftKey, merged);
    imDraftBase = local;
    imDraftSaved = true;
  } catch (_) { imDraftSaved = false; }
}
function imSyncDraft() {
  const saved = imDraftSaved && imReadDraft();
  if (!saved) return false;
  const before = imDraftBase;
  for (const key of ["assist", "assistAsk", "proposal"]) {
    if (!(key in saved)) delete IF[key];
  }
  Object.assign(IF, saved);
  // Compare the form after merging. Storage can list the same fields in a
  // different order when another window adds a favorite during a suggestion.
  imDraftBase = JSON.stringify(IF);
  return imDraftBase !== before;
}
const st = (action, body = {}, signal) => api("studio", {}, { action, ...body }, signal);

const BASES = ["", "Illustrious", "Pony", "NoobAI", "SDXL 1.0", "Qwen", "Anima", "MOSS Image", "Flux.1 D", "SD 1.5"];
const RATIOS = ["1:1", "16:9", "9:16", "2:3", "3:4", "4:3"];
const HOLDS = [["style", "манера"], ["structure", "поза"], ["character", "персонаж"], ["edit", "правка"], ["", "вольно"]];
const pills = (list, cur, fn) => `<div class="scroller">${list.map(([v, l]) => `<button class="pill ${cur === v ? "on" : ""}" onclick="${fn}(${J(v)})">${esc(l)}</button>`).join("")}</div>`;
const imRow = (label, html) => `<div class="im-row"><span class="eyebrow caps">${esc(label)}</span>${html}</div>`;

/* Catalog and form */
async function imCatalog(force = false) {
  if (I.cat && !force && !I.refresh) return I.cat;
  I.refresh = false;
  await imBundleFlush();
  const revision = IB.revision;
  I.cat = await st("catalog");
  imNormalize();
  if (S.me?.owner && revision === IB.revision) imBundleRestore(I.cat.bundles);
  return I.cat;
}
const imModel = () => (I.cat?.models || []).find((m) => m.name === IF.model) || {};
const imFam = (b) => String(b || "").split(/\s+/)[0].toLowerCase();
const imFits = (l) => { const b = imModel().base; return !b || !l.base || imFam(l.base) === imFam(b); };
const imPreviewSize = () => { const s = (imModel().sizes || [])[0]; return Array.isArray(s) ? [s[0], s[1]] : null; };
function imSizeOf() {
  const native = imPreviewSize();
  if (!IF.size) return IF.engine === "comfy" ? native : null;
  if (IF.size === "example") return IF.engine === "comfy" ? null : imModel().example_size || null;
  if (IF.size === "quick") return [768,768];
  if (IF.size === "custom") return IF.w && IF.h ? [Number(IF.w), Number(IF.h)] : null;
  const [a, b] = IF.size.split(":").map(Number);
  const area = native ? native[0] * native[1] : 1024 * 1024;
  const round = (x) => Math.max(256, Math.round(x / 64) * 64);
  const w = round(Math.sqrt(area * a / b));
  return [w, round(Math.sqrt(area * b / a))];
}
const imWeight = (l) => IF.weights[l.name] ?? (l.tool ? 1 : 0.75);

async function viewImagine() {
  const owner = !!S.me?.owner;
  if (!owner) IF.engine = "imagine";
  const segs = owner ? [["draw", "Рисовать"], ["edit", "Правка"], ["comics", mini.comic_tab], ["gallery", "Галерея"], ["civitai", "Civitai"], ["study", "Учёба"]]
    : [["draw", "Рисовать"], ["gallery", "Мои картинки"]];
  if (!segs.some(([k]) => k === S.imgSeg)) S.imgSeg = "draw";
  const seg = `<div class="seg imagine-tabs">${segs.map(([k, l]) => `<button class="${S.imgSeg === k ? "on" : ""}" onclick="imSeg('${k}')">${l}</button>`).join("")}</div>`;
  const body = { comics: comicView, draw: imDraw, edit: imEdit, gallery: imGallery, civitai: imCivitai, study: imStudy }[S.imgSeg];
  return seg + await body();
}
function imSeg(k) { S.imgSeg = k; render(); }

async function imDraw() {
  await imCatalog();
  const m = imModel(), comfy = IF.engine === "comfy";
  const auto = comfy ? imPreviewSize() : m.auto_size;
  const example = comfy ? null : m.example_size;
  if (IF.size === "example" && !example) IF.size = "";
  const size = imSizeOf();
  const loras = (I.cat.loras || []).filter((l) => imFits(l));
  const tools = loras.filter((l) => l.tool);
  const sizeLabel = !IF.size ? (auto ? `Авто · ${auto[0]}×${auto[1]}` : "Авто")
    : size ? `${size[0]}×${size[1]}` : "впиши ширину и высоту";
  const comfyNote = !I.cat.comfy?.present ? "Плагин ComfyUI не загружен — рисовать можно только на Imagine."
    : `ComfyUI: модель из того же реестра. Без LoRA и образца. Сейчас ${I.cat.comfy.alive ? "запущен" : "не запущен — поднимется сам"}.`;
  const loraRow = (l) => {
    const on = IF.on.includes(l.name), w = imWeight(l), [lo, hi, step] = l.tool ? [-2, 2, 0.1] : [0, 1.5, 0.05];
    return `<div class="lora ${on ? "on" : ""}"><button class="row between lora-toggle" aria-pressed="${on}" onclick="imToggle(${J(l.name)})"><span class="grow"><span class="t">${esc(l.title)}</span>
      <span class="s">${esc([l.base, l.version, l.name, l.nsfw ? "18+" : ""].filter(Boolean).join(" · "))}</span>
      ${l.triggers?.length ? `<span class="s">${esc(clip([].concat(l.triggers).join(", "), 70))}</span>` : ""}</span>
      <span class="switch ${on ? "on" : ""}"><i></i></span></button>
      ${S.me?.owner && l.model_id ? `<button class="linkish" onclick="imModelOpen(${Number(l.model_id)},${J(l.version || "")})">Примеры этой версии</button>` : ""}
      ${on ? `<div class="slide"><input aria-label="Вес ${esc(l.title)} · ${esc(l.name)}" type="range" min="${lo}" max="${hi}" step="${step}" value="${w}" oninput="imSetW(${J(l.name)},this.value,this)"><b class="num">${(w > 0 && l.tool ? "+" : "") + Number(w).toFixed(2)}</b></div>` : ""}</div>`;
  };
  if (IF.assist && !assistLoginExpired) {
    I.aiBusy = true;
    if (!I.status) I.status = "Проверяю, готов ли промпт…";
    afterHooks.push(imAssistPoll);
  }
  const assistLabel = assistLoginExpired ? mini.telegram_login
    : I.aiBusy ? "Элиза пишет…"
    : IF.proposal ? "Вариант Элизы"
    : IF.prompt ? "Улучшить с Элизой" : "Написать с Элизой";
  const shownStyle = imSelected().filter((l) => !l.tool);
  afterHooks.push(loadThumbs);
  if (I.job) afterHooks.push(imPoll);
  return `${S.me?.owner ? imRow("Движок", pills([["imagine", "Imagine"], ["comfy", "ComfyUI"]], IF.engine, "imEngine")) : ""}
    ${comfy ? `<p class="faint im-note">${esc(comfyNote)}</p>` : ""}
    <label class="f">Промпт</label>
    <div class="pbox ${I.aiBusy ? "busy" : ""}"><textarea id="imPrompt" placeholder="Что нарисовать — словами, как придёт в голову" oninput="IF.prompt=this.value;imSave()">${esc(IF.prompt)}</textarea>
      <div class="pbar">${IF.prompt ? `<button class="pclear" onclick="IF.prompt='';imSave();render()" aria-label="Стереть">${icon("close")}</button>` : ""}<span class="grow"></span>
        <button class="ai-chip" onclick="imAssist()" ${assistLoginExpired || I.aiBusy ? "disabled" : ""}><span class="orb">${icon("sparkle")}</span>${esc(assistLabel)}</button></div></div>
    ${imAssistReview()}
    <details class="more" ${IF.negative ? "open" : ""}><summary>Негатив</summary><div>
      <textarea class="field" style="min-height:70px" placeholder="чего не надо (на турбо-моделях с CFG 1 не работает)" oninput="IF.negative=this.value;imSave()">${esc(IF.negative)}</textarea></div></details>
    <label class="f">Модель</label>
    <button class="field model-pick" onclick="imPickModel()"><div class="grow"><div class="t">${esc(m.title || "—")}</div><div class="s">${esc([m.base, m.version, m.name, m.nsfw ? "18+" : ""].filter(Boolean).join(" · "))}</div></div>${icon("chev")}</button>
    ${S.me?.owner && m.model_id ? `<button class="linkish" onclick="imModelOpen(${Number(m.model_id)},${J(m.version || "")})">Примеры установленной модели</button>` : ""}
    ${m.name?`<button class="btn small ghost model-favorite" onclick="imFavorite()">${IF.favorites?.includes(m.name)?"Убрать из избранного":"В избранное"}</button>`:""}
    <details class="more" ${I.tuningOpen ? "open" : ""} ontoggle="if(this.isConnected) I.tuningOpen=this.open"><summary>Подборки, размер и тонкая настройка</summary><div>
    ${imBundleView()}
    ${imRow("Размер · " + sizeLabel, pills([["", "Авто"], ...(example ? [["example", `Как в примере · ${example[0]}×${example[1]}`]] : []), ["quick", "Быстро · 768²"], ...RATIOS.map((r) => [r, r]), ["custom", "свой"]], IF.size, "imSize"))}
    ${IF.size === "custom" ? `<div class="row" style="gap:8px"><input class="field" inputmode="numeric" placeholder="ширина" value="${esc(IF.w)}" oninput="IF.w=this.value.replace(/\\D/g,'');imSave()"><span class="faint">×</span>
      <input class="field" inputmode="numeric" placeholder="высота" value="${esc(IF.h)}" oninput="IF.h=this.value.replace(/\\D/g,'');imSave()"></div>` : ""}
    ${comfy ? "" : `<label class="f">Образец</label>
    <div class="card im-ref">${IF.reference ? `<div class="row" style="gap:12px;align-items:center">
        ${IF.refSrc ? `<div class="ph loaded"><img class="ok" src="${esc(IF.refSrc)}" referrerpolicy="no-referrer" alt=""></div>` : `<div class="ph" data-path="${esc(IF.reference)}"><img alt=""></div>`}
        <div class="grow"><div class="s faint">Держать у образца:</div>${pills(HOLDS, IF.hold, "imHold")}</div></div>
        <button class="btn ghost small" onclick="imRef('','')">${icon("close")}Убрать образец</button>`
      : `<p class="faint" style="margin:0 0 8px">Картинка, на которую равняться: манера, поза, персонаж или правка по ней.</p>`}
      <div class="row" style="gap:8px;margin-top:8px"><button class="btn ghost small grow" onclick="imRefPick()">${icon("image")}Из галереи</button>
        ${I.last ? `<button class="btn ghost small grow" onclick="imRef(I.last,'')">Последнюю</button>` : ""}</div></div>`}
    ${comfy ? "" : `<label class="f">LoRA стиля</label>
    <div class="stack">${shownStyle.map(loraRow).join("")}
      <button class="btn ghost wide" onclick="imPickLora()">${icon("plus")}${shownStyle.length ? "Ещё LoRA" : "Добавить LoRA"}</button></div>
    <label class="f">Слайдеры и инструменты · влево — меньше, вправо — больше</label>
    <div class="stack">${tools.length ? tools.map(loraRow).join("") : `<p class="faint">Под эту модель слайдеров нет — найди в Civitai → Магазин → «слайдеры».</p>`}</div>`}
    ${m.name?.startsWith("Sakura-Image-2.1-Turbo") ? '<label class="f">8 шагов · Turbo</label>' : `    <label class="f">Шаги · ${esc(IF.steps || m.steps || "родные")}</label>
    <div class="slide"><input type="range" min="1" max="60" step="1" value="${IF.steps || m.steps || 20}" oninput="IF.steps=this.value;imSave();this.nextElementSibling.textContent=this.value"><b class="num">${IF.steps || m.steps || 20}</b></div>
    ${IF.steps && Number(IF.steps) !== Number(m.steps) ? `<button class="linkish" onclick="IF.steps='';imSave();render()">вернуть родные ${esc(m.steps || "")}</button>` : ""}`}
    <label class="f">Зерно</label>
    <div class="row" style="gap:8px"><input class="field grow" inputmode="numeric" placeholder="пусто — случайное" value="${esc(IF.seed)}" oninput="IF.seed=this.value.replace(/\\D/g,'');imSave()">
      ${IF.seed ? `<button class="btn ghost small" onclick="IF.seed='';imSave();render()">${icon("close")}</button>` : ""}</div>
    </div></details>
    <div class="row" style="gap:8px;margin-top:16px"><button class="btn grow" onclick="imDrawGo()" ${I.job ? "disabled" : ""}>${I.job ? "Рисую…" : "Нарисовать"}</button>
      ${I.last && !I.job ? `<button class="btn ghost" onclick="IF.seed='';imSave();imDrawGo()">${icon("refresh")}Ещё вариант</button>` : ""}</div>
    ${imOutput()}`;
}
function imOutput() {
  return `<p id="imStatus" role="status" class="faint im-note">${esc(I.status || "Модель Элизы на время рисования выгружается — это нормально.")}</p>
    <div class="canvas ${I.job ? "busy" : ""}">${I.lastSrc ? `<img src="${I.lastSrc}" onclick="openImage(I.last)" alt="">`
      : `<div class="hint">${icon("image")}<div>${I.job ? `Рисую… <span class="num" id="imSec">${I.jobSec}</span> с` : "Здесь появится картинка"}</div></div>`}</div>
    ${I.last && !I.job ? `<div class="row" style="gap:8px;margin-top:8px"><button class="btn ghost small grow" onclick="imRef(I.last,'')">Образцом</button>
      <button class="btn ghost small grow" onclick="openImage(I.last)">Паспорт</button>
      <button class="btn small grow" onclick="shareMedia(this,{kind:'image',path:I.last})">В чат</button></div>` : ""}`;
}
const QE = { photos: [], prompt: "", size: 1024, loading: false };
function imEdit() {
  afterHooks.push(loadThumbs);
  if (I.job) afterHooks.push(imPoll);
  return `<div class="card stack"><div class="row between"><b>Qwen Image 2.1 Turbo · 8 шагов</b><span class="chip">${QE.photos.length} / 10</span></div>
    <p class="faint">Первое фото задаёт пропорции. В задании можно ссылаться на номера.</p>
    ${QE.photos.map((f,i) => `<div class="row" style="align-items:center;gap:10px">
      <div class="ph ${f.src ? "loaded" : ""}" style="width:64px;height:64px" ${f.src ? "" : 'data-path="'+esc(f.id)+'"'}><img ${f.src ? 'class="ok" src="'+esc(f.src)+'"' : ""} alt="Фото ${i+1}"></div>
      <b class="grow">№${i+1}${i?"":" · Основа"}</b>${i>1?`<button class="btn small ghost" onclick="qeMove(${i},'up')">Выше</button>`:""}${i ? `<button class="btn small ghost" onclick="qeMove(${i},true)">Первым</button>` : ""}
      <button aria-label="Удалить фото ${i+1}" class="btn small ghost" onclick="qeMove(${i},false)">${icon("close")}</button></div>`).join("")}
    <input hidden id="qeFiles" type="file" accept="image/*" multiple onchange="qeUpload(this.files)">
    <div class="row" style="gap:8px"><button class="btn grow small" onclick="document.getElementById('qeFiles').click()" ${QE.loading ? "disabled" : ""}>${QE.loading ? "Загрузка…" : "С телефона"}</button>
    <button class="btn small ghost" onclick="imRefPick()">Из галереи</button></div></div>
    <label class="f" for="qePrompt">Что изменить?</label>
    <textarea class="field" id="qePrompt" style="min-height:110px" placeholder="Собери всех на одном фото. Фон оставь с фото №1." oninput="QE.prompt=this.value">${esc(QE.prompt)}</textarea>
    ${imRow("Размер по площади",pills([["768","Быстро · 768²"],["1024","1024²"],["2048","2K"]],String(QE.size),"qeSize"))}
    <button class="btn wide" onclick="qeGo()" ${I.job || QE.loading ? "disabled" : ""}>Применить правку</button>
    ${imOutput()}`;
}
function qeSize(n) { QE.size=Number(n); render(); }
function qeMove(i,first) {
  if (QE.loading) return;
  const [f]=QE.photos.splice(i,1);
  if(first==="up") QE.photos.splice(i-1,0,f);
  else if (first) QE.photos.unshift(f);
  else if (f.src) URL.revokeObjectURL(f.src);
  render();
}
async function qeUpload(files) {
  const list=Array.from(files);
  if (QE.loading || !list.length) return;
  if (list.length+QE.photos.length>10) return toast("Можно выбрать до 10 фото",true);
  QE.loading=true; render();
  try {
    for (const file of list) {
      const img=await createImageBitmap(file);
      const scale=Math.min(1,2048/Math.max(img.width,img.height));
      const c=document.createElement("canvas");
      c.width=Math.max(1,Math.round(img.width*scale)); c.height=Math.max(1,Math.round(img.height*scale));
      const ctx=c.getContext("2d"); ctx.fillStyle="#fff"; ctx.fillRect(0,0,c.width,c.height);
      ctx.drawImage(img,0,0,c.width,c.height); img.close();
      let jpeg;
      for (const q of [.94,.87,.78,.66,.5]) {
        jpeg=c.toDataURL("image/jpeg",q).split(",")[1];
        if (jpeg.length<=1900000) break;
      }
      const r=await st("photo_upload",{jpeg});
      if (!r.photo) throw Error("Фото не загрузилось");
      QE.photos.push({id:r.photo,src:URL.createObjectURL(file)});
    }
  } catch(e) { toast(e.message,true); }
  finally { QE.loading=false; render(); }
}
function imTrackDrawing(job) {
  I.job = imPending(job);
  I.retries = 0;
  I.jobSec = 0;
  I.last = "";
  I.lastSrc = "";
}
async function qeGo() {
  if (I.job || I.starting || QE.loading) return;
  if (!QE.photos.length || !QE.prompt.trim()) return toast("Добавь фото и напиши, что изменить",true);
  I.starting=true;
  try {
    const r=await st("draw",{prompt:QE.prompt.trim(),references:QE.photos.map(p=>p.id),width:QE.size,height:QE.size});
    imTrackDrawing(r.job); I.status="Редактирую в Qwen Image 2.1…"; render();
  } catch(e) { toast(e.message,true); }
  finally { I.starting=false; }
}

function imEngine(v) {
  if (IF.engine !== v && IF.size === "example") IF.size = "";
  IF.engine = v; imRemember();
  render();
}
function imSize(v) { IF.size = v; imSave(); render(); }
function imHold(v) { IF.hold = v; imSave(); render(); }
function imToggle(name) {
  const i = IF.on.indexOf(name);
  if (i < 0 && IF.on.length >= 6) return toast("В подборке помещается до шести LoRA и инструментов", true);
  i < 0 ? IF.on.push(name) : IF.on.splice(i, 1); imRemember(); render();
}
function imSetW(name, v, el) {
  const l = (I.cat?.loras || []).find((x) => x.name === name);
  IF.weights[name] = Number(v); imRemember();
  el.nextElementSibling.textContent = (l?.tool && v > 0 ? "+" : "") + Number(v).toFixed(2);
}
function imRef(path, src) {
  if (S.imgSeg === "edit" && path) {
    if (QE.loading || QE.photos.length >= 10) return toast("Дождись загрузки или убери лишнее фото", true);
    QE.photos.push({id:path}); closeSheet(true); go("imagine"); return;
  }
  IF.reference = path; IF.refSrc = src || "";
  if (path && !IF.hold) IF.hold = "style";
  if (path && IF.engine === "comfy") { IF.engine = "imagine"; toast("Образец понимает только Imagine — переключила движок"); }
  imSave(); closeSheet(true); S.imgSeg = "draw"; go("imagine");
}
async function imRefPick() {
  sheet(`<h2>Образец из галереи</h2><div class="gal" id="imRefGal"><div class="skel"></div></div>`, "tall");
  try {
    const g = await st("gallery", { limit: 36 });
    const box = $("#imRefGal"); if (!box) return;
    box.innerHTML = g.images.map((i) => `<button type="button" class="ph" data-path="${esc(i.path)}" onclick="imRef(this.dataset.path,'')"><img alt=""></button>`).join("") || emptyBox("image", "Галерея пуста.");
    loadThumbs();
  } catch (e) { closeSheet(); toast(e.message, true); }
}
function imFavorite(){
  const favorites = new Set(IF.favorites||[]);
  if(!favorites.delete(IF.model))favorites.add(IF.model);
  IF.favorites=[...favorites];imSave();render();
}
function imPickModel() {
  const fav = new Set(IF.favorites||[]);
  const models = [...(I.cat?.models || [])].sort((a,b)=>Number(fav.has(b.name))-Number(fav.has(a.name)));
  sheet(`<h2>Модель</h2><input class="field" aria-label="Искать модель" placeholder="Искать" oninput="filterRows(this.value)"><div class="list" style="margin-top:10px">${models.map((m) => `<button class="item nav item-pick" data-q="${esc((m.title + " " + m.base + " " + m.name).toLowerCase())}" onclick="imSetModel(${J(m.name)})">
    <div class="grow"><div class="t">${fav.has(m.name)?"★ ":""}${esc(m.title)}</div><div class="s">${esc([m.base, m.version, m.name, m.nsfw ? "18+" : "", m.steps ? "шагов " + m.steps : "", m.size_gb ? m.size_gb + " ГБ" : ""].filter(Boolean).join(" · "))}</div></div>
    ${m.name === IF.model ? icon("check") : ""}</button>`).join("")}</div>`, "tall");
}
function imSetModel(name) {
  if (IF.model !== name && IF.size === "example") IF.size = "";
  IF.model = name; IF.steps = ""; IF.on = imSelected().map((l) => l.name);
  imRemember(); closeSheet(); render();
}
function imPickLora() {
  const rows = (I.cat?.loras || []).filter((l) => !l.tool && imFits(l) && !IF.on.includes(l.name));
  sheet(`<h2>LoRA стиля</h2><input class="field" aria-label="Искать LoRA" placeholder="Искать" oninput="filterRows(this.value)">
    <div class="list" style="margin-top:10px">${rows.map((l) => `<button class="item nav item-pick" data-q="${esc((l.title + " " + l.name + " " + [].concat(l.triggers || []).join(" ")).toLowerCase())}" onclick="closeSheet();imToggle(${J(l.name)})">
      <div class="grow"><div class="t">${esc(l.title)}</div><div class="s">${esc([l.base, l.version, l.name].filter(Boolean).join(" · "))}</div></div>${icon("plus")}</button>`).join("")
      || `<div class="item faint">Под эту модель LoRA больше нет. Найди на Civitai → Магазин.</div>`}</div>`, "tall");
}
function filterRows(q) { q = q.toLowerCase(); document.querySelectorAll(".sheet .item[data-q]").forEach((r) => { r.hidden = !!q && !r.dataset.q.includes(q); }); }

/* Prompt workshop */
function imAssist() {
  if (IF.proposal) {
    const box = $("#imProposal");
    if (box) { box.open = true; box.scrollIntoView({ block: "nearest" }); }
    return;
  }
  sheet(`<h2>Элиза пишет промпт</h2><p class="faint">Под выбранную модель — её язык, обязательные понятия, приёмы из учёбы. Можно закрыть окно и вернуться позже.</p>
    <textarea class="field" id="imAsk" style="margin-top:10px;min-height:90px" placeholder="например: ведьма в осеннем лесу, акварель"></textarea>
    <div class="row" style="margin-top:12px;gap:8px"><button class="btn ghost grow" onclick="imAssistGo(true)" ${IF.prompt ? "" : "disabled"}>Доработать мой</button>
      <button class="btn grow" onclick="imAssistGo(false)">${icon("sparkle")}Написать новый</button></div>`);
  $("#imAsk").value = IF.assistAsk || "";
  $("#imAsk").focus();
}
function imAssistSnapshot() {
  return JSON.stringify([IF.prompt, IF.negative, IF.engine, IF.model, IF.engine === "comfy" ? "" : imLoraSpec()]);
}

function imAssistReview() {
  const p = IF.proposal;
  if (!p) return "";
  return `<details class="more" id="imProposal"><summary>Вариант Элизы · твои правки сохранены</summary>
    <div><p style="overflow-wrap:anywhere">${esc(p.prompt)}</p>
    ${p.negative ? `<p class="faint" style="overflow-wrap:anywhere">Негатив · ${esc(p.negative)}</p>` : ""}
    <div class="row"><button class="btn grow" onclick="imChoosePrompt(true)">Применить текст</button>
    <button class="btn ghost" onclick="imChoosePrompt(false)">Оставить мой</button></div></div></details>`;
}

function imDraftChanged() {
  if (!imSyncDraft()) return false;
  I.aiBusy = !!IF.assist;
  if (IF.assist) imAssistPoll();
  render();
  toast("Черновик изменился в другом окне. Проверь изменения.", true);
  return true;
}

function imChoosePrompt(apply) {
  if (imDraftChanged()) return;
  if (apply && IF.proposal) {
    IF.prompt = IF.proposal.prompt;
    IF.negative = IF.proposal.negative;
  }
  delete IF.proposal;
  I.status = apply ? "Промпт применён." : "Сохранён твой вариант.";
  imSave(); render();
}

let assistTimer, assistStarting = false, assistPolling = false, assistRetries = 0;
let assistLoginExpired = false;
// A suspended mobile connection may never deliver an HTTP error.
// Abort only this exchange. Recovery always checks the original ticket.
async function imTimedRequest(request, ms = 10000) {
  if (typeof AbortController !== "function") return request();
  const controller = new AbortController();
  const deadline = setTimeout(() => controller.abort(), ms);
  try {
    return await request(controller.signal);
  } finally {
    clearTimeout(deadline);
  }
}

function imStatusNote(message) {
  I.status = message;
  const note = $("#imStatus");
  if (note) note.textContent = message;
}

function imAssistFinish({ error, text }) {
  clearTimeout(assistTimer);
  assistTimer = undefined;
  const pending = IF.assist;
  imSyncDraft();
  if (IF.assist?.job !== pending.job) {
    I.aiBusy = !!IF.assist;
    imStatusNote("Черновик обновлён в другом окне.");
    if (S.tab === "imagine" && S.imgSeg === "draw") render();
    return;
  }
  let message = error || "Промпт готов";
  if (text) {
    if (pending.before !== imAssistSnapshot()) {
      IF.proposal = text;
      message = "Промпт готов. Твои изменения сохранены отдельно от варианта Элизы.";
    } else Object.assign(IF, text);
    delete IF.assistAsk;
  }
  delete IF.assist;
  I.aiBusy = false;
  imSave();
  imStatusNote(message);
  toast(message, !!error);
  if (S.tab === "imagine" && S.imgSeg === "draw") render();
}

function imAssistReconnect(error) {
  if (error.status >= 400 && error.status < 500 && ![408, 429].includes(error.status)) {
    return imAssistFinish({ error: error.message });
  }
  assistRetries++;
  imStatusNote("Восстанавливаю связь с Элизой. Идею повторно отправлять не нужно.");
  imAssistPoll();
}

function imAssistPoll() {
  if (assistLoginExpired || !IF.assist || assistStarting || assistPolling || assistTimer !== undefined) return;
  assistTimer = setTimeout(async () => {
    assistTimer = undefined;
    const pending = IF.assist;
    if (!pending || assistPolling) return;
    assistPolling = true;
    let reply;
    try {
      reply = await imTimedRequest(signal => st("assist_status", { job: pending.job }, signal));
    } catch (error) {
      assistPolling = false;
      if (error.status === 401) {
        // This WebView cannot refresh Telegram credentials. Keep the ticket
        // for the next authenticated launch without resubmitting the idea.
        assistLoginExpired = true;
        I.aiBusy = false;
        imStatusNote(mini.reopen);
        toast(mini.reopen, true);
        if (S.tab === "imagine" && S.imgSeg === "draw") render();
        return;
      }
      return imAssistReconnect(error);
    }
    assistPolling = false;
    if (pending !== IF.assist) return;
    assistRetries = 0;
    if (reply.state === "running") {
      imStatusNote("Элиза готовит промпт. Можно вернуться позже.");
      return imAssistPoll();
    }
    if (reply.state !== "done" || !reply.prompt) {
      return imAssistFinish({ error: reply.message || "Задача недоступна. Идея сохранена, можно попробовать снова." });
    }
    imAssistFinish({ text: { prompt: reply.prompt, negative: reply.negative || "" } });
  }, Math.min(20000, 1800 * 2 ** Math.min(assistRetries, 4)));
}

async function imAssistGo(rework, ask = null, prompt = null) {
  if (IF.assist || imDraftChanged()) return;
  if (IF.proposal) return toast("Сначала выбери, какой вариант промпта оставить.", true);
  ask = ask ?? ($("#imAsk")?.value || "").trim();
  if (!ask && !rework) return toast("Напиши, что рисовать", true);
  const job = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, "0")).join("");
  const body = { job, ask, model: IF.model, loras: IF.engine === "comfy" ? "" : imLoraSpec(),
    prompt: prompt ?? (rework ? IF.prompt : "") };
  IF.assist = { job, before: imAssistSnapshot() };
  IF.assistAsk = ask;
  imSave();
  assistRetries = 0;
  assistStarting = true;
  closeSheet(); I.aiBusy = true; I.status = "Элиза готовит промпт…"; S.imgSeg = "draw"; go("imagine");
  try {
    await imTimedRequest(signal => st("assist_start", body, signal));
  } catch (error) {
    // The acknowledgement may have been lost. Poll the saved ticket, never resubmit.
    assistStarting = false;
    return imAssistReconnect(error);
  }
  assistStarting = false;
  imAssistPoll();
}

async function imDrawGo() {
  if (I.job || I.starting) return;
  I.starting = true;
  try { await imStartDraw(); } finally { I.starting = false; }
}
async function imStartDraw() {
  if (!IF.prompt.trim()) return toast("Пустой промпт — напиши, что рисовать, или попроси Элизу", true);
  try { await imBundleFlush(); } catch (e) { return toast("Не удалось сохранить выбор: " + e.message, true); }
  if (!imModel().name) return toast("Выбери доступную модель", true);
  const comfy = IF.engine === "comfy", size = imSizeOf();
  if (IF.size === "example" && !size) return toast("Выбери доступный размер для этой модели.", true);
  const body = { prompt: IF.prompt, negative: IF.negative, model: IF.model, seed: IF.seed, steps: IF.steps,
    width: size ? size[0] : "", height: size ? size[1] : "", backend: comfy ? "comfy" : "imagine" };
  if (!comfy) {
    body.loras = imLoraSpec();
    if (IF.reference) { body.reference = IF.reference; body.hold = IF.hold; }
  }
  try {
    const r = await st("draw", body);
    imTrackDrawing(r.job); haptic("success");
    I.status = comfy ? "Рисую в ComfyUI… первый раз он ещё поднимается; Элиза на это время молчит" : "Рисую… 2K может занять десятки минут; Элиза на это время молчит";
    render();
  } catch (e) { I.status = e.message; toast(e.message, true); render(); }
}
function imPoll() {
  if (!I.job || I.polling || I.timer !== undefined) return;
  I.timer = setTimeout(async () => {
    I.timer = undefined;
    const job = I.job;
    if (!job) return;
    I.polling = true;
    try {
      const j = await imTimedRequest(signal => st("job", { job }, signal));
      if (I.job !== job) return;
      if (!j.state) throw new Error("Нет ответа студии");
      I.jobSec = j.seconds;
      if (j.state === "идёт") {
        if (I.retries) imStatusNote("Рисую…");
        I.retries = 0;
        const seconds = $("#imSec");
        if (seconds) seconds.textContent = j.position ? "очередь №" + j.position + " · " + j.seconds : j.seconds;
        return;
      }
      if (j.path) {
        const preview = await imTimedRequest(signal => api("image", { path: j.path }, null, signal), 20000);
        if (I.job !== job) return;
        if (!preview.src) throw new Error("Нет миниатюры");
        I.last = j.path;
        I.lastSrc = preview.src;
        I.gal.loaded = false;
        I.status = clip(String(j.text || "").split("\n").filter((l) => !/^(Картинка|файл:|MEDIA:|готово, картинок)/.test(l)).join(" · "), 300) || "Готово.";
        toast("Готово");
      } else { I.status = clip(j.text || "не вышло", 600); toast("Не вышло", true); }
      I.job = imPending(null, job);
    } catch (e) {
      if (I.job !== job) return;
      if ([400, 403, 404, 422].includes(e.status) || /нет такой задачи/i.test(e.message)) {
        I.job = imPending(null, job); I.status = e.message; toast(e.message, true);
      } else {
        I.retries++;
        imStatusNote("Восстанавливаю связь со студией. Повторно запускать рисунок не нужно.");
        return;
      }
    } finally {
      I.polling = false;
      if (I.job) imPoll();
    }
    if (S.tab === "imagine" && ["draw","edit"].includes(S.imgSeg)) render();
  }, Math.min(30000, 2500 * 2 ** Math.min(I.retries, 4)));
}

/* Gallery */
async function imGallery() {
  const g = I.gal;
  if (!g.loaded) { Object.assign(g, await st("gallery", { limit: 36, by: g.by }), { loaded: true }); }
  afterHooks.push(loadThumbs);
  return `${S.me?.owner ? pills([["", "все"], ["чат", "чат"], ["студия", "студия"], ["учёба", "учёба Элизы"], ["ComfyUI", "ComfyUI"]], g.by, "imGalBy") : ""}
    <input type="search" class="field" placeholder="Поиск среди загруженных по модели и описанию" oninput="document.querySelectorAll('.gal .ph').forEach((n,i)=>n.hidden=!String(I.gal.images[i].prompt+' '+I.gal.images[i].model).toLowerCase().includes(this.value.toLowerCase()))">
    <p class="faint" style="margin:0 4px 8px">${g.total} картинок</p>
    ${g.images.length ? `<div class="gal">${g.images.map((i) => thumbCell(i.path)).join("")}</div>` : emptyBox("image", "Здесь пусто.")}
    ${g.images.length < g.total ? `<button class="btn ghost wide" style="margin-top:12px" onclick="imGalMore(this)">Показать ещё</button>` : ""}`;
}
function imGalBy(v) { Object.assign(I.gal, { by: v, images: [], loaded: false }); render(); }
async function imGalMore(btn) {
  btn.disabled = true;
  try { const more = await st("gallery", { offset: I.gal.images.length, limit: 36, by: I.gal.by }); I.gal.images.push(...more.images); render(); }
  catch (e) { btn.disabled = false; toast(e.message, true); }
}
async function openImage(path) {
  sheet(`<div class="viewer"><div class="canvas busy" style="margin-top:0"></div></div>`, "viewer");
  try {
    const im = await api("image", { path });
    const body = $(".sheet .viewer");
    if (!body) return;
    I.passport = im;
    body.innerHTML = `<img src="${im.src}" alt="">
      <div class="chips">${im.model ? `<span class="chip">${esc(im.model)}</span>` : ""}${im.seed ? `<span class="chip num">зерно ${esc(im.seed)}</span>` : ""}${im.size?.[0] ? `<span class="chip num">${im.size[0]}×${im.size[1]}</span>` : ""}${im.steps ? `<span class="chip num">шагов ${esc(im.steps)}</span>` : ""}
        ${(im.loras || []).map(([n, w]) => `<span class="chip">${esc(n)} <b class="num">${Number(w).toFixed(2)}</b></span>`).join("")}</div>
      ${im.prompt ? `<label class="f">Промпт</label><div class="prompt-box">${esc(im.prompt)}</div>` : `<p class="faint" style="margin-top:10px">Паспорта нет (ComfyUI их не пишет).</p>`}
      <button class="btn wide" onclick="shareMedia(this,{kind:'image',path:${J(path)}})">${icon("send")}Отправить в чат</button>
      <div class="im-acts">
        ${S.me.owner?`<button class="btn ghost grow" onclick="S.imgSeg='edit';imRef(${J(path)},'')">Правка</button>`:""}
        <button class="btn ghost grow" onclick="imCompare(${J(path)})">${I.compare&&I.compare.path!==path?"Сравнить":"Для сравнения"}</button>
        ${im.prompt ? `<button class="btn grow" onclick="imRepeat()">${icon("refresh")}Повторить</button>` : ""}
        <button class="btn ghost grow" onclick="imRef(${J(path)},'')">Образцом</button>
        ${im.prompt ? `<button class="btn ghost grow" onclick="copyText(I.passport.prompt)">${icon("copy")}Промпт</button>` : ""}
        <button class="btn danger grow" id="imDel" onclick="imDelete(${J(path)},this)">${icon("trash")}В корзину</button></div>`;
  } catch (e) { closeSheet(); toast(e.message, true); }
}
/* Restore the prompt, model, LoRA and numeric settings for a repeat. */
function imRepeat() {
  const p = I.passport || {};
  Object.assign(IF, { prompt: p.prompt || "", negative: p.negative || "", seed: p.seed ? String(p.seed) : "", steps: p.steps ? String(p.steps) : "" });
  if (p.size?.[0]) Object.assign(IF, { size: "custom", w: String(p.size[0]), h: String(p.size[1]) });
  const stem = String(p.model || "").toLowerCase();
  const m = (I.cat?.models || []).find((x) => stem && (x.title.toLowerCase() === stem || x.name.toLowerCase() === stem || stem.includes(x.title.toLowerCase())));
  if (m) IF.model = m.name;
  IF.on = [];
  for (const [n, w] of p.loras || []) {
    const l = imBy(I.cat?.loras || [], n);
    if (l) { IF.on.push(l.name); IF.weights[l.name] = Number(w); }
  }
  imRemember(); closeSheet(); I.status = "Перенесла из паспорта. Сотри зерно, чтобы вышел другой вариант."; S.imgSeg = "draw"; go("imagine");
}
async function imDelete(path, btn) {
  if (!btn.classList.contains("armed")) { btn.classList.add("armed"); btn.innerHTML = icon("trash") + "Точно? В корзину вместе с паспортом"; return; }
  btn.disabled = true;
  try {
    await st("gallery_delete", { path });
    I.gal.images = I.gal.images.filter((i) => i.path !== path); I.gal.total = Math.max(0, I.gal.total - 1);
    if (I.last === path) { I.last = ""; I.lastSrc = ""; }
    closeSheet(); toast("В корзине"); render();
  } catch (e) { btn.disabled = false; toast(e.message, true); }
}
async function copyText(t) { try { await navigator.clipboard.writeText(t); toast("Скопировано"); } catch (_) { toast("Не скопировалось — выдели вручную", true); } }

/* Civitai feed, store and installed assets */
async function imCivitai() {
  const sub = `<div class="seg small">${[["feed", "Лента"], ["shop", "Магазин"], ["inst", "Поставлено"]].map(([k, l]) => `<button class="${I.civ === k ? "on" : ""}" onclick="I.civ='${k}';render()">${l}</button>`).join("")}</div>`;
  const jobs = Object.entries(I.jobs || {});
  const jobBox = jobs.length ? `<div class="card"><span class="eyebrow">Установка</span>${jobs.map(([, t]) => `<p class="muted">${esc(t)}</p>`).join("")}</div>` : "";
  if (jobs.some(([, t]) => /%|кача|ставл/i.test(t))) afterHooks.push(imJobsPoll);
  const direct=`<details class="more"><summary>Открыть по ссылке CivitAI</summary>
    <form class="row civ-link" onsubmit="event.preventDefault();imByLink(this)">
    <input class="field grow" aria-label="Ссылка на работу или модель" required placeholder="Ссылка или ID картинки" name="link" maxlength="500">
    <button class="btn small">Открыть</button></form></details>`;
  return sub + direct + jobBox + await ({ feed: imFeed, shop: imShop, inst: imInst }[I.civ])();
}
async function imByLink(form){
  const value=form.elements.link.value.trim();
  const match=value.match(/^https?:\/\/(?:www\.)?civitai\.(?:com|red)\/(images|models)\/(\d{1,15})(?:[/?#].*)?$/i);
  const id=Number(match?.[2]||(/^\d{1,15}$/.test(value)?value:0));
  if(!id)return toast("Нужна ссылка на картинку или модель CivitAI",true);
  if(match?.[1].toLowerCase()==="models"){
    const version=new URL(value).searchParams.get("modelVersionId");
    return imModelOpen(id,version&&/^\d{1,15}$/.test(version)?"id:"+version:"");
  }
  const button=form.querySelector("button");
  button.disabled=true;
  try{
    const got=await st("feed",{image_id:id,nsfw:I.feed.nsfw});
    if(!form.isConnected)return;
    if(!got.items?.length)throw Error("Работа недоступна или скрыта фильтром");
    I.direct=got.items;
    imShot("direct",0);
  }catch(e){toast(e.message,true);}finally{button.disabled=false;}
}
const civImg = (src, cls = "") => src ? `<img class="${cls}" src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onload="this.classList.add('ok')">` : icon("image");
function imSentinel(fn) {
  afterHooks.push(() => {
    const s = $("#imMore"); if (!s || !("IntersectionObserver" in window)) return;
    const io = new IntersectionObserver((list) => { if (list.some((e) => e.isIntersecting)) { io.disconnect(); window[fn](); } }, { rootMargin: "400px" });
    io.observe(s);
  });
  return `<div id="imMore" class="faint" style="text-align:center;padding:16px">листай — подгружу ещё</div>`;
}

async function imFeed() {
  const f = I.feed;
  if (f.items === null) await imFeedLoad(false);
  const filters = imRow("Порядок", pills([["Newest", "свежие"], ["Most Reactions", "реакции"], ["Most Comments", "обсуждают"]], f.sort, "imFeedSet.bind(null,'sort')"))
    + imRow("За", pills([["Day", "день"], ["Week", "неделю"], ["Month", "месяц"]], f.period, "imFeedSet.bind(null,'period')"))
    + imRow("Откровенность", pills([["None", "без 18+"], ["Soft", "мягко"], ["Mature", "смело"], ["X", "всё"]], f.nsfw, "imFeedSet.bind(null,'nsfw')"))
    + imRow("Семейство", pills(BASES.filter((b) => b !== "SD 1.5").map((b) => [b, b || "любое"]), f.base, "imFeedSet.bind(null,'base')"))
    + `<div class="chips"><button class="pill ${f.prompt ? "on" : ""}" onclick="imFeedSet('prompt',!I.feed.prompt)">только с промптом</button></div>`;
  const count=f.items?.length||0;
  afterHooks.push(()=>imFindShots(f.query||""));
  return `<div class="civ-tools"><details class="more im-filters" ${f.filters?"open":""} ontoggle="I.feed.filters=this.open"><summary>Фильтры ленты</summary><div>${filters}</div></details>
    <div class="row"><input class="field grow" type="search" aria-label="Поиск в загруженных работах" placeholder="Промпт, модель, автор" value="${esc(f.query||"")}" oninput="imFindShots(this.value)">
    <button class="btn ghost small" onclick="imFeedSet('query','')">Обновить</button></div></div>
    <div class="row between"><small id="civCount" aria-live="polite"></small><button class="linkish" onclick="I.feed.dense=!I.feed.dense;render()">${f.dense?"Крупнее":"Компактнее"}</button></div>
    ${count?`<div id="civGrid" class="shots civ-grid ${f.dense?"dense":""}">${f.items.map((x,i)=>`<button type="button" class="ph" aria-label="${esc(x.model||x.base||"Работа")} · ${i+1}" onclick="imShot('feed',${i})">${civImg(x.thumb)}
      <span>${esc(x.base||x.model||"CivitAI")}${x.prompt?" · ✎":""}</span></button>`).join("")}</div>` : emptyBox("image", "Нет работ. Измени фильтры или обнови ленту.")}
    ${f.cursor&&count&&!f.query&&!f.failed?imSentinel("imFeedMore"):""}
    ${f.cursor ? '<button class="btn ghost wide civ-more" onclick="imFeedMore(this)">Показать ещё</button>' : ""}`;
}
function imMatches(x,q){
  return [x.prompt,x.model,x.base,x.author].some(t=>String(t||"").toLowerCase().includes(q.trim().toLowerCase()));
}
function imFindShots(q){
  const f=I.feed;
  f.query=q;
  let count=0;
  document.querySelectorAll("#civGrid button").forEach((el,i)=>{
    el.hidden=!imMatches(f.items[i],q);
    if(!el.hidden)count++;
  });
  if($("#civCount"))$("#civCount").textContent="Показано "+count+" из "+(f.items?.length||0);
}
function imFeedSet(k,v){Object.assign(I.feed,{[k]:v,items:null,cursor:""});render();}
async function imFeedLoad(more) {
  const f=I.feed, token=Symbol(), cursor=more?f.cursor:"";
  f.request=token; f.busy=true;
  try {
    const got=await st("feed",{sort:f.sort,period:f.period,nsfw:f.nsfw,base:f.base,with_prompt:f.prompt,cursor});
    if(f.request!==token)return;
    f.failed=false;
    const seen=new Set();
    f.items=[...(more?f.items||[]:[]),...(got.items||[])].filter(x=>{
      const key=x.id||x.full||x.thumb;
      if(key&&seen.has(key))return false;
      seen.add(key);return true;
    });
    f.cursor=got.cursor!==cursor?got.cursor||"":"";
  } catch(e){if(f.request===token){f.failed=true;f.items=f.items||[];toast(e.message,true);}}
  finally{if(f.request===token)f.busy=false;}
}
async function imFeedMore(btn){
  if(I.feed.busy)return;
  if(btn){btn.disabled=true;btn.textContent="Загружаю…";}
  await imFeedLoad(true);
  if(S.tab==="imagine"&&I.civ==="feed")render();
}

/* Image prompt and settings */
async function imShot(list, i) {
  const rows=list==="feed"?I.feed.items:list==="direct"?I.direct:I.page?.examples;
  const x=rows?.[i];
  if (!x) return;
  I.shot = x;
  const indices=rows.map((_,j)=>j).filter(j=>list!=="feed"||imMatches(rows[j],I.feed.query||""));
  const pos=indices.indexOf(i);
  const nav=(step,label)=>`<button class="btn small ghost" ${indices[pos+step]==null?"disabled":""} onclick="imShot(${J(list)},${indices[pos+step]??0})">${label}</button>`;
  const nums = [x.model && `модель ${x.model}`, x.base, x.steps && `шагов ${x.steps}`, x.cfg && `CFG ${x.cfg}`, x.sampler, x.seed && `зерно ${x.seed}`, x.size, x.author && `@${x.author}`].filter(Boolean);
  sheet(`<div class="viewer civ-view">${indices.length>1?`<div class="row between">${nav(-1,"Назад")}<span class="muted">${pos+1} / ${indices.length}</span>${nav(1,"Дальше")}</div>`:""}${civImg(x.full || x.thumb)}
    <div class="chips">${nums.map((n) => `<span class="chip">${esc(n)}</span>`).join("")}</div>
    ${x.prompt ? `<label class="f">Промпт</label><div class="prompt-box">${esc(x.prompt)}</div>` : `<p class="faint">Промпта автор не оставил.</p>`}
    ${x.negative ? `<details class="more"><summary>Негатив</summary><div class="prompt-box">${esc(x.negative)}</div></details>` : ""}
    ${stripTags(x.prompt)?'<small class="muted">«Взять промпт» меняет только текст. «С параметрами» переносит также негатив, зерно, шаги и размер.</small>':""}
    <div class="im-acts">
      ${stripTags(x.prompt) ? `<button class="btn grow" onclick="imTake()">Взять промпт</button><button class="btn ghost grow" onclick="imTakeSettings()">С параметрами</button>
      <button class="btn ghost grow" onclick="copyText(I.shot.prompt)">Копировать текст</button><button class="btn ghost grow" onclick="imRework()">Адаптировать с Элизой</button>` : ""}
      <button class="btn ghost grow" onclick="imShotRef(this)">Образцом</button>
      <button class="btn ghost grow" onclick="imLink(I.shot.link)">На Civitai</button></div>
    ${(x.resources || []).length ? `<label class="f">Чем нарисовано · нажми — страница модели</label><div class="list" id="imRes"><div class="item faint">Узнаю…</div></div>` : ""}</div>`, "viewer");
  if ((x.resources || []).length) {
    try {
      const got = await st("resources", { items: x.resources });
      if (I.shot !== x) return;
      I.res = got.items || [];
      const box = $("#imRes");
      if (box) box.innerHTML = I.res.map((r, k) => r.model_id ? `<button type="button" class="item nav" onclick="imModelOpen(${r.model_id})"><div class="grow"><div class="t">${esc(r.name)}</div>
        <div class="s">${esc([r.kind, r.version, r.base, r.weight != null ? `вес ${r.weight}` : ""].filter(Boolean).join(" · "))}</div></div>${r.have ? `<span class="chip">${icon("check")}есть</span>` : ""}</button>` : `<div class="item"><div class="grow"><div class="t">${esc(r.name)}</div>
        <div class="s">${esc([r.kind, r.version, r.base, r.weight != null ? `вес ${r.weight}` : ""].filter(Boolean).join(" · "))}</div></div>${r.have ? `<span class="chip">${icon("check")}есть</span>` : ""}</div>`).join("") || `<div class="item faint">Не узнала.</div>`;
    } catch (e) { if (I.shot !== x) return; const box = $("#imRes"); if (box) box.innerHTML = `<div class="item faint">${esc(e.message)}</div>`; }
  }
}
const stripTags = (p) => String(p || "").replace(/<(lora|lyco|hypernet):[^>]*>/g, "").split(",").map((s) => s.trim()).filter(Boolean).join(", ");
function imTake() {
  const prompt=stripTags(I.shot.prompt);
  if(!prompt)return;
  IF.prompt=prompt;
  imSave();closeSheet();I.status="Промпт перенесён. Негатив и настройки сохранены.";S.imgSeg="draw";go("imagine");
}
function imTakeSettings() {
  const x = I.shot, m = String(x.size || "").match(/^(\d+)\s*[x×]\s*(\d+)$/);
  const fit = (n) => (n >= 256 && n <= 2048 ? Math.round(n / 64) * 64 : 0);
  Object.assign(IF, { prompt: stripTags(x.prompt), negative: x.negative || "", seed: x.seed != null ? String(x.seed) : "", steps: x.steps ? String(x.steps) : "" });
  if (m && fit(+m[1]) && fit(+m[2])) Object.assign(IF, { size: "custom", w: String(fit(+m[1])), h: String(fit(+m[2])) });
  imSave(); closeSheet(); I.status = "Промпт и параметры перенесены. Модель осталась прежней."; S.imgSeg = "draw"; go("imagine");
}
function imRework() { const x = I.shot; imAssistGo(true, "Переложи этот промпт с Civitai под нашу модель: сохрани сюжет и манеру.", stripTags(x.prompt)); }
async function imShotRef(btn) {
  const shot = I.shot;
  btn.disabled = true;
  try {
    const got = await st("thumb", { url: shot.full || shot.thumb });
    if (btn.isConnected && I.shot === shot) imRef(got.path, shot.thumb);
  } catch (e) {
    if (btn.isConnected && I.shot === shot) { btn.disabled = false; toast(e.message, true); }
  }
}
function imLink(url) {
  if (!/^https:\/\/civitai\.(com|red)\//.test(url || "")) return;
  try { has("6.1") && tg?.openLink ? tg.openLink(url) : window.open(url, "_blank"); } catch (_) { window.open(url, "_blank"); }
}

async function imShop() {
  const s = I.shop;
  if (s.items === null) await imShopLoad(false);
  const filters = imRow("Что", pills([["lora", "LoRA"], ["checkpoint", "модели"], ["slider", "слайдеры"], ["tool", "инструменты"], ["all", "всё"]], s.kind, "imShopSet.bind(null,'kind')"))
    + imRow("Семейство", pills(BASES.map((b) => [b, b || "любое"]), s.base, "imShopSet.bind(null,'base')"))
    + imRow("За", pills([["Day", "день"], ["Week", "неделю"], ["Month", "месяц"], ["Year", "год"], ["AllTime", "всё время"]], s.period, "imShopSet.bind(null,'period')"))
    + imRow("Порядок", pills([["Most Downloaded", "скачивают"], ["Highest Rated", "хвалят"], ["Newest", "новые"]], s.sort, "imShopSet.bind(null,'sort')"));
  return `<div class="row" style="gap:8px"><input class="field grow" id="imQ" placeholder="поиск: «pixel art», «detail slider», имя модели…" value="${esc(s.query)}" onkeydown="if(event.key==='Enter'){imShopSet('query',this.value)}">
      <button class="btn" onclick="imShopSet('query',$('#imQ').value)" aria-label="искать">${icon("search")}</button></div>
    <details class="more im-filters"><summary>Фильтры</summary><div>${filters}</div></details>
    ${s.busy && !s.items?.length ? `<div class="skel"></div>` : s.items?.length ? `<div class="civ">${s.items.map(imCard).join("")}</div>
    ${s.cursor ? imSentinel("imShopMore") : ""}` : emptyBox("search", "Ничего не нашлось.")}`;
}
function imBadge(o) {
  if (!o.tool) return o.nsfw ? "18+" : "";
  return (o.tags || []).includes("slider") || /slider/i.test(o.name || "") ? "слайдер" : "инструмент";
}
const imGood = (n) => /^(под нашу|всё в одном|VAE и энкодер)/.test(n || "");
function imCard(o, i) {
  const badge = imBadge(o);
  return `<div class="card offer" role="button" tabindex="0" aria-label="Открыть ${esc(o.name)}" onclick="imModelOpen(${Number(o.model_id) || 0})"><div class="ph">${civImg(o.preview)}${badge ? `<span class="badge">${esc(badge)}</span>` : ""}</div>
    <div class="body"><div class="t">${esc(o.name)}</div><div class="s">${esc([o.type, o.base, o.size].filter(Boolean).join(" · "))}</div>
      ${o.support ? `<div class="s ${imGood(o.support) ? "good" : "warn"}">${esc(clip(o.support, 70))}</div>` : ""}
      <div class="s num">${o.downloads ? Number(o.downloads).toLocaleString("ru") + " скачиваний" : ""}</div>
      ${o.have ? `<span class="chip">${icon("check")}уже есть</span>` : `<button class="btn small" onclick="event.stopPropagation();imInstall(${Number(o.version_id) || 0},${J(o.name)},${J(o.size || "")},this)">${icon("download")}Поставить</button>`}</div></div>`;
}
function imShopSet(k, v) { I.shop[k] = v; I.shop.items = null; render(); }
async function imShopLoad(more) {
  const s=I.shop,token=Symbol();
  s.request=token;s.busy=true;
  try {
    const got = await st("browse", { kind: s.kind, base: s.base, period: s.period, sort: s.sort, query: s.query, cursor: more ? s.cursor : "" });
    if(s.request!==token)return;
    const seen=new Set();
    s.items=[...(more?s.items||[]:[]),...(got.items||[])].filter(x=>{
      if(seen.has(x.model_id))return false;
      seen.add(x.model_id);return true;
    });
    s.cursor=more&&got.cursor===s.cursor?"":got.cursor||"";
  } catch (e) { if(s.request===token){s.items=s.items||[];s.cursor="";toast(e.message,true);} }
  finally{if(s.request===token)s.busy=false;}
}
async function imShopMore() { await imShopLoad(true); if (S.tab === "imagine" && I.civ === "shop") render(); }

/* Model versions, description and gallery */
async function imModelOpen(id, version = "") {
  if (!id) return;
  sheet(`<div id="imPage"><div class="skel"></div></div>`, "tall");
  const box=$("#imPage");
  try {
    const p=await st("model",{model_id:id,version});
    if(!box.isConnected)return;
    I.page=p;
    version=p.example_version||version;
    box.innerHTML = `<h2>${esc(p.name)}</h2>
      <p class="faint">${esc([p.type, p.creator && "@" + p.creator, p.downloads != null && Number(p.downloads).toLocaleString("ru") + " скачиваний", p.rating != null && `${p.rating} 👍`].filter(Boolean).join(" · "))}</p>
      ${(p.tags || []).length ? `<div class="chips">${p.tags.map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</div>` : ""}
      <label class="f">Версии</label>
      <div class="list">${(p.versions || []).map((v) => `<div class="item"><div class="grow"><div class="t">${esc(v.name)}</div>
        <div class="s">${esc([v.base, v.size, v.published].filter(Boolean).join(" · "))}</div>
        ${v.support ? `<div class="s ${imGood(v.support) ? "good" : "warn"}">${esc(v.support)}</div>` : ""}
        <div class="chips"><button class="pill ${v.name===version?"on":""}" onclick="imModelOpen(${Number(id)},'id:${Number(v.id)}')">Примеры</button>
        ${v.triggers?`<button class="pill" onclick="copyText(${J(v.triggers)})">Копировать теги</button>`:""}</div>
        ${v.triggers ? `<div class="s">триггеры: ${esc(clip([].concat(v.triggers).join(", "), 160))}</div>` : ""}</div>
        ${v.have ? `<span class="chip">${icon("check")}есть</span>` : `<button class="btn small" onclick="imInstall(${Number(v.id) || 0},${J(p.name + " · " + v.name)},${J(v.size || "")},this)">${icon("download")}</button>`}</div>`).join("")}</div>
      ${p.examples_note ? `<p class="faint" role="status">${esc(p.examples_note)}</p>` : ""}
      ${(p.examples || []).length ? `<label class="f">Примеры генераций${version ? " · " + esc(version) : ""} · нажми — промпт и числа</label>
        <div class="shots">${p.examples.map((x, i) => `<button type="button" class="ph" onclick="imShot('examples',${i})">${civImg(x.thumb)}</button>`).join("")}</div>` : ""}
      ${p.about ? `<details class="more"><summary>Описание</summary><div style="white-space:pre-wrap">${esc(p.about)}</div></details>` : ""}
      <button class="btn ghost wide" style="margin-top:14px" onclick="imLink(I.page.link)">Открыть на Civitai</button>`;
  } catch (e) { if(box.isConnected){closeSheet(); toast(e.message, true);} }
}

async function imInstall(vid, name, size, btn) {
  if (!vid) return;
  if (!(await confirmAsk(`Поставить «${name}»${size ? ` (${size})` : ""} на компьютер Элизы?`))) return;
  if (btn) btn.disabled = true;
  try {
    const r = await st("civitai_install", { version_id: vid });
    toast(clip(String(r.text || "ставлю"), 180));
    I.jobs = (await st("civitai_install")).jobs || {}; I.cat = null; I.inst.items = null;
    closeSheet(true); S.imgSeg = "civitai"; go("imagine");
  } catch (e) { if (btn) btn.disabled = false; toast(e.message, true); }
}
function imJobsPoll() {
  clearTimeout(I.jobsTimer);
  I.jobsTimer = setTimeout(async () => {
    if (S.tab !== "imagine" || S.imgSeg !== "civitai" || document.querySelector(".sheet")) return imJobsPoll();
    try { I.jobs = (await st("civitai_install")).jobs || {}; render(); } catch (_) { imJobsPoll(); }
  }, 4000);
}

async function imInst() {
  const n = I.inst;
  if (n.items === null) n.items = (await st("installed")).items || [];
  const rows = n.items.filter((x) => !n.by || (n.by === "tool" ? x.tool : x.kind === n.by && !(n.by === "LoRA" && x.tool)));
  afterHooks.push(imCovers);
  return `${pills([["", "всё"], ["модель", "модели"], ["LoRA", "LoRA"], ["tool", "слайдеры и инструменты"]], n.by, "imInstBy")}
    <button class="btn ghost small" style="margin:4px 0 8px" onclick="imUpdates(this)">${icon("refresh")}Проверить обновления</button>
    <div class="list">${rows.map((x) => { const i = n.items.indexOf(x); return `<div class="item inst"><div class="ph sm" data-cover="${i}">${x.cover ? civImg(x.cover, "ok") : icon("image")}</div>
      <div class="grow"><div class="t">${esc(x.title)}</div><div class="s">${esc([x.kind, x.tool ? "инструмент" : "", x.base, x.version, x.size_gb ? x.size_gb + " ГБ" : ""].filter(Boolean).join(" · "))}</div>
        ${x.update?.version_id ? `<button class="btn small" style="margin-top:6px" onclick="imInstall(${Number(x.update.version_id)},${J(x.title + " · " + x.update.name)},'',this)">Обновить: ${esc(x.update.name)}</button>` : ""}</div>
      <button class="btn ${n.confirm === x.path ? "danger" : "ghost"} small" onclick="imRemove(${i})">${n.confirm === x.path ? "Да, в корзину" : icon("trash")}</button></div>`; }).join("") || `<div class="item faint">Пусто.</div>`}</div>`;
}
function imInstBy(v) { I.inst.by = v; render(); }
function imCovers() {
  (I.inst.items || []).forEach(async (x, i) => {
    if (x.coverAsked || !x.model_id) return;
    x.coverAsked = true;
    try {
      const c = await st("cover", { model_id: x.model_id, version: x.version || "", base: x.base || "" });
      x.cover = c.cover || ""; x.update = c.update || {};
      const cell = document.querySelector(`[data-cover="${i}"]`);
      if (cell && x.cover) cell.innerHTML = civImg(x.cover, "ok");
      if (x.update.version_id && S.tab === "imagine" && I.civ === "inst" && !document.querySelector(".sheet")) render();
    } catch (_) { /* Optional cover */ }
  });
}
async function imRemove(i) {
  const x = I.inst.items[i];
  if (I.inst.confirm !== x.path) { I.inst.confirm = x.path; render(); return; }
  I.inst.confirm = "";
  try { const r = await st("remove", { path: x.path }); toast(clip(r.text || "в корзине", 160)); I.inst.items.splice(i, 1); I.cat = null; render(); }
  catch (e) { toast(e.message, true); render(); }
}
async function imUpdates(btn) {
  btn.disabled = true; btn.textContent = "Проверяю…";
  try {
    const got = await st("civitai_updates");
    const items = got.items || [];
    if (!items.length) { toast("Всё установленное — последних версий"); btn.disabled = false; btn.innerHTML = icon("refresh") + "Проверить обновления"; return; }
    sheet(`<h2>Обновления</h2><div class="list">${items.map((u) => `<div class="item"><div class="grow"><div class="t">${esc(u.title)}</div>
      <div class="s">${esc(u.ours || "")} → <b>${esc(u.newest || "")}</b> · ${esc(u.base || "")} · ${esc(u.size || "")}</div></div>
      <button class="btn small" onclick="imInstall(${Number(u.version_id) || 0},${J(u.title)},${J(u.size || "")},this)">${icon("download")}</button></div>`).join("")}</div>`);
  } catch (e) { toast(e.message, true); }
  btn.disabled = false; btn.innerHTML = icon("refresh") + "Проверить обновления";
}

/* Techniques learned from Civitai */
async function imStudy() {
  if (I.techs === null) I.techs = (await st("techniques")).techniques || [];
  const list = I.techs, used = list.reduce((a, t) => a + (t.used || 0), 0);
  return `<p class="faint" style="margin:0 4px 10px">${list.length
      ? `Приёмов: ${list.length} · в промптах применены ${used} раз. Проваленные пробой (ниже 2,5 из 5) в промпты не идут.`
      : "Приёмов пока нет: учёба картинкам идёт в общем круге учёбы, первый урок — в ближайший простой."}</p>
    <div class="list">${list.map((t) => { const last = (t.tries || []).slice(-1)[0];
      return `<div class="item"><div class="grow"><div class="t">${esc(t.technique)} — ${esc(t.model || "")}</div><div class="s" style="color:var(--dim)">${esc(t.how || "")}</div>
        <div class="s">применён ${t.used || 0} раз${last ? ` · проба ${last.score}/5: ${esc(last.note || "")}` : ""}</div></div></div>`; }).join("")}</div>`;
}

function imCompare(path){
  if(!I.compare||I.compare.path===path){
    I.compare={path,src:I.passport.src};closeSheet();toast("Открой вторую картинку и нажми «Сравнить»");return;
  }
  const a=I.compare.src,b=I.passport.src;
  sheet(`<h2>Сравнение</h2><div class="compare-img"><img alt="Первая версия" src="${esc(a)}"><img alt="Вторая версия" src="${esc(b)}"></div>
    <input type="range" aria-label="Граница сравнения" style="width:100%;min-height:44px" oninput="this.previousElementSibling.style.setProperty('--split',this.value+'%')">
    <button class="btn ghost wide" onclick="I.compare=null;closeSheet()">Завершить сравнение</button>`,"tall");
}
