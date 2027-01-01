"""Shared local conversation panel for the workstation and browser."""

from ely.i18n import pack

PAGE = r"""<!doctype html>
<html lang="@LANG@"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>@panel_brand@</title>

<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"%3E%3Crect width="32" height="32" rx="8" fill="%232b1c47"/%3E%3Cg transform="translate%284 4%29 scale%28.75%29"%3E%3Cpath d="M16 2c2 6 2 8 0 14-2-6-2-8 0-14Zm0 28c-2-6-2-8 0-14 2 6 2 8 0 14ZM2 16c6-2 8-2 14 0-6 2-8 2-14 0Zm28 0c-6 2-8 2-14 0 6-2 8-2 14 0ZM6 6c5 2 7 4 10 10C10 13 8 11 6 6Zm20 20c-5-2-7-4-10-10 6 3 8 5 10 10ZM26 6c-2 5-4 7-10 10 3-6 5-8 10-10ZM6 26c2-5 4-7 10-10-3 6-5 8-10 10Z" fill="none" stroke="%23c9a7ff" stroke-width="1.8" stroke-linejoin="round"/%3E%3C/g%3E%3C/svg%3E">
<style>

@font-face{font-family:"Unbounded";font-weight:400;font-display:swap;
  src:url(/static/fonts/unbounded-cyrillic-400-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Unbounded";font-weight:400;font-display:swap;
  src:url(/static/fonts/unbounded-latin-400-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}
@font-face{font-family:"Unbounded";font-weight:500;font-display:swap;
  src:url(/static/fonts/unbounded-cyrillic-500-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Unbounded";font-weight:500;font-display:swap;
  src:url(/static/fonts/unbounded-latin-500-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}
@font-face{font-family:"Unbounded";font-weight:600;font-display:swap;
  src:url(/static/fonts/unbounded-cyrillic-600-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Unbounded";font-weight:600;font-display:swap;
  src:url(/static/fonts/unbounded-latin-600-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}
@font-face{font-family:"IBM Plex Sans";font-weight:400;font-display:swap;
  src:url(/static/fonts/ibm-plex-sans-cyrillic-400-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"IBM Plex Sans";font-weight:400;font-display:swap;
  src:url(/static/fonts/ibm-plex-sans-latin-400-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}
@font-face{font-family:"IBM Plex Sans";font-weight:500;font-display:swap;
  src:url(/static/fonts/ibm-plex-sans-cyrillic-500-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"IBM Plex Sans";font-weight:500;font-display:swap;
  src:url(/static/fonts/ibm-plex-sans-latin-500-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}
@font-face{font-family:"IBM Plex Mono";font-weight:400;font-display:swap;
  src:url(/static/fonts/ibm-plex-mono-cyrillic-400-normal.woff2) format("woff2");
  unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"IBM Plex Mono";font-weight:400;font-display:swap;
  src:url(/static/fonts/ibm-plex-mono-latin-400-normal.woff2) format("woff2");
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+2000-206F,U+20AC,U+2122,U+2212}

:root{--bg:#0f0c17; --panel:#17131f; --panel-2:#1d1828; --panel-solid:#17131f; --raised:#2a2338;
  --line:#2d2639; --line-2:#3b3249; --ink:#ece6f6; --dim:#a79fb8; --faint:#8e85a1;
  --blush:#c9a7ff; --blush-hover:#d8bfff; --teal:#83d6c3; --amber:#ffd27a; --red:#ff8a8a; --violet:#b48cff;
  --display:"Unbounded","IBM Plex Sans",sans-serif; --mono:"IBM Plex Mono",monospace; --ease:cubic-bezier(.2,.7,.2,1)}
*{box-sizing:border-box}
html{scroll-padding-block:86px 180px; scrollbar-width:thin; scrollbar-color:var(--line-2) transparent}
body{margin:0; color:var(--ink); background:var(--bg); font-family:"IBM Plex Sans","Fira Sans",system-ui,sans-serif;
  font-size:14.5px; line-height:1.5; -webkit-font-smoothing:antialiased}
.top{position:sticky; top:0; z-index:5; display:flex; align-items:center; gap:14px; padding:14px 22px;
  background:linear-gradient(var(--bg) 70%, transparent); max-width:980px; margin:0 auto}
.brand{flex-shrink:0; font-family:var(--display); font-size:20px; font-weight:600; display:flex; align-items:center; gap:10px}

.brand svg{width:28px; height:28px; overflow:visible}
.brand svg path{fill:rgba(201,167,255,.08); stroke:url(#asph); stroke-width:1.3; stroke-linejoin:round}
.grow{flex:1}
.live{min-width:0; display:inline-flex; align-items:center; gap:10px; padding:7px 14px; background:var(--panel);
  border:1px solid var(--line); border-radius:20px; font-size:13px}
.live b{font-weight:500; flex-shrink:0} .live span{color:var(--dim)}
#liveSub{overflow:hidden; text-overflow:ellipsis; white-space:nowrap}
#liveSub:empty{display:none}
.lamp{flex:none}
.lamp{width:8px; height:8px; border-radius:50%; background:var(--faint)}
.lamp.done{background:var(--teal)} .lamp.work{background:var(--amber)} .lamp.alarm{background:var(--red)}
.note{flex-shrink:0; color:var(--faint); font-size:12.5px} .note a{color:var(--dim)}
main{padding:8px 22px 40px}
#banner:not(:empty){max-width:780px; margin:0 auto 12px; position:sticky; top:72px; z-index:6;
  color:var(--red); background:var(--panel); border:1px solid var(--line-2); border-radius:12px;
  padding:10px 14px; overflow-wrap:anywhere; max-height:20vh; overflow:auto; font-size:14px}
.chat{max-width:780px; margin:0 auto; min-height:calc(100vh - 150px); display:flex; flex-direction:column}
.chat.empty{justify-content:center; padding-bottom:9vh}
.chat .hero{text-align:center; margin-bottom:26px}
.chat .hero b{display:block; font-family:var(--display); font-weight:600; font-size:clamp(36px,6vw,58px)}
.chat .hero span{color:var(--dim); font-size:14px}
.chat:not(.empty) .hero{display:none}
.chat .log{flex:1; padding:6px 0 18px}
.chat.empty .log{display:none}
.bubble{margin:0 0 22px; line-height:1.62; font-size:15.5px}
.bubble.me{display:flex; justify-content:flex-end}
.bubble.me .text{background:var(--panel-2); border:1px solid var(--line); border-radius:16px 16px 4px 16px;
  padding:10px 15px; max-width:80%; white-space:pre-wrap; overflow-wrap:anywhere}
.bubble.her .text{color:var(--ink); overflow-wrap:anywhere}
.bubble.her .text p{margin:0 0 12px} .bubble.her .text p:last-child{margin-bottom:0}
.bubble.her .text h3{font-family:var(--display); font-size:16px; font-weight:500; margin:16px 0 8px}
.bubble.her .text ul,.bubble.her .text ol{margin:0 0 12px; padding-left:22px}
.bubble.her .text a{color:var(--teal)}
.bubble.her .text code{font-family:var(--mono); font-size:13.5px; background:var(--panel-2); padding:1px 5px; border-radius:5px}
.bubble.her .text blockquote{margin:0 0 12px; padding:2px 14px; border-left:3px solid var(--line-2); color:var(--dim)}
.table-scroll{overflow-x:auto; max-width:100%; margin:0 0 12px; overscroll-behavior-x:contain;
  scrollbar-color:var(--faint) var(--panel); scrollbar-width:thin}
.bubble.her .text table{border-collapse:collapse; font-size:14px}
.table-scroll :is(th,td){min-width:7rem; max-width:24rem; text-align:start; vertical-align:top}
.bubble.her .text th,.bubble.her .text td{border:1px solid var(--line); padding:5px 9px}
.bubble.her .text th{background:var(--panel-2)}
.bubble .meta{color:var(--faint); font-size:12px; margin-top:6px}
.chatimg{max-width:100%; border-radius:12px}
.codecard{margin:0 0 14px; border:1px solid var(--line); border-radius:12px; overflow:hidden; background:var(--panel)}
.codecard header{display:flex; align-items:center; justify-content:space-between; padding:6px 12px;
  color:var(--faint); font-size:12px; border-bottom:1px solid var(--line)}
.codecard header button{all:unset; cursor:pointer; padding:4px 8px; border-radius:6px}
.codecard header button:hover{color:var(--ink); background:var(--raised)}
.codecard pre{margin:0; padding:12px 14px; overflow:auto; font-family:var(--mono); font-size:13px}
.thinking{display:inline-flex; align-items:center; gap:10px; color:var(--dim)}
.thinking i{width:7px; height:7px; border-radius:50%; background:var(--teal); animation:pulse 1.2s infinite}
.thinking i:nth-child(2){animation-delay:.15s} .thinking i:nth-child(3){animation-delay:.3s}
@keyframes pulse{0%,100%{opacity:.25} 50%{opacity:1}}
.steps-live{color:var(--faint); font-size:12.5px; font-family:var(--mono); margin-top:6px}
.steps-live .bad{color:var(--red)}
.chat-preview{opacity:.85; border-top:1px dashed var(--line); margin-top:10px; padding-top:10px}

.dock{position:sticky; bottom:0; z-index:4; padding:56px 0 18px; margin-top:-30px; pointer-events:none;
  background:linear-gradient(to bottom, rgba(15,12,23,0) 0, var(--bg) 52px)}
.dock > *{pointer-events:auto}
.composer{position:relative; background:var(--panel-solid); border:1px solid var(--line-2);
  border-radius:20px; padding:12px 14px 10px}
.composer{box-shadow:0 8px 32px #09051938; transition:border-color .16s,box-shadow .16s}
.composer:focus-within{border-color:var(--blush); box-shadow:0 0 0 3px #c9a7ff18,0 8px 32px #09051966}
:focus-visible{outline:2px solid var(--blush); outline-offset:2px}
.sr-only{position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden;
  clip:rect(0,0,0,0); white-space:nowrap; border:0}
.composer textarea{all:unset; overflow-wrap:anywhere; display:block; width:100%; min-height:40px; max-height:40vh; overflow:auto;
  font-size:15.5px; line-height:1.5; white-space:pre-wrap}
.composer textarea::placeholder{color:var(--faint)}
.composer .row{display:flex; align-items:center; justify-content:space-between; gap:10px; margin-top:8px}
.composer .hint{color:var(--faint); font-size:12.5px}
.composer .hint .link{all:unset; cursor:pointer; display:inline-flex; align-items:center; min-height:36px;
  color:var(--dim); border-bottom:1px dotted var(--line-2)}
.composer .hint .link:hover{color:var(--ink); border-bottom-color:var(--ink)}
.composer .go{all:unset; cursor:pointer; flex:none; width:44px; height:44px; border-radius:50%; display:grid; place-items:center;
  background:var(--blush); color:var(--bg)}
.composer .go:hover{background:var(--blush-hover)}
.composer .go.stop{background:var(--raised); color:var(--ink)}
.chips{display:flex; flex-wrap:wrap; gap:8px; justify-content:center; margin-top:18px}
.chips button{all:unset; cursor:pointer; padding:11px 14px; border-radius:999px; border:1px solid var(--line);
  color:var(--dim); font-size:13.5px}
.chips button:hover{color:var(--ink); border-color:var(--blush); background:var(--panel)}
.chat:not(.empty) .chips{display:none}
button:focus-visible,.composer .hint button:focus-visible,.chips button:focus-visible,.composer .go:focus-visible{
  outline:2px solid var(--blush); outline-offset:3px}
#recover{margin:0 0 10px; padding:8px 12px; border-radius:10px; border:1px solid var(--line-2);
  color:var(--amber); background:var(--raised); cursor:pointer; font:inherit}
.composer .hint{display:flex; flex-wrap:wrap; column-gap:14px; align-items:center}
#unified[hidden]{display:none}
@media (max-width:940px){.note{display:none}}
@media (max-width:640px){
  .top{padding:12px 14px; gap:10px}
  .brand{font-size:16px; gap:6px}
  .brand svg{width:24px; height:24px}
  .live{margin-left:auto; padding:6px 10px; font-size:12px; gap:6px}
  .live b{flex-shrink:1; min-width:0}
  .grow,.shortcut{display:none}
  main{padding:6px 14px max(20px,env(safe-area-inset-bottom))}
  .composer textarea{font-size:16px}
  .composer .hint{column-gap:10px; font-size:13px}
  .composer .hint .link{min-height:40px}
  .composer .row{margin-top:4px; align-items:flex-end}
  .chat.empty{min-height:calc(100svh - 110px); padding-bottom:4vh}
  .dock{padding-bottom:max(12px,env(safe-area-inset-bottom))}
}
@media (max-width:510px){
  #liveSub{display:none}
  .brand{font-size:15px}
  .live b{white-space:normal; line-height:1.2}
  .chat .hero b{font-size:clamp(28px,8vw,36px)}
}
#liveText,.chips button,.steps-live,.composer .hint,.codecard header span{min-width:0; overflow-wrap:anywhere}
.codecard header button{flex:none; min-height:32px}
.codecard header button:focus-visible{outline:2px solid var(--blush); outline-offset:1px}
.chat .hero{position:relative; isolation:isolate}
.chat .hero::before{content:""; position:absolute; inset:-100px 0 -80px; z-index:-1; pointer-events:none;
  background:radial-gradient(ellipse closest-side,rgba(159,110,246,.12),transparent)}
@supports (background-clip:text){
  .chat .hero b{background:linear-gradient(118deg,#dbbaff 20%,#f8edff 50%,#ffbed6 82%); background-clip:text; color:transparent}
}
.lamp.done{box-shadow:0 0 0 4px #83d6c315}
.chips button,.composer .hint .link,.composer .go{transition:color .14s,border-color .14s,background-color .14s,box-shadow .14s,transform .14s var(--ease)}
.composer .go:not(.stop){background:linear-gradient(130deg,#c6abff,#f49ec8)}
.composer .go:not(.stop):hover{box-shadow:0 0 0 4px #e2baff21}
@media (prefers-reduced-motion:no-preference){
  .composer .go:active,.chips button:active{transform:scale(.96)}
  .chat.empty .hero{animation:arrive .28s var(--ease)}
  @keyframes arrive{from{opacity:0; transform:translateY(6px)}}
}
@media (max-height:480px){
  .top{position:static; padding-block:6px}
  .dock{padding-top:14px; margin-top:0; padding-bottom:max(6px,env(safe-area-inset-bottom))}
  .composer textarea{max-height:26dvh}
  .composer .shortcut{display:none}
  .chat.empty .hero{margin-bottom:6px}
}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important; transition:none!important}}
@media (forced-colors:active){.chat .hero b{color:CanvasText}}
</style>
</head><body>
<header class="top">
  <span class="brand"><svg viewBox="0 0 32 32" aria-hidden="true"><defs><linearGradient id="asph" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#c9a7ff"/><stop offset="1" stop-color="#f09bb9"/></linearGradient></defs>
    <path d="M16 2c2 6 2 8 0 14-2-6-2-8 0-14Zm0 28c-2-6-2-8 0-14 2 6 2 8 0 14ZM2 16c6-2 8-2 14 0-6 2-8 2-14 0Zm28 0c-6 2-8 2-14 0 6-2 8-2 14 0ZM6 6c5 2 7 4 10 10C10 13 8 11 6 6Zm20 20c-5-2-7-4-10-10 6 3 8 5 10 10ZM26 6c-2 5-4 7-10 10 3-6 5-8 10-10ZM6 26c2-5 4-7 10-10-3 6-5 8-10 10Z"/></svg>@panel_brand@</span>
  <span class="live" role="status" aria-live="polite"><span class="lamp" id="liveLamp"></span><b id="liveText">…</b><span id="liveSub"></span></span>
  <span class="grow"></span>
  <span class="note">@panel_note@</span>
</header>
<main><div id="banner" role="alert"></div><div id="announcer" class="sr-only" role="status" aria-live="polite" aria-atomic="true"></div><div id="view"></div></main>
<script>
const browser=null;
const localChatKey=null;
const ROLE="__ROLE__", ADMIN=(ROLE==="admin");
const $=s=>document.querySelector(s);
const esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const secs=n=>n==null?"":(n<10?n.toFixed(1):Math.round(n))+"@panel_seconds@";
const CALM=window.matchMedia("(prefers-reduced-motion: reduce)");
const VIEWS={}; let view="chat", failT=null;
async function api(path,body){
  if(browser)return browser.call(path,body);
  if(body && path.startsWith("/api/chat/")) body={...body,revision:chatRevision};
  const opt=body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{};
  let r;
  if(localChatKey){
    opt.headers={...opt.headers,"X-Elysium-Chat":localChatKey};
    opt.redirect="error";
    opt.credentials="omit";
  }
  try{ r=await fetch(path,opt); }
  catch(e){ throw new Error("@panel_offline@"); }
  if(!r.ok){
    const raw=await r.text();
    let detail={}; try{ detail=JSON.parse(raw); }catch(_){  }
    throw new Error(detail.error||raw||r.status);
  }
  return r.json();
}
function fail(e){ const b=$("#banner"); b.textContent=e.message||String(e);
  clearTimeout(failT); failT=setTimeout(clearFail,8000); }
function clearFail(){ $("#banner").textContent=""; }
function announce(text){ const live=$("#announcer"); if(live) live.textContent=String(text||""); }
async function stopWork(force){
  try{ await api(localChatKey?"/api/chat/stop":"/api/control",{action:force?"forcestop":"stop"}); }catch(e){ fail(e); }
}

let statusPending=false;
async function updateLive(){
  if(!ADMIN){
    $("#liveText").textContent=chatBusy?"@panel_working@":"@panel_guest@";
    return;
  }
  if(statusPending) return;
  statusPending=true;
  try{
    const st=await api("/api/status"), r=st.runtime||{};
    const lamp=$("#liveLamp"), text=$("#liveText"), sub=$("#liveSub");
    if(r.heavy){ lamp.className="lamp alarm"; text.textContent="@panel_heavy@"; sub.textContent=r.heavy; return; }
    if(chatBusy){ lamp.className="lamp work"; text.textContent="@panel_working@"; sub.textContent=r.queue?"@panel_queue@"+r.queue:""; return; }
    lamp.className="lamp "+(r.profile?"done":"");
    text.textContent="@panel_ready@";
    sub.textContent=r.profile?"@panel_model@"+r.profile:"@panel_unloaded@";
  }catch(e){
    $("#liveText").textContent="@panel_lost@";
    $("#liveLamp").className="lamp alarm";
    $("#liveSub").textContent="";
  }finally{ statusPending=false; }
}
let chatBusy=false, chatStarted=0, chatTick=null, chatLoaded=false, chatLog=[],
    chatJob=null, chatSteps=[];
function mdInline(t){
  return t.replace(/`([^`\n]+)`/g,(m,c)=>`<code>${c}</code>`)
    .replace(/\*\*(.+?)\*\*/g,"<b>$1</b>")
    .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,!?:;]|$)/g,"$1<i>$2</i>")
    .replace(/~~(.+?)~~/g,"<s>$1</s>")
    .replace(/!\[([^\]]*)\]\((\/img\/[\w.-]+)\)/g,
             browser?'<a data-image="$2"><img class="chatimg" alt="$1"></a>':'<a href="$2" target="_blank" rel="noopener"><img class="chatimg" src="$2" alt="$1" loading="lazy"></a>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g,
             '<a href="$2" target="_blank" rel="noopener">$1</a>');
}

function md(src){
  const lines=esc(src||"").split("\n"), out=[];
  let i=0;
  while(i<lines.length){
    const line=lines[i];
    const fence=line.match(/^```\s*([\w+#.-]*)\s*$/);
    if(fence){
      const body=[]; i++;
      while(i<lines.length && !/^```\s*$/.test(lines[i])) body.push(lines[i++]);
      i++;
      out.push(`<div class="codecard"><header><span>${fence[1]||"@panel_plain@"}</span>
        <button>@panel_copy@</button></header>
        <pre><code>${body.join("\n")}</code></pre></div>`);
      continue;
    }
    if(line.includes("|") && i+1<lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i+1])){
      const cells=l=>l.replace(/^\s*\||\|\s*$/g,"").split("|").map(c=>mdInline(c.trim()));
      const head=cells(line); i+=2; const rowsOf=[];
      while(i<lines.length && lines[i].includes("|") && lines[i].trim()) rowsOf.push(cells(lines[i++]));
      out.push(`<div class="table-scroll" tabindex="0"><table><tr>${head.map(c=>`<th>${c}</th>`).join("")}</tr>${
        rowsOf.map(r=>`<tr>${r.map(c=>`<td>${c}</td>`).join("")}</tr>`).join("")}</table></div>`);
      continue;
    }
    const head=line.match(/^#{1,6}\s+(.+)$/);
    if(head){ out.push(`<h3>${mdInline(head[1])}</h3>`); i++; continue; }
    if(/^\s*(?:[-*+]|\d+[.)])\s+/.test(line)){
      const ordered=/^\s*\d/.test(line), items=[], first=parseInt(line,10)||1;
      while(i<lines.length && /^\s*(?:[-*+]|\d+[.)])\s+/.test(lines[i])){
        let item=lines[i++].replace(/^\s*(?:[-*+]|\d+[.)])\s+/,"");



        while(i<lines.length && /^\s{2,}\S/.test(lines[i])
              && !/^\s*(?:[-*+]|\d+[.)])\s+/.test(lines[i]))
          item+=" "+lines[i++].trim();
        items.push(`<li>${mdInline(item)}</li>`);
      }
      out.push(ordered?`<ol${first>1?` start="${first}"`:""}>${items.join("")}</ol>`
                      :`<ul>${items.join("")}</ul>`);
      continue;
    }
    if(/^&gt;\s?/.test(line)){
      const q=[];
      while(i<lines.length && /^&gt;\s?/.test(lines[i])) q.push(mdInline(lines[i++].replace(/^&gt;\s?/,"")));
      out.push(`<blockquote>${q.join("<br>")}</blockquote>`); continue;
    }
    if(!line.trim()){ i++; continue; }
    const para=[], before=i;
    while(i<lines.length && lines[i].trim() && !/^```|^#{1,6}\s|^\s*(?:[-*+]|\d+[.)])\s+|^&gt;/.test(lines[i])
          && !(lines[i].includes("|") && i+1<lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i+1])))
      para.push(mdInline(lines[i++]));
    if(i===before)para.push(lines[i++]);
    out.push(`<p>${para.join("<br>")}</p>`);
  }
  return out.join("");
}
function copyCode(btn){
  const code=btn.closest(".codecard").querySelector("code").innerText;
  navigator.clipboard.writeText(code).then(()=>{
    btn.textContent="@panel_copied@"; setTimeout(()=>btn.textContent="@panel_copy@",1400);
  }).catch(e=>console.warn("clipboard:",e));
}
function bubble(role,text,meta){
  return role==="user"
    ? `<div class="bubble me"><div class="text">${esc(text)}</div></div>`
    : `<div class="bubble her"><div class="text">${md(text)}</div>${
        meta?`<div class="meta">${esc(meta)}</div>`:""}</div>`;
}
function stepsHtml(){

  const rows=[], open={};
  for(const e of chatSteps){
    if(e.kind==="tool.start"){ open[e.tool]={tool:e.tool, what:e.about, done:false}; rows.push(open[e.tool]); }
    else if(e.kind==="tool.done"){
      const r=open[e.tool]||{tool:e.tool, what:""};
      if(!open[e.tool]) rows.push(r);
      Object.assign(r,{done:true, ok:e.ok&&!e.stopped, seconds:e.seconds}); delete open[e.tool];
    }
  }
  return rows.slice(-8).map(r=>`<div class="${r.done&&!r.ok?"bad":""}">${r.done?"▸":"…"} ${
    esc(r.tool)}${r.what?" — "+esc(r.what):""}${r.done&&r.seconds!=null?" · "+secs(r.seconds):""}</div>`).join("");
}
let chatPreview="";
function drawChat(){
  const box=$("#chat"); if(!box) return;
  box.classList.toggle("empty",!chatLog.length && !chatBusy);
  const log=$("#chatlog");
  const live=chatBusy
    ?`<div class="bubble her"><span class="thinking"><i></i><i></i><i></i>
      <span id="chatwait">@panel_thinking@</span></span>
      <div class="steps-live" id="chatsteps">${stepsHtml()}</div>
      ${chatPreview?`<div class="text chat-preview" id="chatprev">${md(chatPreview)}</div>`:""}</div>`:"";
  log.innerHTML=chatLog.map(m=>bubble(m.role,m.text,m.meta)).join("")+live;
  const say=$("#say");
  if(say) say.placeholder=chatBusy?"@panel_busy@"
                                  :"@panel_placeholder@";
  browser?.refresh();
  const go=$("#chatgo");
  const canStop=ADMIN && chatBusy;
  if(go){ go.classList.toggle("stop",canStop);
    go.title=canStop?"@panel_stop@":chatBusy?"@panel_clarify@":"@panel_send@";
    go.setAttribute("aria-label",go.title);
    go.innerHTML=canStop
      ?'<svg width="14" height="14" viewBox="0 0 14 14"><rect x="2" y="2" width="10" height="10" rx="2" fill="currentColor"/></svg>'
      :'<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>'; }
  window.scrollTo({top:document.body.scrollHeight, behavior:CALM.matches?"auto":"smooth"});
}
VIEWS.chat=async()=>{
  $("#view").innerHTML=`<div id="chat" class="chat empty">
      <div class="hero"><b>@panel_brand@</b><span>@panel_welcome@</span></div>
      <div id="chatlog" class="log" role="log" aria-label="@panel_history@"></div>
      <div class="dock"><div class="composer">
        <button type="button" id="recover" hidden>@panel_recover@</button>
        <textarea id="say" rows="1" aria-label="@panel_input@" placeholder="@panel_placeholder@"></textarea>
        <div class="row"><span class="hint"><span class="shortcut">@panel_keys@</span>
          <button type="button" class="link" id="chatreset">@panel_reset@</button>
          <button type="button" class="link" id="unified" ${ADMIN?"":"hidden"}
             title="@panel_link@">Telegram</button></span>
          <button type="button" id="chatgo" class="go" aria-label="@panel_send@"></button></div>
      </div></div>
      <div class="chips">
        <button data-say="@panel_today@">@panel_news@</button>
        <button data-say="@panel_joke_prompt@">@panel_joke@</button>
        <button data-say="@panel_check_prompt@">@panel_check@</button>
        <button data-say="@panel_search_prompt@">@panel_search@</button>
        <button data-say="@panel_draw_prompt@">@panel_draw@</button>
      </div>
    </div>`;
  const box=$("#say");
  $("#recover").onclick=recoverDraft;
  $("#chatreset").onclick=chatReset;
  $("#unified").onclick=chatUnified;
  $("#chatgo").onclick=chatButton;
  $("#chatlog").addEventListener("click",e=>{
    const button=e.target.closest(".codecard button");
    if(button)copyCode(button);
  });
  browser?.mount(box);
  const grow=()=>growComposer(box);
  box.addEventListener("input",grow);
  box.addEventListener("keydown",e=>{
    if(e.key==="Enter" && !e.shiftKey && !e.isComposing){ e.preventDefault(); send(); }
  });
  document.querySelectorAll(".chips button").forEach(b=>b.onclick=()=>{
    box.value=b.dataset.say; grow(); box.focus();
    box.setSelectionRange(box.value.length,box.value.length);
  });
  await syncHistory();

  if(!chatBusy){
    try{
      const cur=await api("/api/chat/job?id=current");
      if(cur.state==="running" && !chatBusy){ chatJob=cur.id; startWaiting(cur.started*1000); pollJob(); }
    }catch(e){ console.warn("current turn:",e); }
  }
  drawChat();
  if(document.activeElement===document.body && !matchMedia("(pointer:coarse)").matches) box.focus();
};
function chatButton(){ if(ADMIN && chatBusy) stopWork(false); else send(); }

let chatMark=0, chatUnifiedOn=false, chatEpoch=0, historyPending=null, switching=false;
let chatRevision=null, chatLane=null;
const drafts=new Map();
function selectConversation(d){
  if(chatLane && chatLane!==d.lane){
    const box=$("#say");
    drafts.set(chatLane,{text:box.value,rejected:rejectedDrafts.splice(0)});
    const draft=drafts.get(d.lane);
    box.value=draft?.text||"";
    rejectedDrafts.push(...(draft?.rejected||[]));
    $("#recover").hidden=!rejectedDrafts.length;
    growComposer(box);
    browser?.reset();
  }
  chatLane=d.lane;
  chatRevision=d.revision;
  chatLog=[]; chatLoaded=false; drawChat();
}
function drawUnified(state){
  const a=$("#unified");
  if(!a) return;
  a.textContent=!chatUnifiedOn?"@panel_separate@":state?.two_way===false?"@panel_mirror@":"@panel_shared@";
  a.setAttribute("aria-pressed",String(chatUnifiedOn));
}
async function chatUnified(){
  if(switching || !ADMIN || !chatRevision || $("#say").disabled) return;
  if(chatBusy) return fail(new Error("@panel_wait@"));
  switching=true; ++chatEpoch;
  try{
    await api("/api/chat/unified",{on:!chatUnifiedOn});
  }catch(e){ fail(e); }
  finally{ switching=false; }
  await syncHistory();
}
async function syncHistory(){
  if(chatBusy || !ADMIN || switching || historyPending===chatEpoch || document.hidden
      || !$("#chatlog") || $("#say").disabled) return;
  const epoch=chatEpoch;
  historyPending=epoch;
  try{
    const d=await api("/api/chat/mark");
    if(epoch!==chatEpoch || $("#say").disabled) return;
    if(chatRevision!==d.revision)selectConversation(d);
    chatUnifiedOn=!!d.unified; drawUnified(d);
    if(browser)$("#unified").hidden=!d.available;
    if(!chatLoaded || d.mark>chatMark){
      const history=await api("/api/chat_history");
      if(epoch!==chatEpoch) return;
      chatLog=history.messages||[]; chatLoaded=true; drawChat();
    }
    chatMark=d.mark;
  }catch(e){ if(!chatLoaded && epoch===chatEpoch) fail(e); }
  finally{ if(historyPending===epoch)historyPending=null; }
}
setInterval(syncHistory,8000);

setInterval(async()=>{
  if(chatBusy || !ADMIN || switching || !chatRevision || document.hidden) return;
  const epoch=chatEpoch;
  try{
    const cur=await api("/api/chat/job?id=current");
    if(epoch===chatEpoch && cur.state==="running" && !chatBusy){ chatJob=cur.id; startWaiting(cur.started*1000); pollJob(); }
  }catch(e){  }
},6000);
function startWaiting(since){
  ++chatEpoch; chatBusy=true; chatStarted=since||Date.now(); chatSteps=[]; chatPreview="";
  if(browser) updateLive();
  clearInterval(chatTick);
  chatTick=setInterval(()=>{
    const w=$("#chatwait"); if(!w) return;
    const s=Math.round((Date.now()-chatStarted)/1000);
    w.textContent=`@panel_thinking@ ${s<60?s+"@panel_seconds@":Math.floor(s/60)+"@panel_minutes@ "+(s%60)+"@panel_seconds@"}`;
  },1000);
}
function growComposer(box){ box.style.height="auto"; box.style.height=box.scrollHeight+"px"; }
const rejectedDrafts=[];
function restoreDraft(box,text){
  if(box.value){
    rejectedDrafts.push(text);
    $("#recover").hidden=false;
  }else{
    box.value=text; growComposer(box); box.focus();
  }
}
function recoverDraft(){
  if(!rejectedDrafts.length) return;
  const box=$("#say");
  box.value=[rejectedDrafts.pop(),box.value].filter(Boolean).join("\n");
  $("#recover").hidden=!rejectedDrafts.length;
  growComposer(box); box.focus();
}
async function send(){
  if(switching || (ADMIN && !chatRevision)) return fail(new Error("@panel_wait@"));
  const box=$("#say"), text=(box?box.value:"").trim();
  if(browser?.hasFiles()){
    if(chatBusy)return fail(new Error("@panel_wait@"));
    return browser.upload(box,text);
  }
  if(!text) return;
  box.value=""; box.style.height="auto";
  if(chatBusy){



    try{
      const d=await api("/api/chat/note",{text});
      if(!d.added) throw new Error("@panel_not_added@");
      chatLog.push({role:"user",text:"↳ "+text,meta:"@panel_added@"});
    }catch(e){ restoreDraft(box,text); fail(e); }
    drawChat(); return;
  }
  chatLog.push({role:"user",text});
  startWaiting(); drawChat();
  let accepted=false;
  try{
    const r=await api("/api/chat/send",{text});
    accepted=true;
    chatJob=r.job;
    await pollJob();
  }catch(e){
    if(!accepted){
      const last=chatLog[chatLog.length-1];
      if(last && last.role==="user" && last.text===text) chatLog.pop();
      restoreDraft(box,text);
    }
    chatLog.push({role:"assistant",text:"@panel_failed@"+(e.message||e),meta:"@panel_error@"});
    fail(e);
    finishWaiting(); await syncHistory();
  }
}
function finishWaiting(){
  chatBusy=false; chatJob=null; chatPreview=""; clearInterval(chatTick);
  if(browser) updateLive();
  if(view==="chat") drawChat();
}
async function pollJob(){
  let misses=0;
  while(chatJob){
    await new Promise(res=>setTimeout(res,800));
    let d;
    try{ d=await api("/api/chat/job?id="+encodeURIComponent(chatJob)); misses=0; }
    catch(e){
      if(++misses>30){
        chatLog.push({role:"assistant",text:"@panel_broken@"+(e.message||e),meta:"@panel_error@"});
        return finishWaiting();
      }
      continue;
    }
    chatSteps=d.events||[];
    const st=$("#chatsteps"); if(st) st.innerHTML=stepsHtml();
    const prev=d.preview||"";
    if(prev && prev!==chatPreview){
      chatPreview=prev;
      const pv=$("#chatprev");
      if(pv) pv.innerHTML=md(chatPreview);
      else if(view==="chat") drawChat();
    }
    if(d.state==="running") continue;
    const took=Math.round(d.elapsed||0);
    chatLog.push({role:"assistant",
      text:d.state==="error"?"@panel_failed@"+d.error:(d.text||"@panel_empty@"),
      meta:(d.stopped?"@panel_stopped@"+d.stopped+" · ":"")+
           (took<60?took+"@panel_seconds@":Math.round(took/60)+"@panel_minutes@")+
           (d.tool_calls?`@panel_tools@${d.tool_calls}`:"")});
    announce(d.state==="error"?"@panel_failed@"+d.error:(d.text||""));
    notifyBrowser("@panel_answered@", (d.text||"").slice(0,120));
    return finishWaiting();
  }
}
async function chatReset(){
  if(switching || !chatRevision || $("#say").disabled) return;
  if(chatBusy){ $("#banner").textContent="@panel_wait@"; return; }
  if(!confirm("@panel_confirm@")) return;
  try{
    const d=await api("/api/chat/reset",{});
    browser?.reset();
    ++chatEpoch; chatLog=[]; chatLoaded=false; drawChat();
    await syncHistory();
    $("#banner").textContent="@panel_done@"; setTimeout(clearFail,4000);
  }catch(e){ fail(e); }
}
function notifyBrowser(title,body){
  try{
    if(!("Notification" in window) || Notification.permission!=="granted") return;
    if(document.visibilityState==="visible" && view==="chat") return;
    new Notification(title,{body:(body||"").slice(0,160), silent:false});
  }catch(e){ console.warn("notify:",e); }
}
VIEWS.chat();
updateLive(); setInterval(()=>{ if(!document.hidden) updateLive(); },5000);
</script>
</body></html>"""

def localized_page(locale):
    page = PAGE.replace("@LANG@", locale)
    for name, value in pack(locale)["web_panel"].items():
        page = page.replace("@panel_" + name + "@", value)
    return page
