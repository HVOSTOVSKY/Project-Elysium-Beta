/* Shared studio draft storage */
const studioNames = {imagine:"Imagine", music:mini.music, voice:mini.voice, midi:"MIDI", stems:mini.stems, upload:mini.source};
const studioChild = id => ["imagine","music","voice"].includes(id);
const studioKey = "ely.creative." + (globalThis.Telegram?.WebApp?.initDataUnsafe?.user?.id || "local") + ".";
function studioStore(key, value) {
  try {
    if (value === undefined) return JSON.parse(localStorage.getItem(studioKey+key));
    localStorage.setItem(studioKey+key,JSON.stringify(value));
  } catch (_) { /* Keep state in memory for the current private window. */ }
}
function installed(feature) {
  return S.me?.features?.includes(feature) === true;
}
function toolsGrid() {
  const tools = [["imagine","image",mini.create_image],["music","music",mini.track]];
  if (S.me?.owner) tools.push(["voice","mic",mini.revoice]);
  const available=tools.filter(([id])=>installed(id));
  if(!available.length) return "";
  return '<div class="tools-grid">'+available.map(([id,ic,hint])=>`<button onclick="go('${id}')">${icon(ic)}<strong>${studioNames[id]}</strong><small>${hint}</small></button>`).join("")+"</div>";
}
let queueTimer, queueRequest = 0;
function queueBox() {
  afterHooks.push(()=>refreshQueue());
  return '<div id="creativeQueue" aria-live="polite"></div>';
}
async function refreshQueue(id) {
  const request = ++queueRequest;
  clearTimeout(queueTimer);
  const box=$("#creativeQueue");
  if (!box) return;
  try {
    const {jobs}=await api("creative",{},{action:id?"cancel":"list",id});
    if (!box.isConnected || request !== queueRequest) return;
    if (!Array.isArray(jobs)) throw new Error(mini.queue_failed);

    box.innerHTML=jobs.length ? `<section class="card stack"><span class="eyebrow">${esc(mini.active)}</span>`+jobs.map(j=>
      `<div class="row between"><button class="btn small ghost" onclick="go(${J(studioChild(j.kind)?j.kind:"music")})">${esc(studioNames[j.kind]||mini.task)}</button>
      <span class="muted">${j.position?mini.position+j.position:mini.working}</span>
      ${j.cancel?`<button class="btn small ghost" onclick="refreshQueue(${J(j.id)})">${esc(mini.cancel)}</button>`:""}</div>`).join("")+"</section>" : "";
    if (box.dataset.active && !jobs.length) {
      if(S.tab==="studio")loadLibrary();
      if(S.tab==="voice"&&!V.job)render();
    }
    box.dataset.active=jobs.length?"yes":"";
  } catch(e) { if(box.isConnected && request === queueRequest) box.textContent=e.message; }
  if(box.isConnected && request === queueRequest) queueTimer=setTimeout(()=>refreshQueue(),box.dataset.active?3000:15000);
}
function viewStudio() {
  if (!["imagine","music","voice"].some(installed)) return emptyBox("layers",esc(mini.studio_disabled));
  afterHooks.push(loadLibrary);
  return toolsGrid()+queueBox()+`<section class="card stack"><div class="row between"><h2>${esc(mini.my_work)}</h2>
    <button class="btn small ghost" onclick="loadLibrary()">${esc(mini.refresh)}</button></div>
    <input class="field" type="search" placeholder="${esc(mini.description)}" aria-label="${esc(mini.find_work)}" oninput="filterWorks(this.value)">
    <div id="library"><div class="skel"></div></div></section>`;
}
function filterWorks(q) {
  document.querySelectorAll("#library article").forEach(n=>n.hidden=!n.dataset.search.includes(q.trim().toLowerCase()));
}
async function loadLibrary() {
  const el=$("#library"); if (!el) return;
  const result=await Promise.allSettled([
    installed("imagine") ? st("gallery",{limit:36}) : {},
    installed("music") ? musicCall("list") : {},
    installed("voice") && S.me.owner ? voiceCall("list") : {}
  ]);
  if(!el.isConnected) return;
  const [images,music,voices]=result.map(r=>r.value||{});
  const rows=[
    ...(images.images||[]).map(x=>["imagine",x.at,x.prompt||x.model,x.path]),
    ...(music.tracks||[]).filter(x=>x.status==="complete"&&!x.reference).map(x=>["music",x.created,x.caption,x.id]),
    ...(voices.items||[]).map(x=>["voice",x.at,x.text,x.id])
  ].sort((a,b)=>b[1]-a[1]);
  const projects=studioStore("projects")||{};
  el.innerHTML=result.filter(x=>x.status==="rejected").map(x=>`<p class="muted">${esc(x.reason.message)}</p>`).join("")+
    (rows.map(([kind,at,title,id])=>`<article data-search="${esc((studioNames[kind]+" "+title+" "+(projects[id]||"")).toLowerCase())}">
      <button class="work-open" onclick="${kind==="imagine"?"openImage("+J(id)+")":"studioListen(this,"+J(kind)+","+J(id)+")"}">
      ${kind==="imagine"?icon("image"):icon("play")}<span><small>${studioNames[kind]} · ${new Date(at*1000).toLocaleDateString(document.documentElement.lang)} ${esc(projects[id]||"")}</small>${esc(clip(title,75))}</span></button>
      <button class="btn small ghost" aria-label="${esc(mini.project)}" onclick="studioProject(${J(id)})">${icon("layers")}</button>
      <button class="btn small ghost" aria-label="${esc(mini.share)}" onclick="shareMedia(this,{kind:${J(kind==="imagine"?"image":kind)},${kind==="imagine"?"path":"id"}:${J(id)}})">${icon("send")}</button></article>`).join("")||`<p class="muted">${esc(mini.no_work)}</p>`);
  filterWorks(el.parentElement.querySelector("input").value);
}
function studioPlayer(player,id,title) {
  const dock=$("#playerDock");
  dock.querySelector("audio")?.pause();
  dock.dataset.id=id; dock.hidden=false;
  dock.querySelector("strong").textContent=clip(title,52);
  dock.querySelector("div").replaceChildren(player);
  document.body.classList.add("has-player");
  player.play().catch(()=>{});
}
function closePlayer(){
  const dock=$("#playerDock"); dock.querySelector("audio")?.pause();
  dock.querySelector("div").replaceChildren(); dock.hidden=true;
  document.body.classList.remove("has-player");
}
async function studioListen(button,kind,id){
  button.disabled=true;
  try {
    const {audio}=await api(kind,{},{action:"play",id});
    const player=document.createElement("audio"); player.controls=true;
    player.src="data:audio/"+(kind==="voice"?"ogg":"mpeg")+";base64,"+audio;
    studioPlayer(player,id,button.closest("article")?.innerText||studioNames[kind]);
  } catch(e){toast(e.message,true);} finally {button.disabled=false;}
}

function studioProject(id){
  const projects=studioStore("projects")||{};
  sheet(`<h2>${esc(mini.project)}</h2><p class="muted">${esc(mini.tag_help)}</p>
    <input id="projectName" aria-label="${esc(mini.project_title)}" class="field" maxlength="45" value="${esc(projects[id]||"")}" placeholder="${esc(mini.project_title)}">
    <button class="btn wide" id="projectSave">${esc(mini.save)}</button>`);
  $("#projectSave").onclick=()=>{
    const tag=$("#projectName").value.trim();
    if(tag)projects[id]=tag;else delete projects[id];
    studioStore("projects",projects);closeSheet();loadLibrary();
  };
}
