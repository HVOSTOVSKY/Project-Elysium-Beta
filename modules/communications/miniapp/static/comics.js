/* Storyboard state survives navigation. The service owns all projects and jobs. */
"use strict";
const comic = {
  shelf: null, book: null, slot: 0, timer: 0, waiting: false, message: "", dirty: false,
  idea: "", count: 6, per: 3, style: "Digital Manga", script: false, model: "",
  adding: false, follow: null, line: "", shot: "", sheet: false, bubbles: [], picture: "",
};
const comicCall = (op, body = {}) => st("comic_space", {op, ...body});
const comicHere = () => S.tab === "imagine" && S.imgSeg === "comics" && S.me?.owner;
const cmText = k => esc(mini["comic_" + k]);
const cmButton = (k, op, disabled = false, cls = "wide") =>
  `<button class="btn ${cls}" onclick="comicRun('${op}')" ${disabled || comic.waiting ? 'disabled' : ''}>${cmText(k)}</button>`;

function comicSelect(idx) {
  const c = comic, f = c.book.frames[idx];
  c.slot = idx;
  c.shot = f?.shot || "";
  c.line = f?.line || "";
  c.picture = "";
  c.bubbles = [];
  c.dirty = false;
}
function comicEdit(k, v) {
  comic[k] = v;
  if (comic.book) {
    comic.dirty = true;
    const save = $("#cm-save");
    if (save) save.hidden = false;
    document.querySelectorAll(".cm-draw button").forEach(node => node.disabled = true);
  }
  if (k === "model") {
    const hint = $("#cm-model-hint");
    if (hint) hint.textContent = comicHint();
  }
}
function comicHint() {
  const m = comic.shelf?.models.find(row => row.name === comic.model);
  return !m ? mini.comic_choose : m.scene ? mini.comic_scene : mini.comic_text;
}
function comicModel() {
  const c = comic;
  return `<label>${cmText("model")}
    <select class="field" onchange="comicEdit('model',this.value)">
      <option value="">${cmText("later")}</option>
      ${c.model && !c.shelf.models.some(m=>m.name===c.model) ? `<option selected disabled>${cmText("missing")} · ${esc(c.model)}</option>` : ""}
      ${c.shelf.models.map(m => `<option value="${esc(m.name)}" ${m.name===c.model?"selected":""}>${esc(m.title)} · ${esc(m.base)} · ${esc(m.name)}</option>`).join("")}
    </select><span class="cm-sub" id="cm-model-hint">${esc(comicHint())}</span></label>`;
}
function comicSetup() {
  const c = comic;
  const number = (k,n) => `<label>${cmText(k)}<select class="field" onchange="comic.${k}=Number(this.value)">
    ${Array.from({length:n},(_,i)=>`<option ${c[k]===i+1?"selected":""}>${i+1}</option>`).join("")}</select></label>`;
  const head=c.adding ? `<h2>${cmText("append")}</h2>${cmButton("back","back",false,"small ghost")}`
                      : `<h2>Imagine Comics</h2>${cmButton("retry","refresh",false,"small ghost")}`;
  const form=`<div class="cm-head">${head}</div>
    <div class="cm-body">
    <label>${cmText("idea")}<textarea id="cm-idea" class="field" rows="3" maxlength="24000" oninput="comic.idea=this.value"
      placeholder="${cmText("hint")}">${esc(c.idea)}</textarea></label>
    <label class="cm-check"><input type="checkbox" ${c.script?"checked":""} onchange="comic.script=this.checked">${cmText("script")}</label>
    <div class="cm-columns">${number("count",24)}${number("per",8)}</div>
    `;
  if(c.adding) return form+cmButton("plan","chapter")+"</div>";
  return form+`<label>${cmText("style")}<select class="field" onchange="comic.style=this.value">
    ${c.shelf.styles.map(v=>`<option ${v===c.style?"selected":""}>${esc(v)}</option>`).join("")}</select></label>
    ${comicModel()}${cmButton("plan","create")}</div>
    <h2>${cmText("library")}</h2>
    ${c.shelf.books.map((b,i)=>`<button class="cm-book" onclick="comicRun('open',${i})"><strong>${esc(b.title)}</strong><span>${b.count} ›</span></button>`).join("")||`<div class="cm-sub">${cmText("empty")}</div>`}`;
}
function comicBook() {
  const c = comic, b = c.book, f = b.frames[c.slot], planning = b.planned < b.count;
  const chapters=b.chapters || [];
  const nav=chapters.length>1 ? `<label class="cm-sub">${cmText("chapter")}
    <select class="field" onchange="comicRun('frame',Number(this.value))">
      ${chapters.map(ch=>`<option value="${ch.slot}" ${f?.chapter===ch.number?"selected":""}>${ch.number} · ${esc(ch.title)}</option>`).join("")}
    </select></label>` : "";
  const done = planning ? b.planned : b.done;
  const modelTitle = f?.model && (c.shelf.models.find(m=>m.name===f.model)?.title || f.model);
  const disabled = c.dirty || !c.shelf.models.some(m=>m.name === c.model);
  const edit = (k,rows,max) => `<label>${cmText(k)}<textarea class="field" maxlength="${max}" rows="${rows}" oninput="comicEdit('${k}',this.value)">${esc(c[k])}</textarea></label>`;
  return `<div class="cm-head">${cmButton("library","home",false,"small ghost")}
    <span class="cm-sub">${esc(b.style)} · ${done}/${b.count}</span></div>
    <h2>${esc(b.title)}</h2>
    ${b.busy ? `<div role="status">${cmText(planning?"planning":"rendering")}…</div><progress value="${done}" max="${b.count}"></progress>${cmButton("stop","stop",false,"ghost")}`:""}
    ${b.note ? `<div class="cm-sub">${esc(b.note)}</div>`:""}
    ${!b.busy && planning ? cmButton("continue","continue"):""}
    ${!b.busy && !planning ? cmButton("append","add",c.dirty,"wide ghost"):""}
    ${nav}
    ${!f?"":`<div class="cm-panels">${b.frames.map((row,i)=>row.chapter!==f.chapter?"":`<button class="pill ${c.slot===i?'on':''}" onclick="comicRun('frame',${i})">${i+1}${row.ready?" ✓":""}</button>`).join("")}</div>
    <div class="cm-head"><button class="pill ${c.sheet?'on':''}" aria-pressed="${c.sheet}" onclick="comicRun('sheet')">${cmText("page")} ${f.page}</button>
      <div class="cm-sub cm-position"><span>${c.slot+1} / ${b.count}</span>
        ${modelTitle ? `<span class="cm-source" title="${esc(f.model)}">${esc(modelTitle)}</span>` : ""}</div></div>
    ${f.ready||c.sheet?`<figure><div class="cm-art"><img id="cm-photo" alt="${esc(f.shot)}" ${c.picture?`src="${c.picture}"`:""}><div id="cm-layer"></div></div>${c.sheet?"":`<figcaption>${esc(f.line)}</figcaption>`}</figure>`:""}
    ${b.busy||planning?`<div class="cm-sub">${esc(f.shot)}</div>`:`<div class="cm-body">
    ${edit("shot",3,4000)}${edit("line",2,400)}${comicModel()}
    <div id="cm-save" ${c.dirty?"":"hidden"}>${cmButton("save","save")}${cmButton("discard","discard",false,"wide ghost")}</div>
    <div class="cm-draw">${cmButton(f.ready?"again":"one","one",disabled,"wide ghost")}</div>
    ${b.done<b.count?`<div class="cm-draw">${cmButton("render","render",disabled)}</div>`:""}</div>`}`}`;
}
async function comicRun(op, index) {
  const c = comic;
  if (c.waiting || !comicHere()) return;
  if (c.dirty && !["save","discard"].includes(op)) { c.message=mini.comic_unsaved; return render(); }
  clearTimeout(c.timer);
  c.message="";
  c.waiting=true;
  const form=document.querySelector(".comic .cm-body");
  if(form) form.inert=true;
  const b = c.book;
  try {
    if(op==="add" || op==="back") {
      c.adding=op==="add";
      c.idea="";
      window.scrollTo(0,0);
    } else if (op === "frame") { c.follow=null; comicSelect(index); }
    else if (op === "sheet") { c.sheet=!c.sheet; comicSelect(c.slot); }
    else if (op === "home" || op === "refresh") {
      c.shelf=await comicCall("shelf"); c.book=null; c.sheet=false; c.follow=null;
    } else {
      const body = b ? {key:b.key,rev:b.rev} : {};
      if (op==="create") Object.assign(body, {idea:c.idea,script:c.script,count:c.count,per:c.per,style:c.style,model:c.model});
      if (op==="chapter") Object.assign(body,{idea:c.idea,script:c.script,count:c.count,per:c.per});
      if (op==="open") body.key=c.shelf.books[index].key;
      if (op==="one" || op==="save") body.slot=c.slot;
      if (op==="save") Object.assign(body, {shot:c.shot,line:c.line,model:c.model});
      const next=await comicCall(op==="one"?"render":["poll","discard"].includes(op)?"open":op,body);
      if (op==="create") c.idea="";
      if(op==="chapter") {
        c.adding=false;
        c.idea="";
        c.follow=b.planned;
        c.sheet=false;
        window.scrollTo(0,0);
      }
      c.book=next;
      if(!b || next.rev!==b.rev || op==="discard") {
        c.model=next.model;
        if(c.follow!==null && next.planned>c.follow) {
          comicSelect(c.follow);
          c.follow=null;
        } else comicSelect(b ? Math.min(c.slot, Math.max(0,next.planned-1)) : 0);
      }
      if(op==="save") c.message=mini.comic_saved;
    }
  } catch(e) { c.message=e.message; }
  finally {
    if(form) form.inert=false;
    c.waiting=false;
    if(comicHere()) {
      if (b !== c.book && (!b || !c.book)) window.scrollTo({top:0});
      render();
    }
  }
}
async function comicView() {
  const c = comic;
  clearTimeout(c.timer);
  if(!c.shelf) c.shelf=await comicCall("shelf");
  afterHooks.push(()=>{
    if(!comicHere()) return;
    const b=c.book;
    if (b?.busy) c.timer=setTimeout(()=>comicRun("poll"),c.message?5000:1700);
    const active=document.querySelector(".cm-panels .on");
    if(active) active.parentElement.scrollLeft=active.offsetLeft-active.parentElement.offsetLeft-90;
    const display = () => {
      const img=$("#cm-photo"), layer=$("#cm-layer");
      if (!img || !layer || !c.picture) return;
      img.src=c.picture;
      layer.replaceChildren();
      for (const bubble of c.bubbles) {
        const el=document.createElement("span");
        el.textContent=bubble.line;
        el.style.left=100*bubble.x+"%";
        el.style.top=100*bubble.y+"%";
        el.style.width=100*bubble.w+"%";
        layer.append(el);
      }
    };
    if(c.picture) display();
    else if(!c.adding && b?.frames[c.slot] && (c.sheet || b.frames[c.slot].ready)) {
      const {slot,sheet}=c;
      const current=()=>comicHere()&&c.book===b&&slot===c.slot&&sheet===c.sheet;
      comicCall(sheet?"sheet":"preview",{key:b.key,slot}).then(r=>{
        if(!current()||!/^[/+a-z0-9=]+$/i.test(r.jpeg))return;
        c.picture="data:image/jpeg;base64,"+r.jpeg;
        c.bubbles=r.bubbles || [];
        display();
      }).catch(()=>{if(current()&&$("#cm-photo")) $("#cm-photo").alt=mini.comic_retry;});
    }
  });
  return `<section class="comic">${c.message?`<div class="cm-alert" role="status">${esc(c.message)}</div>`:""}${c.book&&!c.adding?comicBook():comicSetup()}</section>`;
}
