"""Loopback client and a separate authenticated Telegram Mini App endpoint."""

import hashlib
import hmac
import html
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from urllib.parse import parse_qsl

from . import web_attachments, web_panel, web_profile


class LoopbackServer(ThreadingHTTPServer):
    """Bind the numeric local address without waiting for a reverse DNS lookup."""

    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def identity(data, token, allowed, now=None):
    if not token or not data or len(data) > 8192:
        raise ValueError("auth")
    pairs = parse_qsl(data, strict_parsing=True, max_num_fields=40)
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate field")
    received = values.pop("hash", "")
    canonical = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    if not hmac.compare_digest(
        hmac.new(key, canonical.encode(), hashlib.sha256).hexdigest(), received
    ):
        raise ValueError("signature")
    if not -15 <= (now or time.time()) - int(values["auth_date"]) <= 3600:
        raise ValueError("expired")
    user = str(json.loads(values["user"])["id"])
    if user not in allowed:
        raise ValueError("user")
    return "telegram:" + user


PAGE = """<!doctype html><html lang="@LANG@"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Project Elysium · @name@</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:48rem;background:#181522;color:#faf2ff;font:17px/1.5 system-ui;display:flex;flex-direction:column;height:100dvh;padding:1rem}
header{font-weight:700;color:#edccff;display:flex;justify-content:space-between}small{font-weight:400;color:#dcc6df}
main{flex:1;overflow:auto;padding:1rem 0}p{white-space:pre-wrap;overflow-wrap:anywhere;border-radius:1rem;background:#302940;padding:.85rem 1rem;max-width:90%;width:fit-content}
.me{margin-left:auto;background:#593967}form{display:flex;gap:.6rem}
button,textarea{padding:.75rem;border:0;border-radius:.8rem;font:inherit}button{background:#ffd2dc;color:#251029;font-weight:600;cursor:pointer}textarea{resize:none;background:#312a42;color:inherit;flex:1;min-width:0}
@PROFILE_STYLE@@UPLOAD_STYLE@</style>@BRIDGE@
<header>✧ @name@ <small role="status">@ready@</small></header>
<main role="log" aria-live="polite"></main>
@UPLOAD_TRAY@<form>@UPLOAD_CONTROLS@<textarea maxlength="16000" rows="2" required aria-label="@message@" placeholder="@message@"></textarea><button type="submit">@send@</button></form>
<script nonce="@NONCE@">
const q=s=>document.querySelector(s),box=q('textarea'),chat=q('main'),statusText=q('small'),send=q('form button[type=submit]');
const tg=@TELEGRAM@;
const secret=tg?tg.initData:(location.hash.slice(1)||sessionStorage.getItem('ely'));
if(!tg && secret){sessionStorage.setItem('ely',secret);history.replaceState(null,'','/')}
tg?.ready();
function show(text,me=false){const p=document.createElement('p');p.textContent=text;if(me)p.className='me';chat.append(p);chat.scrollTop=chat.scrollHeight}
@REMINDERS@
q('form').onsubmit=async e=>{
e.preventDefault();const text=box.value.trim();if(send.disabled||!text)return;
show(text,true);box.value='';send.disabled=true;statusText.textContent='@wait@';
try{const r=await fetch('/ask',{method:'POST',headers:{'Content-Type':'application/json','X-Session':secret},body:JSON.stringify({text})});show((await r.json()).reply)}
catch{show('@error@')}finally{send.disabled=false;statusText.textContent='@ready@';box.focus()}};
box.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();q('form').requestSubmit()}};
@PROFILE@
@UPLOAD_SCRIPT@
</script></html>"""


def server(chat, port=8765, *, mini=False):
    cfg = chat.app.cfg
    key = secrets.token_urlsafe(32)
    registry = getattr(chat.app, "registry", None)
    daily = None if mini or not registry else registry.services.get("daily")

    local = not mini and registry is not None
    panel = getattr(registry, "channels", {}).get("local_web") if local else None
    if panel and (getattr(panel, "role", None) != "admin" or not hasattr(panel, "browser_page")):
        panel = None
    memory = getattr(registry.plugins.get("memory"), "instance", None) if local else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            return None

        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def respond(self, status, data, nonce=""):
            mime = "text/html" if nonce else "application/json"
            payload = (
                data if nonce else json.dumps({"reply": data}, ensure_ascii=False)
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            extra = " https://telegram.org" if mini else ""
            frame = "https://*.telegram.org" if mini else "'none'"
            self.send_header(
                "Content-Security-Policy",
                f"default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-{nonce}'{extra}; connect-src 'self'; font-src 'self'; img-src data:; frame-ancestors {frame}; base-uri 'none'",
            )
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if panel and self.path.startswith("/static/fonts/") and self.path.endswith(".woff2"):
                font = panel.static_bytes(self.path[len("/static/"):])
                if font:
                    self.send_response(200)
                    self.send_header("Content-Type", "font/woff2")
                    self.send_header("Content-Length", str(len(font[0])))
                    self.end_headers()
                    self.wfile.write(font[0])
                    return None
            if self.path.split("?", 1)[0] != "/":
                return self.respond(404, "")
            nonce = secrets.token_urlsafe()
            reminders = REMINDERS.replace("@DAILY@", json.dumps(bool(daily and daily.enabled)))
            if panel:
                reminders = """function show(text){
                  const p=document.createElement('p');p.textContent=text;q('#reminders').append(p)
                }""" + reminders
                return self.respond(200, web_panel.render(panel, chat, nonce, memory, reminders), nonce)
            bridge = (
                '<script src="https://telegram.org/js/telegram-web-app.js"></script>'
                if mini
                else ""
            )
            page = (
                PAGE.replace("@BRIDGE@", bridge)
                .replace("@TELEGRAM@", "window.Telegram?.WebApp" if mini else "null")
                .replace("@REMINDERS@", reminders)
                .replace("@PROFILE_STYLE@", web_profile.STYLE if local else "")
                .replace("@PROFILE@", web_profile.panel(chat.ui, memory) if local else "")
                .replace("@UPLOAD_STYLE@", web_attachments.STYLE if local else "")
                .replace("@UPLOAD_TRAY@", web_attachments.TRAY if local else "")
                .replace("@UPLOAD_CONTROLS@", web_attachments.CONTROLS if local else "")
                .replace("@UPLOAD_SCRIPT@", web_attachments.SCRIPT if local else "")
                .replace("@LANG@", cfg.locale)
                .replace("@NONCE@", nonce)
            )
            for name, text in chat.ui.items():
                page = page.replace("@" + name + "@", html.escape(text))
            return self.respond(200, page, nonce)

        def do_POST(self):
            reminders = self.path == "/reminders" and daily is not None
            profile = local and self.path == "/profile"
            review = memory is not None and self.path == "/memory"
            conversation = panel is not None and self.path == "/panel"
            upload = local and self.path == "/attachments"
            notice = local and self.path == "/api/notify"
            if self.path != "/ask" and not (reminders or profile or review or notice or upload or conversation):
                return self.respond(404, "")
            try:
                auth = self.headers.get("X-Session", "")
                if mini:
                    scope = identity(
                        auth, cfg.telegram.token, cfg.telegram.allowed_chats
                    )
                else:
                    if not secrets.compare_digest(key, auth):
                        raise ValueError("session")
                    scope = "default"
                size = int(self.headers.get("Content-Length", "0"))
                if (
                    not 0 < size <= (web_attachments.BODY_LIMIT if upload or conversation else 100000)
                    or self.headers.get_content_type() != "application/json"
                ):
                    raise ValueError("body")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("body")
                if conversation:
                    try:
                        return self.respond(200, web_panel.dispatch(panel, chat, data))
                    except web_attachments.VisionDisabled:
                        return self.respond(400, chat.ui["vision_disabled"])
                    except web_attachments.InvalidUpload:
                        return self.respond(400, chat.ui["attachment_error"])
                    except (ValueError, TypeError, KeyError):
                        return self.respond(400, chat.ui["error"])
                    except (RuntimeError, OSError):
                        return self.respond(502, chat.ui["error"])
                if upload:
                    try:
                        return self.respond(200, web_attachments.reply(chat, data))
                    except web_attachments.InvalidUpload:
                        return self.respond(400, chat.ui["attachment_error"])
                    except (OSError, RuntimeError, ValueError):
                        return self.respond(502, chat.ui["error"])
                if notice:
                    telegram = registry.channels.get("telegram")
                    if not telegram or not hasattr(telegram, "panel_notice"):
                        return self.respond(403, chat.ui["denied"])
                    try:
                        result = telegram.panel_notice(data)
                    except (PermissionError, FileNotFoundError):
                        return self.respond(403, chat.ui["denied"])
                    except (OSError, RuntimeError):
                        return self.respond(502, chat.ui["error"])
                    return self.respond(200, result)
                if profile:
                    return self.respond(200, web_profile.inventory(registry))
                if review:
                    result = web_profile.review_page(memory, data, panel)
                    if result is None:
                        return self.respond(409, chat.ui["memory_changed"])
                    return self.respond(200, result)
                if reminders:
                    ack = data["ack"]
                    if (not isinstance(ack, list) or len(ack) > 20
                            or any(type(k) is not int or not 0 < k < 2**63 for k in ack)):
                        raise ValueError("ack")
                    return self.respond(200, daily.local_reminders(ack))
                message = data["text"]
                if (
                    not isinstance(message, str)
                    or not 0 < len(message.strip()) <= 16000
                ):
                    raise ValueError("message")
            except (ValueError, TypeError, KeyError, IndexError):
                return self.respond(403, chat.ui["denied"])
            try:
                answer = chat.reply(scope, message, local=not mini)
            except (RuntimeError, ValueError, OSError):
                return self.respond(502, chat.ui["error"])
            return self.respond(200, answer)

    http = LoopbackServer(("127.0.0.1", port), Handler)
    http.entry = f"http://127.0.0.1:{http.server_port}/" + ("" if mini else "#" + key)
    return http


REMINDERS = """
if(@DAILY@ && secret){
  const shown=new Set();
  async function reminders(){
    try{
      if(document.visibilityState!=='visible')return;
      const ack=[...shown];
      const r=await fetch('/reminders',{method:'POST',headers:{'Content-Type':'application/json','X-Session':secret},body:JSON.stringify({ack})});
      if(!r.ok)return;
      const items=(await r.json()).reply;
      for(const id of ack)shown.delete(id);
      if(document.visibilityState==='visible'){
        for(const item of items){
          if(!shown.has(item.id))show(item.text);
          shown.add(item.id);
        }
      }
    }catch{}finally{setTimeout(reminders,shown.size?1000:10000)}
  }
  reminders();
}
"""
