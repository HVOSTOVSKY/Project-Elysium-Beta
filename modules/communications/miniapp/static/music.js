/* Personal studio delivery controls */
const musicState = { tracks: [], draft: {caption:"", lyrics:"", duration:"", bpm:"", seed:"", sampler:"midpoint", steps:"16", redo:"16"},
  manual:false, source:null, busy:false, timer:0, epoch:0 };
Object.assign(musicState.draft, studioStoreMusic());
function studioStoreMusic(){
  try { return JSON.parse(localStorage.getItem(jobKey+".music")||"{}"); } catch (_) { return {}; }
}
function saveMusic(){
  try { localStorage.setItem(jobKey+".music",JSON.stringify(musicState.draft)); } catch (_) {}
}
const musicCall = (action, args={}) => api("music", {}, { ...args, action });

async function shareMedia(button, body) {
  if (button.disabled) return;
  const label = button.innerHTML;
  button.disabled = true; button.textContent = "Отправляю…";
  try {
    const result = await api("share", {}, body);
    if (!result.sent) throw new Error("Проверь личный чат с Элизой");
    button.textContent = "Отправлено"; haptic("success");
    toast("Отправлено в личный чат с Элизой");
  } catch (e) {
    button.innerHTML = label; button.disabled = false; toast(e.message, true);
  }
}

const musicProfiles = [
  ["Черновик", "ab3", "15"], ["Стандарт", "midpoint", "16"],
  ["Высокое качество", "midpoint", "24"], ["Максимальное качество", "midpoint", "32"]
];

function musicProfile() {
  const d = musicState.draft;
  return musicProfiles.findIndex(([,sampler,steps]) =>
    d.sampler === sampler && d.steps === steps && d.redo === "16");
}

function setMusicProfile(select) {
  const [,sampler,steps] = musicProfiles[select.value];
  Object.assign(musicState.draft, {sampler, steps, redo:"16"});
  saveMusic();
  for (const name of ["sampler", "steps", "redo"])
    select.form.elements[name].value = musicState.draft[name];
}

function musicEdit(field) {
  if (!field.name) return;
  if (field.name==="coverMode"){musicState.draft.coverMode=field.value;render();return;}
  musicState.draft[field.name] = field.value; saveMusic();
  if (["sampler","steps","redo"].includes(field.name))
    $("#musicProfile").value = String(musicProfile());
}

function viewMusic() {
  const m = musicState, d = m.draft;
  afterHooks.push(() => refreshMusic(++m.epoch));
  return `<section class="card music-compose">
    <div class="row between"><span class="eyebrow">ACE-Music Flash</span>${icon("music")}</div>
    <h2>${m.source ? "Новый кавер" : "Создать трек"}</h2>
    ${m.source ? `<p class="music-name">${esc(m.source.caption)}</p><p class="muted">По умолчанию сохраним темп и тональность. Оставь слова пустыми, чтобы сохранить исходные.</p>
    <button class="btn small ghost" onclick="musicCover(null)">Убрать исходник</button>` : ""}
    ${S.me?.owner&&!m.source?`<details><summary>Кавер из файла</summary><p class="muted">До 5 минут. Для разбора мелодии подготовим моно 24 кГц.</p>
    <input class="field" type="file" accept="audio/*" onchange="musicUpload(this)"></details>`:""}
    <form onsubmit="startMusic(event)" oninput="musicEdit(event.target)">
    ${m.source ? `<label class="f" for="coverSource">Источник мелодии</label>
    <select class="field" id="coverSource" name="coverMode"><option value="score" ${m.source.reference?"disabled":""}>Партитура ACE</option><option value="audio" ${d.coverMode === "audio" ? "selected" : ""}>Разобрать запись · дольше</option><option value="custom" ${d.coverMode==="custom"?"selected":""}>Свой темп из параметров</option></select>` : ""}
    <label class="f" for="musicCaption">${m.source ? "Новый стиль" : "Как звучит трек"}</label>
    <textarea id="musicCaption" class="field" name="caption" required maxlength="4096" placeholder="Ночной синтвейв, тёплый бас, мягкий женский вокал">${esc(d.caption)}</textarea>
    <details ${d.lyrics ? "open" : ""}><summary>Текст песни</summary>
    <textarea class="field" name="lyrics" aria-label="Текст песни" maxlength="4096" placeholder="[Verse]">${esc(d.lyrics)}</textarea></details>
    ${m.source ? "" : `<div id="musicLength">${musicLength()}</div>`}
    <label class="f" for="musicProfile">Качество генерации</label>
    <select class="field" id="musicProfile" onchange="setMusicProfile(this)">
      <option value="-1" disabled ${musicProfile() < 0 ? "selected" : ""}>Свои настройки</option>
      ${musicProfiles.map(([label],i) => `<option value="${i}" ${musicProfile() === i ? "selected" : ""}>${label}</option>`).join("")}
    </select>
    <details><summary>Расширенные параметры</summary>
    <label class="f">Сэмплер<select class="field" name="sampler">
      ${["midpoint","ab3","euler16"].map(v => `<option ${d.sampler === v ? "selected" : ""}>${v}</option>`).join("")}
    </select></label>
    <div class="music-fields">
    <label>Шаги (1–100)<input class="field" name="steps" type="number" required min="1" max="100" value="${esc(d.steps)}"></label>
    <label>Стык · Redo<select class="field" name="redo">
      ${["12","16","32"].map(v => `<option ${d.redo === v ? "selected" : ""}>${v}</option>`).join("")}
    </select></label></div>
    <div class="music-fields">
    ${m.source && d.coverMode!=="custom" ? "" : `<label>Темп, BPM<input class="field" type="number" name="bpm" min="20" max="300" placeholder="Авто" value="${esc(d.bpm)}"></label>`}
    <label>Зерно<input class="field" name="seed" type="number" min="0" placeholder="Авто" value="${esc(d.seed)}"></label></div>
    </details>
    <button id="musicStart" class="btn wide" type="submit" ${m.busy ? "disabled" : ""}>${icon("music")}${m.source ? "Создать кавер" : "Создать трек"}</button>
    <p class="faint">Пока студия пишет музыку, Элиза может не отвечать. Эту вкладку можно закрыть.</p></form>
    </section>${queueBox()}<div class="row between"><h2>Мои треки</h2><button class="btn small ghost" onclick="refreshMusic(++musicState.epoch)">Обновить</button></div>
    <div id="musicNotice" role="status"></div><div id="musicTracks"><div class="skel"></div></div>`;
}

function musicLength() {
  const m = musicState;
  return m.manual ? `<div class="row"><label class="grow">Длина в секундах
    <input class="field" type="number" name="duration" required min="1" max="600" placeholder="1–600" value="${esc(m.draft.duration)}"></label>
    <button class="btn ghost" type="button" onclick="musicDuration(false)">Авто</button></div>`
    : `<div class="row between"><strong>Длина · Авто</strong>
    <button class="btn ghost small" type="button" onclick="musicDuration(true)">Ввести длину трека вручную</button></div>`;
}

function musicDuration(manual) {
  musicState.manual = manual;
  $("#musicLength").innerHTML = musicLength();
  if (manual) $("#musicLength input").focus();
}

function musicCover(id) {
  const m = musicState;
  m.source = m.tracks.find(t => t.id === id) || null;
  m.draft.coverMode=m.source?.reference?"audio":"score";
  m.draft.caption = ""; m.draft.lyrics = ""; m.draft.seed = "";
  render(); window.scrollTo({top:0, behavior:"smooth"});
}

function musicCard(t) {
  const status = {queued:"В очереди", running:"Генерация", stopping:"Останавливаю", stopped:"Остановлено",
    complete:"Готово", failed:"Ошибка"}[t.status] || "Подготовка";
  const info = [t.position && "№"+t.position,t.status === "running" && t.phase === "score" ? "Разбираю мелодию" : status, t.seconds && Math.round(t.seconds)+" с", t.bpm && t.bpm+" BPM", t.keyscale].filter(Boolean);
  return `<article class="card song" data-id="${esc(t.id)}">
    <div class="eyebrow">${esc(info.join(" · "))}</div><h3 class="music-name">${esc(t.caption)}</h3>
    ${t.warning ? `<p class="muted">${esc(t.warning)}</p>` : ""}
    ${t.status==="complete" && t.reference ? `<button class="btn wide" onclick="musicCover(${J(t.id)})">Кавер по записи</button>` : t.status === "complete" ? `<div class="seg"><button class="on" onclick="musicListen(this,false)">Оригинал</button>
      <button onclick="musicListen(this,true)">Мягче верха</button></div>
      <div class="music-player"><button class="btn wide ghost" onclick="musicListen(this,false)">${icon("play")}Слушать</button></div>
      <div class="row"><button class="btn ghost grow" onclick="musicCover(${J(t.id)})">Кавер</button>
      <button class="btn grow music-send" onclick="shareMedia(this,{kind:'music',id:${J(t.id)},soft:this.closest('article').dataset.soft==='1'})">${icon("send")}В чат</button></div>
      <button class="btn ghost small wide music-meter" onclick="musicMeter(this)">Измерить звук</button>
      <div class="meter" aria-live="polite"></div>
      <details><summary>Разбор и экспорт</summary>
      <div class="studio-actions">${[["midi","MIDI по нотам"],["audio_midi","MIDI по звуку"],["stems","4 стема"]].map(([k,v])=>`<button class="btn ghost small" ${[t.midi_status,t.stem_status].includes("running")?"disabled":""} onclick="musicProcess(this,'${k}')">${v}</button>`).join("")}</div>
      <p class="muted">${[t.midi_status,t.stem_status].includes("running")?"Идёт разбор…":[t.midi_status,t.stem_status].includes("failed")?"Разбор не удался. Повтори попытку.":""}</p>
      <div class="studio-actions">${(t.exports||[]).map(k=>`<button class="btn small" onclick="shareMedia(this,{kind:'export',id:${J(t.id)},part:${J(k)}})">В чат · ${esc(k)}</button>`).join("")}</div>
      <label>Сохранить начало, секунд<input class="field" type="number" min="0.1" step="0.1" max="${Number(t.seconds)}"></label>
      <button class="btn ghost" onclick="musicProcess(this,'retake')">Переписать конец</button></details>`
    : t.message ? `<p>${esc(t.message)}</p>${t.reference?"":`<button class="btn ghost" onclick="musicRetry(${J(t.id)})">Вернуть в редактор</button>`}` : ["queued","running"].includes(t.status) ?
    `<button class="btn small ghost" onclick="stopMusic(this)">Остановить</button>` : ""}</article>`;
}

async function refreshMusic(epoch) {
  const m = musicState;
  clearTimeout(m.timer);
  if (S.tab !== "music") return;
  const list = $("#musicTracks"), note = $("#musicNotice");
  if (!list) return;
  let retry = false;
  try {
    const {tracks} = await musicCall("list");
    if (epoch !== m.epoch || !list.isConnected) return;
    note.textContent = "";
    m.tracks = tracks;
    const current = new Map([...list.querySelectorAll("article")].map(el => [el.dataset.id, el]));
    list.querySelectorAll(".skel,.empty").forEach(el => el.remove());
    let before = null;
    for (const t of [...tracks].reverse()) {
      let node = current.get(t.id);
      const signature = JSON.stringify([t.status,t.phase,t.position,t.midi_status,t.stem_status,t.exports]);
      if (!node || node.dataset.signature !== signature) {
        const tmp = document.createElement("div"); tmp.innerHTML = musicCard(t);
        node?.remove(); node = tmp.firstElementChild; node.dataset.status = t.status; node.dataset.signature=signature;
        list.insertBefore(node, before);
      }
      current.delete(t.id); before = node;
    }
    current.forEach(el => el.remove());
    if (!tracks.length) list.innerHTML = emptyBox("music","Здесь появятся твои треки");
    retry = tracks.some(t => [t.midi_status,t.stem_status].includes("running") || ["running","queued","stopping"].includes(t.status));
    $("#musicStart").disabled = m.busy;
  } catch (e) {
    if (epoch !== m.epoch || !list.isConnected) return;
    note.textContent = e.message;
    retry = !e.status || e.status >= 500;
  }
  if (retry) m.timer = setTimeout(() => refreshMusic(epoch), 5000);
}

async function startMusic(event) {
  event.preventDefault();
  const m = musicState;
  if (m.busy) return;
  m.busy = true; $("#musicStart").disabled = true;
  try {
    const {duration, coverMode, ...body} = m.draft;
    if (m.source) { body.id = m.source.id; body.from_audio = coverMode === "audio"; body.custom=coverMode==="custom"; }
    else if (m.manual) body.duration = duration;
    await musicCall(m.source ? "cover" : "generate", body);
    toast("Запрос принят"); haptic("success");
  } catch (e) { toast(e.message, true); }
  finally {
    m.busy = false;
    if (S.tab === "music") { $("#musicStart").disabled = false; refreshMusic(++m.epoch); }
  }
}

async function stopMusic(button) {
  button.disabled = true;
  try { await musicCall("stop", {id:button.closest("article").dataset.id}); }
  catch (e) { toast(e.message, true); }
  finally { refreshMusic(++musicState.epoch); }
}

async function musicListen(button, soft) {
  const card = button.closest("article"), slot = card.querySelector(".music-player");
  if (card.dataset.loading) return;
  card.dataset.loading = "1";
  const old = $("#playerDock").dataset.id===card.dataset.id ? $("#playerDock audio") : null, position = old?.currentTime || 0;
  old?.pause();
  const share = card.querySelector(".music-send");
  share.disabled = true;
  slot.textContent = "Загружаю запись…";
  try {
    const {audio} = await musicCall("play", {id:card.dataset.id, soft});
    if (!card.isConnected) return;
    const player = document.createElement("audio");
    player.controls = true; player.src = "data:audio/mpeg;base64," + audio;
    player.onloadedmetadata = () => { player.currentTime = position; };
    slot.textContent="В плеере · "+(soft?"Мягче верха":"Оригинал");
    studioPlayer(player,card.dataset.id,card.querySelector(".music-name")?.textContent||"Музыка");
    card.dataset.soft = soft ? "1" : "0";
    if(card.querySelector(".meter").textContent) musicMeter(card.querySelector(".meter").previousElementSibling);
    card.querySelectorAll(".seg button").forEach((el,i) => el.classList.toggle("on",!!i === soft));
    share.disabled = false; share.innerHTML = icon("send")+"В чат";
    document.querySelectorAll(".song audio").forEach(el => { if (el !== player) el.pause(); });

  } catch (e) { slot.textContent = e.message; share.disabled = false; }
  finally { delete card.dataset.loading; }
}

async function musicUpload(input){
  if(!input.files[0])return;
  input.disabled=true;
  try{
    const audio=await readStudioAudio(input.files[0],300);
    await musicCall("upload",{audio:wav64(audio.pcm)});
    toast("Исходник принят. Выбери его в списке треков.");
    refreshMusic(++musicState.epoch);
  }catch(e){toast(e.message,true);}finally{input.disabled=false;}
}
async function musicProcess(btn,action){
  const id=btn.closest("article").dataset.id;
  btn.disabled=true;
  try{
    await musicCall(action,{id,seconds:btn.closest("article").querySelector("input").value});
    toast("Запрос принят"); refreshMusic(++musicState.epoch);
  }catch(e){toast(e.message,true);}finally{btn.disabled=false;}
}

async function musicMeter(button){
  const card=button.closest("article"), slot=card.querySelector(".meter");
  const soft=card.dataset.soft==="1";
  button.disabled=true;slot.textContent="Измеряю…";
  try{
    const r=await musicCall("measure",{id:card.dataset.id,soft});
    if(soft!==(card.dataset.soft==="1"))return;
    slot.innerHTML=`<svg viewBox="0 0 288 50" role="img" aria-label="Амплитуда по времени">${r.wave.map((x,i)=>{
      const h=Math.min(24,Math.max(1,24*x));
      return '<rect x="'+i*3+'" y="'+(25-h)+'" width="2" height="'+2*h+'" fill="currentColor"/>';
    }).join("")}</svg>
    <p>${soft?"Мягче верха":"Оригинал"} · пик ${r.peak} дБFS · RMS ${r.rms} дБFS</p>
    <p class="muted">Выше 7 кГц · ${(100*10**(r.high/10)).toFixed(1)}% энергии${r.peak>=0?" · возможен перегруз":""}</p>`;
  }catch(e){slot.textContent=e.message;}finally{button.disabled=false;}
}

function musicRetry(id){
  const m=musicState,x=m.tracks.find(t=>t.id===id);
  if(!x)return;
  m.source=m.tracks.find(t=>t.id===x.source)||null;
  for(const key of ["caption","lyrics","seed","steps","sampler","bpm","duration"])m.draft[key]=String(x[key]??(key==="sampler"?"midpoint":key==="steps"?16:""));
  m.manual=!!x.duration;saveMusic();render();window.scrollTo({top:0});
}
