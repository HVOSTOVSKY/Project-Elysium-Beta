"""Expose the original panel's conversation controls to the local browser session."""

import base64
import html
import re

from . import web_attachments, web_profile


def _link(panel):
    channel, chat = panel._owner_chat()
    available = bool(channel and chat and channel.tg.enabled and channel._owner() == str(chat))
    unified = available and panel.unified_on()
    return {"available": available, "unified": unified,
            "two_way": unified and bool(panel.telegram_link(channel, chat))}


def dispatch(panel, chat, request):
    path, body = request.get("path"), request.get("body")
    if not isinstance(path, str) or panel.role != "admin":
        raise ValueError("panel")
    with panel._settings_lock:
        if path != "/api/chat/mark" and path != "/api/status":
            panel.check_conversation(request.get("revision"))
        return _conversation(panel, chat, path, body)


def _conversation(panel, chat, path, body):
    if body is None:
        if path == "/api/chat_history":
            return panel.chat_history(include_media=True)
        if path == "/api/chat/mark":
            return {**panel.conversation_state(), **_link(panel)}
        if path == "/api/status":
            return {"runtime": panel.chat_runtime()}
        if match := re.fullmatch(r"/api/chat/job\?id=(current|[a-f0-9]{24})", path):
            job = panel.chat_job(match[1])
            if job["state"] == "error":
                job["error"] = chat.ui["error"]
            return job
        if path.startswith("/img/"):
            name = path[5:]
            scope = panel.owner_scope()
            with panel._jobs_lock:
                if not any(job.get("_chat_scope") == scope and name in job.get("images", ())
                           for job in panel._jobs.values()):
                    raise ValueError("image")
            image = panel.image_bytes(name, limit=web_attachments.TOTAL)
            if image:
                return f"data:{image[1]};base64," + base64.b64encode(image[0]).decode("ascii")
    elif isinstance(body, dict):
        if path == "/api/chat/reset" and not body:
            panel.chat_reset()
            return {"reset": True}
        if path == "/api/chat/unified" and type(body.get("on")) is bool and _link(panel)["available"]:
            panel.set_unified(body["on"])
            return _link(panel)
        if path == "/api/control" and body == {"action": "stop"}:
            agent = panel._agent
            if agent and agent.busy and agent.scope == panel.owner_scope():
                agent.force_stop()
            return {"ok": True}
        if path == "/api/chat/send" and "files" in body:
            upload = web_attachments.prepare(chat, body)
            if isinstance(upload, str):
                raise web_attachments.VisionDisabled
            upload.names = tuple(file["name"] for file in body["files"])
            return panel.chat_send(upload.text, browser_upload=upload)
        text = body.get("text")
        if isinstance(text, str) and 0 < len(text.strip()) <= 16000:
            if path == "/api/chat/send":
                return panel.chat_send(text)
            if path == "/api/chat/note":
                return panel.chat_note(text)
    raise ValueError("panel request")


STYLE = """
.top{flex-wrap:nowrap;gap:12px}
.top .note{min-width:0;flex-shrink:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.top .live{max-width:35%}
.top button{flex:none;color:var(--dim);background:none;border:0;cursor:pointer;font:inherit;padding:.35rem}
.composer .hint .reuse{margin:0 0 0 -8px;font-size:inherit}
.composer .hint:has(.reuse) .shortcut{display:none}
.composer .hint .reuse[hidden]{display:none}
.composer:has(.file-pill) textarea{max-height:22dvh}
.top button{display:flex;align-items:center;gap:6px;border-radius:1.25rem;font-size:13px}
.top button svg{width:17px;height:17px}
.top button:hover{background:var(--panel-2);color:var(--blush)}
@media(max-width:1100px){.note{display:none}}
body.drag .composer{outline:2px dashed var(--blush)}
#reminders:empty{display:none}
#reminders{padding:1rem;color:var(--teal);overflow-wrap:anywhere}
@media(max-width:640px){
  .top{gap:4px;padding:10px 12px;flex-wrap:nowrap}
  .top .live{max-width:none;margin:0 auto 0 5px}#liveSub{display:none}.live b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .top button{flex:none;justify-content:center;width:36px;height:36px}
  .top button svg{width:19px;height:19px}
  .top button span,.composer .hint .reuse span{display:none}
  .composer .hint{column-gap:7px}.composer .hint .reuse{margin:0;padding:8px}
  .composer .hint .reuse svg{width:18px;height:18px}
  .brand{font-size:15px}
}
@media(max-width:360px){
  .top{padding:8px}.brand{font-size:0;gap:0}
  .composer .hint{column-gap:3px;font-size:12px}

}
"""

BRIDGE = """
const q=s=>document.querySelector(s);
const secret=location.hash.slice(1)||sessionStorage.getItem('ely');
if(secret){sessionStorage.setItem('ely',secret);history.replaceState(null,'','/')}
const browser={
  async call(path,body){
    const r=await fetch('/panel',{method:'POST',headers:{'Content-Type':'application/json','X-Session':secret},
      body:JSON.stringify({path,body,revision:chatRevision})});
    const {reply}=await r.json();
    if(!r.ok)throw new Error(reply||'@error@');
    return reply;
  },
  mount(box){
    const send=q('#chatgo');
    @PICKER@
    const paths=['M12 3 2 8l10 5 10-5ZM2 12l10 5 10-5M2 16l10 5 10-5',
                 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6ZM12 6v14'];
    queueMicrotask(()=>document.querySelectorAll('.top button').forEach((button,i)=>{
      const label=document.createElement('span');
      button.title=label.textContent=button.textContent;
      button.setAttribute('aria-label',button.title);
      button.replaceChildren(glyph(paths[i]),label);
    }));
    this.sentFiles=sentFiles;
    this.hasFiles=()=>files.length>0;
    this.reset=()=>{this.media.clear();files=[];previous?.remove();previous=null;info.textContent='';redraw()};
    this.upload=async(box,text)=>{
      if(send.disabled)return;
      const batch=files;
      const flag=on=>{
        send.disabled=attach.disabled=box.disabled=on;
        for(const el of tray.querySelectorAll('button'))el.disabled=on;
      };
      flag(true);
      info.textContent='';
      let result;
      try{
        const payload={text,files:await Promise.all(batch.map(readFile))};
        result=await this.call('/api/chat/send',payload);
      }catch(e){info.textContent=e.message||'@error@';return}
      finally{flag(false)}
      this.reset();
      previous=reuseButton(batch);
      attach.after(previous);
      box.value='';box.style.height='auto';box.focus();
      chatLog.push({role:'user',text,files:batch.map(f=>({name:f.name}))});
      chatJob=result.job;
      startWaiting();drawChat();
      await pollJob();
    };
  },
  media:new Map(),
  refresh(){
    q('#attach').disabled=chatBusy;
    document.querySelectorAll('#chatlog > .bubble').forEach((el,i)=>{
      if(chatLog[i]?.files)el.querySelector('.text').append(this.sentFiles(chatLog[i].files));
    });
    const reuse=q('.hint .reuse');
    if(reuse)reuse.hidden=chatBusy;
    for(const link of document.querySelectorAll('a[data-image]')){
      const path=link.dataset.image;
      link.removeAttribute('data-image');
      if(!this.media.has(path)){
        if(this.media.size>=4)this.media.delete(this.media.keys().next().value);
        this.media.set(path,this.call(path));
      }
      this.media.get(path).then(url=>{
        link.download=path.slice(5);link.href=url;
        const img=link.querySelector('img');
        img.onload=()=>{if(link.isConnected)window.scrollTo(0,document.body.scrollHeight)};
        img.src=url;
      }).catch(()=>{this.media.delete(path);link.textContent=path.slice(5)});
    }
  }
};
"""


def render(panel, chat, nonce, memory, reminders):
    page = panel.browser_page(chat.app.cfg.locale).replace("__ROLE__", "admin")
    style = web_profile.STYLE + web_attachments.STYLE + STYLE
    script = BRIDGE.replace("@PICKER@", web_attachments.PICKER)
    page = (page.replace("</style>", style + "</style>")
            .replace("<script>", f'<script nonce="{nonce}">')
            .replace("const browser=null;", script)
            .replace('<div id="view">', '<div id="reminders" role="status"></div><div id="view">')
            .replace('<textarea id="say"', web_attachments.TRAY + '<textarea id="say"')
            .replace('<span class="shortcut">', web_attachments.CONTROLS + '<span class="shortcut">')
            .replace('</script>', web_profile.panel(chat.ui, memory) + reminders + '</script>'))
    for key, value in chat.ui.items():
        page = page.replace("@" + key + "@", html.escape(value))
    return page
