/* Share settings across mobile, desktop and private chat. */
"use strict";

const IB = { state: {}, note: "", revision: 0, timer: null, queue: Promise.resolve() };

function imBy(rows, value) {
  const exact = rows.filter((r) => r.name === value);
  if (exact.length === 1) return exact[0];
  const titles = rows.filter((r) => r.title === value);
  return titles.length === 1 ? titles[0] : null;
}

function imNormalize() {
  const models = I.cat.models || [], loras = I.cat.loras || [];
  const model = imBy(models, IF.model) || imBy(models, I.cat.menu) || models[0];
  IF.model = model?.name || "";
  const names = [], weights = {};
  for (const old of IF.on) {
    const l = imBy(loras, old);
    if (!l || names.includes(l.name)) continue;
    names.push(l.name);
    weights[l.name] = IF.weights[l.name] ?? IF.weights[old] ?? (l.tool ? 1 : 0.75);
  }
  IF.on = names; IF.weights = weights; imSave();
}

const imSelected = () => IF.on.map((name) => (I.cat?.loras || []).find((l) => l.name === name)).filter((l) => l && imFits(l));
const imSelection = () => ({ model: IF.model, loras: imSelected().map((l) => ({ name: l.name, weight: imWeight(l) })) });
const imLoraSpec = () => imSelected().map((l) => `${l.name}:${imWeight(l).toFixed(2)}`).join(",");

function imBundleRestore(data, activate = false) {
  IB.state = data || {};
  const active = IB.state.active;
  if (!active?.model) return;
  IF.model = active.model;
  IF.on = []; IF.weights = {};
  let missing = !(I.cat.models || []).some((m) => m.name === active.model);
  for (const row of active.loras || []) {
    if (!(I.cat.loras || []).some((l) => l.name === row.name)) { missing = true; continue; }
    IF.on.push(row.name); IF.weights[row.name] = row.weight;
  }
  if (activate) IF.engine = "imagine";
  IB.note = missing ? "В подборке есть отсутствующие файлы. Проверь модель и LoRA перед рисованием."
    : "Общий выбор с десктопом и личным чатом";
  imSave();
}

function imBundleNote() {
  const node = $("#imBundleNote");
  if (node) node.textContent = IB.note;
}

function imBundleQueue(op, selection, name, revision) {
  const job = IB.queue.catch(() => {}).then(() => st("bundle", { op, ...selection, ...(name ? { name } : {}) })).then((data) => {
    if (revision === IB.revision) {
      IB.state = data; if (I.cat) I.cat.bundles = data;
      if (op === "activate") imBundleRestore(data, true);
      else IB.note = "Выбор сохранён · используется и в личном чате";
      imBundleNote();
    }
    return data;
  }).catch((e) => {
    if (revision === IB.revision) { IB.note = "Выбор не сохранён: " + e.message; imBundleNote(); }
    throw e;
  });
  IB.queue = job;
  job.catch(() => {}); // Background saves report errors in the form.
  return job;
}

function imRemember() {
  imSave();
  if (!S.me?.owner || IF.engine === "comfy") return;
  clearTimeout(IB.timer);
  const revision = ++IB.revision, selection = imSelection();
  IB.note = "Сохраняю выбор…"; imBundleNote();
  IB.timer = setTimeout(() => {
    IB.timer = null;
    imBundleQueue("set", selection, "", revision);
  }, 300);
}

async function imBundleFlush() {
  if (!S.me?.owner || IF.engine === "comfy") return;
  if (IB.timer !== null) {
    clearTimeout(IB.timer); IB.timer = null;
    imBundleQueue("set", imSelection(), "", IB.revision);
  }
  await IB.queue;
}

function imBundleView() {
  if (!S.me?.owner || IF.engine === "comfy") return "";
  const saved = IB.state.saved || [];
  return `<section class="card im-bundles" aria-label="Подборки модели и LoRA">
    <div class="row between"><b>${esc(IB.state.active_name || "Текущий выбор")}</b>
      <button class="btn ghost small" onclick="imBundleReload()" aria-label="Обновить подборки">${icon("refresh")}</button></div>
    <label class="f" for="imBundlePick">Сохранённые подборки</label>
    <select class="field" id="imBundlePick" onchange="if(this.value) imBundleActivate(this.value)">
      <option value="">Выбрать подборку…</option>${saved.map((b) => `<option value="${esc(b.name)}">${esc(b.name)} · ${(b.selection?.loras || []).length} LoRA</option>`).join("")}</select>
    <button class="btn ghost small wide" onclick="imBundleSaveDialog()">${icon("plus")}Сохранить подборку</button>
    <p class="faint im-note" id="imBundleNote" role="status" aria-live="polite">${esc(IB.note || "Выбор модели и весов запоминается автоматически")}</p>
  </section>`;
}

function imBundleSaveDialog() {
  sheet(`<h2>Сохранить подборку</h2><label class="f" for="imBundleName">Название</label>
    <input class="field" id="imBundleName" maxlength="60" value="${esc(IB.state.active_name || "")}" placeholder="Например: тёплая акварель">
    <p class="faint">Модель, порядок LoRA и веса. Повтор названия обновит сохранённую подборку.</p>
    <button class="btn wide" onclick="imBundleSave(this)">Сохранить</button>`);
  $("#imBundleName").focus();
}

async function imBundleSave(button) {
  const name = ($("#imBundleName")?.value || "").trim();
  if (!name) return toast("Дай подборке название", true);
  clearTimeout(IB.timer); IB.timer = null;
  button.disabled = true;
  try {
    await imBundleQueue("save", imSelection(), name, ++IB.revision);
    closeSheet(); render(); toast("Подборка сохранена");
  } catch (e) { button.disabled = false; toast(e.message, true); }
}

async function imBundleActivate(name) {
  clearTimeout(IB.timer); IB.timer = null;
  IB.note = "Загружаю подборку…"; imBundleNote();
  try {
    await imBundleQueue("activate", {}, name, ++IB.revision);
    render();
  } catch (e) { toast(e.message, true); }
}

async function imBundleReload() {
  try {
    await imBundleFlush();
    await imCatalog(true); render();
  } catch (e) { toast(e.message, true); }
}
