"""File controls shared by the two local chat clients."""

from .attachment_reader import DOCUMENT_SUFFIXES

COUNT = 10
TOTAL = 20 * 1024 * 1024
IMAGE = 8_000_000
PICTURES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


STYLE = """
#uploads{display:flex;gap:6px;flex-wrap:wrap;overflow:auto;max-height:24dvh;scrollbar-width:thin}
.sent-files{display:flex;flex-wrap:wrap;gap:6px;justify-content:flex-end;white-space:normal}
.sent-files .file-pill{padding:5px 10px;background:var(--panel,#312a42)}
.sent-files:not(:first-child){margin-top:7px}
#uploads:not(:empty){padding:2px 0 10px}
.file-pill{display:inline-flex;align-items:center;min-width:0;max-width:min(100%,18rem);
  padding:2px 2px 2px 11px;border:1px solid var(--line-2,#57476c);border-radius:999px;
  background:var(--panel-2,#2b2338);color:var(--ink,#ece6f6)}
.file-pill,.reuse{font-family:inherit;font-size:13px;font-weight:400;line-height:1.4}
.file-name{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.file-ext{flex:none;white-space:nowrap;color:var(--dim,#c0b7d0)}
.file-pill>svg,.reuse svg{color:var(--blush,#c9a7ff);flex:none;width:16px;height:16px}
.file-pill>svg{margin-right:7px}
#uploads button,#attach,button.reuse{display:inline-flex;align-items:center;justify-content:center;
  border:0;background:transparent;color:var(--dim,#c0b7d0);border-radius:999px}
#uploads button{padding:0;width:28px;height:28px;flex:none;margin-left:3px}
#uploads button svg{width:14px;height:14px}
#uploads button:focus-visible{outline:2px solid var(--blush,#c9a7ff);outline-offset:-1px}
.file-pill:focus-within{border-color:var(--blush,#c9a7ff)}
#attach{padding:7px;min-width:36px;min-height:36px;align-self:center}
#attach svg{width:20px;height:20px}
button.reuse{gap:6px;padding:6px 10px;min-height:34px;margin:-.45rem 0 1rem auto;display:flex}
#attach:hover,#uploads button:hover,button.reuse:hover{background:var(--raised,#49365f);color:var(--blush-hover,#efe3ff)}
@media(pointer:coarse){#uploads button{height:34px;width:34px}#attach,button.reuse{min-height:40px}}
#upload-info{color:#ffd3bb;overflow-wrap:anywhere}
#upload-info:not(:empty){padding:.6rem 0}
form:has(.reuse){flex-wrap:wrap}
form button.reuse{margin:0;order:1;flex-basis:100%;justify-content:flex-start}
body.drag form{outline:2px dashed #ffd2dc;outline-offset:4px}
button{cursor:pointer}button:disabled{cursor:wait;opacity:.65}
@media(max-width:400px){form{gap:.35rem}form button,form textarea{padding:.65rem}}
"""

CONTROLS = """
<input type="file" multiple hidden id="picker" accept="@SUFFIXES@">
<button id="attach" type="button" aria-label="@upload_label@" title="@upload_label@ · @upload_limits@">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
 stroke-linecap="round" aria-hidden="true">
<path d="M20 12l-8 8a6 6 0 0 1-8-9l9-9a4 4 0 0 1 6 6l-9 9a2 2 0 0 1-3-3l8-8"/>
</svg></button>
""".replace("@SUFFIXES@", ",".join(sorted(DOCUMENT_SUFFIXES | PICTURES.keys())))

TRAY = '<div id="uploads" aria-live="polite"></div><small id="upload-info" role="alert"></small>'

PICKER = """
const picker=q('#picker'), attach=q('#attach'), tray=q('#uploads'), info=q('#upload-info');
const allowed=picker.accept.split(',');
let files=[], previous=null;
function glyph(path){
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  const mark=document.createElementNS(svg.namespaceURI,'path');
  mark.setAttribute('d',path);
  mark.setAttribute('stroke','currentColor');
  mark.setAttribute('stroke-width','1.8');
  mark.setAttribute('stroke-linecap','round');
  mark.setAttribute('stroke-linejoin','round');
  mark.setAttribute('fill','none');
  svg.append(mark);
  return svg;
}
function reuseButton(batch){
  const button=document.createElement('button');
  button.type='button';
  button.className='reuse';
  button.title='@upload_again@';
  button.setAttribute('aria-label',button.title);
  const label=document.createElement('span');
  label.textContent=button.title;
  button.append(glyph('M3 10a9 9 0 1 1 2 8M3 4v6h6'),label);
  button.onclick=()=>{if(addFiles(batch))button.remove()};
  return button;
}
function filePill(name){
  const pill=document.createElement('span');
  const title=document.createElement('bdi'), ext=document.createElement('span');
  const dot=name.lastIndexOf('.');
  title.className='file-name';
  title.textContent=name.slice(0,dot);
  ext.className='file-ext';
  ext.textContent=name.slice(dot);
  pill.className='file-pill';
  pill.title=name;
  const icon=['.png','.jpg','.jpeg'].includes(ext.textContent.toLowerCase())
    ?'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l6-6 5 5 3-3 4 4M15 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0'
    :'M5 3h9l5 5v13H5ZM14 3v6h5M9 13h6M9 17h4';
  pill.append(glyph(icon),title,ext);
  return pill;
}
function sentFiles(batch){
  const sent=document.createElement('span');
  sent.className='sent-files';
  for(const file of batch)sent.append(filePill(file.name));
  return sent;
}
function redraw(){
  tray.replaceChildren();
  box.required=!files.length;
  files.forEach((file,i)=>{
    const pill=filePill(file.name), remove=document.createElement('button');
    remove.type='button';
    remove.setAttribute('aria-label','@upload_remove@ '+file.name);
    remove.append(glyph('M6 6l12 12M18 6 6 18'));
    pill.append(remove);
    remove.onclick=()=>{
      files.splice(i,1);
      info.textContent='';
      redraw();
      (tray.querySelectorAll('button')[i]||tray.lastElementChild?.querySelector('button')||attach).focus();
    };
    tray.append(pill);
  });
}
function addFiles(incoming){
  if(send.disabled||attach.disabled||!incoming.length)return;
  const next=[...files,...incoming];
  if(next.length>MAX_ITEMS||next.reduce((n,f)=>n+f.size,0)>MAX_TOTAL||next.some(f=>{
    const suffix=f.name.slice(f.name.lastIndexOf('.')).toLowerCase();
    return !f.size||!allowed.includes(suffix)||(['.png','.jpg','.jpeg'].includes(suffix)&&f.size>MAX_IMAGE);
  })){
    info.textContent='@upload_limits@';
    return false;
  }
  files=next;
  info.textContent='';
  redraw();
  box.focus();
  return true;
}
attach.onclick=()=>picker.click();
picker.onchange=()=>{addFiles(picker.files);picker.value=''};
box.onpaste=e=>{
  if(e.clipboardData.files.length){e.preventDefault();addFiles(e.clipboardData.files)}
};
window.ondragover=e=>{
  if(e.dataTransfer.types.includes('Files')){e.preventDefault();document.body.classList.add('drag')}
};
window.ondragleave=e=>{if(!e.relatedTarget)document.body.classList.remove('drag')};
window.ondrop=e=>{
  document.body.classList.remove('drag');
  if(e.dataTransfer.files.length){e.preventDefault();addFiles(e.dataTransfer.files)}
};
function readFile(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve({name:file.name,data:reader.result.split(',')[1]});
    reader.onerror=reader.onabort=()=>reject(new Error());
    reader.readAsDataURL(file);
  });
}
""".replace("MAX_ITEMS", str(COUNT)).replace("MAX_TOTAL", str(TOTAL)).replace("MAX_IMAGE", str(IMAGE))
