/* Eliza avatar, speech and desktop widget */
(function(){
"use strict";
const DESKTOP = location.pathname === "/avatar";
// Full-body desktop view
const BODY = DESKTOP && new URLSearchParams(location.search).get("mode") === "body";
// Reuse the script version in asset URLs.
const VER = document.currentScript ? new URL(document.currentScript.src).searchParams.get("v") || "" : "";
const CALM = matchMedia("(prefers-reduced-motion: reduce)").matches;
const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : {method: "POST",
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || ("HTTP " + r.status));
  return d;
};
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const approach = (cur, goal, k) => cur + (goal - cur) * k;
const SIZES = {s: 170, m: 230, l: 300};
const STATE_WORDS = {sleeping: "спит — модель выгружена", idle: "",
  listening: "слушаю…", hearing: "разбираю речь…", thinking: "думает…",
  working: "работает", speaking: "говорит", off: ""};
// Show current activity and speech when the panel opens.
const VIEW_LINES = {
  garden: ["sit", "Мой сад: тёплые разговоры с тобой. Нажми цветок — вспомним вместе."],
  diary: ["think", "Здесь то, что я решила сама, и мои записи за день."],
  lab: ["spell", "Лаборатория: тут я проверяю идеи — свои и твои."],
  code: ["think", "Выдели кусок кода — справа спросишь меня о нём."],
  memory: ["nod", "Это то, что я о тебе помню."],
  images: ["phone", "Картинки — мои и наши."],
  doctor: ["think", "Диагностика: если что-то болит — здесь видно."],
};

/* Portrait */
/* Use a still portrait without 3D. */
class Still {
  constructor(stage) {
    stage.innerHTML = `<img class="ely-still" src="/static/eliza-face.png?v=${VER}" alt="Элиза">`;
  }
  pointer() {}
}

class Ears {
  constructor(onUtterance, onLevel) {
    this.onUtterance = onUtterance; this.onLevel = onLevel;
    this.mode = "off"; this.sensitivity = 3; this.paused = false;
    this.ctx = null; this.stream = null; this.node = null;
    this.rec = null; this.pre = []; this.floor = -58;
    this.loud = 0; this.quiet = 0; this.closeAt = 0;
  }
  async open() {
    if (this.stream) return true;
    if (this.opening) return this.opening;
    const ticket = this.ticket = {};
    const pending = this.acquire(ticket);
    this.opening = pending;
    try { return await pending; }
    finally { if (this.opening === pending) this.opening = null; }
  }
  async acquire(ticket) {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: {
        echoCancellation: true, noiseSuppression: true, autoGainControl: true}});
    } catch (error) {
      if (this.ticket !== ticket) return false;
      throw error;
    }
    if (this.ticket !== ticket || this.mode === "off") {
      stream.getTracks().forEach(track => track.stop());
      return false;
    }
    this.stream = stream;
    try { this.attach(); }
    catch (error) { this.close(); throw error; }
    return true;
  }
  attach() {
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = this.ctx.createMediaStreamSource(this.stream);
    // ScriptProcessor is deprecated but widely supported.
    this.node = this.ctx.createScriptProcessor(2048, 1, 1);
    this.node.onaudioprocess = e => this.feed(new Float32Array(e.inputBuffer.getChannelData(0)));
    src.connect(this.node); this.node.connect(this.ctx.destination);
  }
  close() {
    this.ticket = this.opening = null;
    this.loud = this.quiet = this.closeAt = 0;
    if (this.node) { this.node.disconnect(); this.node.onaudioprocess = null; }
    if (this.stream) this.stream.getTracks().forEach(tr => tr.stop());
    if (this.ctx) this.ctx.close().catch(() => {});
    this.stream = this.ctx = this.node = null; this.rec = null; this.pre = [];
  }
  feed(chunk) {
    let sum = 0;
    for (let i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
    const db = 20 * Math.log10(Math.sqrt(sum / chunk.length) + 1e-9);
    const thr = Math.max(-52, this.floor + [16, 13, 10, 8, 6][this.sensitivity - 1]);
    this.onLevel(clamp((db - this.floor) / 30, 0, 1));
    if (this.rec) this.rec.push(chunk);
    else if (this.mode === "always" && !this.paused) { this.pre.push(chunk); if (this.pre.length > 12) this.pre.shift(); }
    if (this.mode !== "always" || this.paused) {
      if (!this.rec) this.floor = approach(this.floor, db, .03);
      return;
    }
    const loud = db > thr;
    if (!this.rec) {
      this.loud = loud ? this.loud + 1 : 0;
      if (!loud) this.floor = approach(this.floor, db, .05);
      if (this.loud >= 3) { this.rec = [...this.pre]; this.pre = []; this.quiet = 0; }
      return;
    }
    this.quiet = loud ? 0 : this.quiet + 1;
    const secs = this.rec.length * 2048 / this.ctx.sampleRate;
    if (this.quiet >= 21 || secs > 25) this.finish(secs >= .6);
  }
  async press() {           // Hold to record.
    this.closeAt = 0;
    if (!await this.open()) return false;
    const ctx = this.ctx;
    if (!ctx) return false;
    if (ctx.state === "suspended") await ctx.resume();
    if (this.ctx !== ctx || this.mode === "off") return false;
    this.rec = []; this.pre = [];
    return true;
  }
  release() {
    if (!this.rec) {
      if (this.mode !== "always") this.close();
      return;
    }
    const secs = this.rec.length * 2048 / this.ctx.sampleRate;
    this.finish(secs >= .5);
    if (this.mode === "button") this.closeAt = Date.now() + 30000;
  }
  finish(keep) {
    const chunks = this.rec; this.rec = null; this.quiet = this.loud = 0;
    if (keep && chunks && chunks.length) this.onUtterance(wavBase64(chunks, this.ctx.sampleRate));
  }
  tick() {   // Release the microphone between push-to-talk recordings.
    if (this.mode !== "always" && this.stream && !this.rec && this.closeAt && Date.now() > this.closeAt) {
      this.close(); this.closeAt = 0;
    }
  }
}

function wavBase64(chunks, rate) {
  let n = 0; for (const c of chunks) n += c.length;
  const flat = new Float32Array(n); let o = 0;
  for (const c of chunks) { flat.set(c, o); o += c.length; }
  const ratio = rate / 16000, len = Math.floor(n / ratio), pcm = new Int16Array(len);
  for (let i = 0; i < len; i++) {
    const a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio));
    let acc = 0; for (let j = a; j < b; j++) acc += flat[j];
    pcm[i] = clamp(acc / Math.max(1, b - a), -1, 1) * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const str = (at, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(at + i, s.charCodeAt(i)); };
  str(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
  dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true);
  dv.setUint16(34, 16, true); str(36, "data"); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  const bytes = new Uint8Array(buf); let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

/* Speech */
class Mouth {
  constructor(onLevel) {
    this.onLevel = onLevel; this.ctx = null; this.an = null; this.audio = null;
    this.job = ""; this.speaking = false; this.raf = 0;
  }
  ensure() {
    if (this.ctx) return;
    this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    this.an = this.ctx.createAnalyser(); this.an.fftSize = 1024;
    this.an.connect(this.ctx.destination);
    this.td = new Float32Array(this.an.fftSize); this.fd = new Uint8Array(this.an.frequencyBinCount);
  }
  async say(text) {
    this.stop(false);
    const request = this.request = {};
    try {
      const d = await api("/api/voice/say", {text});
      if (request !== this.request || !d.id) return;
      this.job = d.id; this.speaking = true; this.meter();
      for (let n = 0; n < d.chunks && request === this.request; n++) {
        for (;;) {
          if (request !== this.request) return;
          const j = await api("/api/voice/job?id=" + d.id).catch(() => ({state: "error"}));
          if (request !== this.request) return;
          if (j.ready?.includes(n)) { this.words = j.text?.[n] || ""; break; }
          if (["error","stopped","done"].includes(j.state)) return;
          await new Promise(r => setTimeout(r, 350));
        }
        await this.play(`/api/voice/audio?id=${d.id}&n=${n}`);
      }
    } finally {
      if (request === this.request) {
        this.request = null; this.speaking = false; this.job = "";
      }
    }
  }
  play(url) {
    this.ensure();
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    return new Promise(resolve => {
      const a = new Audio(url); a.crossOrigin = "anonymous"; this.audio = a; a.irisWords = this.words;
      const src = this.ctx.createMediaElementSource(a); src.connect(this.an);
      let finished = false, late;
      const off = () => {
        if (late === undefined) return;
        for (const ev of ["pointerdown", "keydown"]) document.removeEventListener(ev, go, true);
        clearTimeout(late); late = undefined;
      };
      const done = () => {
        if (finished) return;
        finished = true; off(); src.disconnect();
        a.onended = a.onerror = null;
        if (this.audio === a) { this.audio = null; this.cancelPlay = null; }
        resolve();
      };
      const go = () => {
        if (finished) return;
        off(); if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
        a.play().catch(done);
      };
      this.cancelPlay = () => { a.pause(); done(); };
      a.onended = a.onerror = done;
      // Browser autoplay requires a user gesture.
      a.play().catch(err => {
        if (finished) return;
        console.warn(err);
        Ely.hint("Браузер не пускает звук без нажатия — кликни где угодно, договорю");
        for (const ev of ["pointerdown", "keydown"]) document.addEventListener(ev, go, true);
        late = setTimeout(done, 120000);
      });
    });
  }
  meter() {
    cancelAnimationFrame(this.raf);
    const step = () => {
      if (!this.speaking) { this.onLevel(0, null, .5); return; }
      if (this.an) {
        this.an.getFloatTimeDomainData(this.td); this.an.getByteFrequencyData(this.fd);
        let s = 0; for (let i = 0; i < this.td.length; i++) s += this.td[i] * this.td[i];
        const rms = Math.sqrt(s / this.td.length);
        // Use the spectral balance to estimate vowel width.
        let lo = 0, hi = 0; const bin = this.ctx.sampleRate / this.an.fftSize;
        for (let i = 1; i < this.fd.length; i++) { const f = i * bin;
          if (f < 900) lo += this.fd[i]; else if (f < 4000) hi += this.fd[i]; }
        this.onLevel(clamp((rms - .008) * 9, 0, 1), this.td, hi / (lo + hi + 1));
      }
      this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
  }
  stop(tell = true) {
    this.request = null; this.job = ""; this.speaking = false;
    this.cancelPlay?.();
    if (tell) api("/api/voice/stop", {}).catch(() => {});
  }
}

/* Combine the signals. */
const Ely = {
  settings: null, server: {state: "idle"}, puppet: null, ears: null, mouth: null,
  local: "", hintText: "", hintUntil: 0, lastReply: null, myJobs: new Set(),
  root: null, collapsed: false,

  async boot() {
    try { this.settings = await api("/api/avatar/settings"); }
    catch (e) { console.warn("аватар: настройки не пришли", e); return; }
    // Keep the portrait when the corner widget is off.
    this.haloOnly = !DESKTOP && !this.settings.avatar;
    // Check for $ELY_HOME/avatar/eliza.vrm.
    this.mount();
    if (this.settings.model3d && this.settings.avatar_kind !== "2d") {
      try {
        const mod = await import("/static/avatar3d.js?v=" + VER);
        this.puppet = await mod.create(this.root.querySelector(".ely-stage"), {
          url: "/avatar/model.vrm", mode: BODY ? "body" : "bust", quality: this.settings.quality,
          onDouble: () => this.toggleMic()});
        this.root.classList.add("ely-3d");
      } catch (e) {
        console.warn("аватар: 3D не поднялся, будет портрет", e);
        this.root.querySelector(".ely-stage").innerHTML = "";
        this.puppet = null;
      }
    }
    if (!this.puppet) this.puppet = new Still(this.root.querySelector(".ely-stage"));
    this.ears = new Ears(b64 => this.heard(b64), lvl => { this.puppet.mic = lvl; });
    this.mouth = new Mouth((lvl, wave, round) => {
      this.puppet.voiceAudio = this.mouth.audio; this.puppet.level = lvl; this.puppet.wave = wave; this.puppet.round = round; });
    this.apply();
    // The home page controls placement via sumerki.js.
    window.dispatchEvent(new Event("ely:avatar"));
    this.poll(); setInterval(() => this.poll(), 1000);
    let waiting = false;
    setInterval(async () => {
      if (waiting || !this.puppet?.iris || document.hidden) return;
      waiting = true;
      try { this.puppet.bodyState = await api("/api/avatar/layers"); }
      catch { this.puppet.bodyState = null; }
      finally { waiting = false; }
    }, 200);
    setInterval(() => { this.ears.tick(); this.draw(); }, 400);
    document.addEventListener("pointermove", e => this.pointer(e));
    document.addEventListener("pointerdown", () => {
      if (this.mouth.ctx && this.mouth.ctx.state === "suspended") this.mouth.ctx.resume(); }, {once: false});
    document.addEventListener("keydown", e => {
      if (e.code === "Space" && e.ctrlKey && !e.repeat && !e.defaultPrevented && !this.quietHere()
          && !this.haloOnly && this.settings.voice_mode !== "off") {
        e.preventDefault(); this.press("shortcut");
      } });
    document.addEventListener("keyup", e => {
      if (e.code === "Space") this.release("shortcut"); });
    window.addEventListener("blur", () => {
      if (this.hold) { this.cancelMic(); this.draw(); }
    });
    window.addEventListener("pagehide", () => { this.cancelMic(true); });
    window.addEventListener("pageshow", event => { if (event.persisted) this.apply(); });
  },
  mount() {
    const root = document.createElement("div");
    root.className = (BODY ? "ely-av ely-body" : DESKTOP ? "ely-av ely-desk" : "ely-av")
      + (this.haloOnly ? " ely-halo-only" : "");
    root.innerHTML = `<div class="ely-stage" title="Элиза — нажми, чтобы позвать"></div>
      <div class="ely-quick" hidden id="ely-actions" role="group" aria-label="Попросить Элизу">
        <button data-q="chat">💬 Поговорить</button>
        <button data-q="что у меня сейчас на экране?">🖥 Что на экране</button>
        <button data-q="сводка">🗒 Сводка</button>
        <button data-q="как там комп?">🌡 Как комп</button>
        <button data-q="@wave">👋 Помаши</button>
      </div>
      <div class="ely-status" aria-live="polite"></div>
      <div class="ely-ctl">
        <button class="ely-mic" title="Держи и говори (или Ctrl+Пробел)" aria-label="Говорить">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>
        <button class="ely-mode" title="Микрофон: выключен / по кнопке / всегда"></button>
        <button class="ely-hush" title="Замолчать" aria-label="Замолчать">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="6" y="6" width="12" height="12" rx="2"/></svg></button>
        ${DESKTOP ? "" : `<button class="ely-min" title="Свернуть" aria-label="Свернуть">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 12h12"/></svg></button>`}
      </div>`;
    document.body.appendChild(root);
    this.root = root;
    const mic = root.querySelector(".ely-mic");
    mic.addEventListener("pointerdown", e => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault(); mic.setPointerCapture(e.pointerId); this.press("pointer");
    });
    mic.addEventListener("pointerup", () => this.release("pointer"));
    const cancel = () => {
      if (this.hold && this.hold.source === "pointer") { this.cancelMic(); this.draw(); }
    };
    mic.addEventListener("pointercancel", cancel);
    mic.addEventListener("lostpointercapture", cancel);
    mic.addEventListener("keydown", e => {
      if (!e.ctrlKey && (e.key === " " || e.key === "Enter")) {
        e.preventDefault(); if (!e.repeat) this.press("button");
      }
    });
    mic.addEventListener("keyup", e => {
      if (e.key === " " || e.key === "Enter") this.release("button");
    });
    mic.addEventListener("blur", () => {
      if (this.hold && this.hold.source === "button") { this.cancelMic(); this.draw(); }
    });
    root.querySelector(".ely-mode").addEventListener("click", () => {
      const order = ["off", "button", "always"];
      this.save({voice_mode: order[(order.indexOf(this.settings.voice_mode) + 1) % 3]});
    });
    root.querySelector(".ely-hush").addEventListener("click", () => this.mouth.stop());
    const min = root.querySelector(".ely-min");
    if (min) min.addEventListener("click", () => { this.collapsed = !this.collapsed; this.apply(); });
    const stage = root.querySelector(".ely-stage");
    if (!DESKTOP) {
      stage.tabIndex = 0;
      stage.setAttribute("role", "button");
      stage.setAttribute("aria-label", "Попросить Элизу");
      stage.setAttribute("aria-controls", "ely-actions");
      stage.setAttribute("aria-expanded", "false");
      stage.addEventListener("keydown", e => {
        if (!e.ctrlKey && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault(); if (!e.repeat) stage.click();
        }
      });
      root.addEventListener("keydown", e => {
        if (e.key === "Escape" && !root.querySelector(".ely-quick").hidden) {
          e.stopPropagation(); this.toggleQuick(false); stage.focus();
        }
      });
      root.addEventListener("focusout", e => {
        if (!root.contains(e.relatedTarget)) this.toggleQuick(false);
      });
    }
    stage.addEventListener("click", () => {
      if (this.collapsed) { this.collapsed = false; this.apply(); return; }
      if (!DESKTOP) this.toggleQuick(); });
    root.querySelector(".ely-quick").addEventListener("click", e => {
      const b = e.target.closest("button[data-q]"); if (b) this.quick(b.dataset.q); });
    document.addEventListener("pointerdown", e => {
      if (!root.contains(e.target)) this.toggleQuick(false); });
    this.watchViews();
    try { this.collapsed = localStorage.getItem("ely.av.min") === "1"; } catch (e) { /* Expand by default without storage. */ }
  },
  apply() {
    const s = this.settings, r = this.root;
    if (!r) return;
    // Honor the panel visibility preference.
    this.haloOnly = !DESKTOP && !s.avatar;
    r.classList.toggle("ely-halo-only", this.haloOnly);
    r.dataset.size = s.size || "m";
    r.classList.toggle("ely-collapsed", this.collapsed && !DESKTOP);
    if (!DESKTOP) {
      if (this.collapsed) this.toggleQuick(false);
      r.querySelector(".ely-min").setAttribute("aria-label", this.collapsed ? "Развернуть" : "Свернуть");
      r.querySelector(".ely-stage").setAttribute("aria-label", this.collapsed ? "Развернуть Элизу" : "Попросить Элизу");
    }
    try { localStorage.setItem("ely.av.min", this.collapsed ? "1" : "0"); } catch (e) { /* Optional */ }
    if (!DESKTOP) r.style.setProperty("--ely-w", (SIZES[s.size] || 230) + "px");
    const words = {off: "микрофон выкл", button: "по кнопке", always: "слушаю всегда"};
    r.querySelector(".ely-mode").textContent = words[s.voice_mode] || "";
    r.querySelector(".ely-mic").hidden = s.voice_mode === "off";
    const mode = this.quietHere() || this.haloOnly ? "off" : s.voice_mode;
    if (this.ears.mode !== mode) {
      this.cancelMic(true);
      this.ears.mode = mode;
    }
    this.ears.sensitivity = s.sensitivity || 3;
    if (this.ears.mode === "always") this.ears.open().catch(e => this.micFail(e));
    else if (this.ears.mode === "off") this.ears.close();
    const svg = r.querySelector(".ely-stage > svg");
    if (svg) svg.setAttribute("viewBox", this.collapsed && !DESKTOP ? "128 150 144 150" : "0 0 400 560");
    if (this.puppet && this.puppet.resize) requestAnimationFrame(() => this.puppet.resize());
    this.draw();
  },
  quietHere() {   // Leave listening to the active desktop window.
    return !DESKTOP && !!this.settings.desktop_alive;
  },
  async save(patch) {
    try { this.settings = await api("/api/avatar/settings", patch); this.apply(); }
    catch (e) { this.hint("Не сохранилось: " + e.message); }
  },
  world(data) { if (this.puppet && this.puppet.world) this.puppet.world(data); },
  pointer(e) {
    if (!this.puppet) return;
    if (BODY && this.puppet.pointerScreen) { this.puppet.pointerScreen(e.clientX, e.clientY); return; }
    const box = this.root.querySelector(".ely-stage").getBoundingClientRect();
    const cx = box.left + box.width / 2, cy = box.top + box.height * .42;
    const span = DESKTOP ? Math.max(box.width, box.height) : 700;
    this.puppet.pointer((e.clientX - cx) / span, (e.clientY - cy) / span);
  },
  micFail(e) {
    this.cancelMic(true);
    this.ears.mode = "off";
    this.hint(e && e.name === "NotAllowedError" ? "Микрофон не разрешён — разреши в браузере"
      : "Микрофон не открылся: " + (e && e.message || e));
  },
  async press(source = "toggle") {
    if (this.hold || this.local || !["always", "button"].includes(this.settings.voice_mode) || this.quietHere() || this.haloOnly) return;
    if (this.mouth.speaking) this.mouth.stop();
    const hold = this.hold = {source};
    this.ears.mode = this.settings.voice_mode;
    try {
      const ready = await this.ears.press();
      if (this.hold !== hold) return;
      if (!ready) { this.hold = null; return; }
      this.local = "listening"; this.draw();
    } catch (e) { if (this.hold === hold) this.micFail(e); }
  },
  release(source) {
    if (!this.hold || (source && this.hold.source !== source)) return;
    this.hold = null;
    if (this.local === "listening") this.local = "";
    this.ears.release();
    this.draw();
  },
  cancelMic(stopDevice = false) {
    this.hold = this.transcription = null;
    if (this.local === "listening" || this.local === "hearing") this.local = "";
    if (stopDevice || this.ears.mode !== "always") this.ears.close();
    else this.ears.finish(false);
  },
  toggleMic() {
    if (this.hold) this.release(); else this.press();
  },
  hitbox() {      // Bounds for the desktop.py hit mask
    const b = this.puppet && this.puppet.hitbox ? this.puppet.hitbox() : null;
    if (!b) return null;
    const tip = this.root.querySelector(".ely-status");
    if (!tip || !tip.textContent) return b;
    const r = tip.getBoundingClientRect();
    const x0 = Math.min(b[0], r.left), y0 = Math.min(b[1], r.top);
    const x1 = Math.max(b[0] + b[2], r.right), y1 = Math.max(b[1] + b[3], r.bottom);
    return [Math.floor(x0), Math.floor(y0), Math.ceil(x1 - x0), Math.ceil(y1 - y0)];
  },
  async heard(b64) {
    if (this.quietHere() || this.haloOnly || this.settings.voice_mode === "off") return;
    const request = this.transcription = {};
    this.local = "hearing"; this.draw();
    let text = "";
    try { text = ((await api("/api/voice/listen", {audio: b64})).text || "").trim(); }
    catch (e) { if (request === this.transcription) this.hint(e.message); }
    if (request !== this.transcription) return;
    this.transcription = null;
    this.local = "";
    if (this.quietHere() || this.haloOnly || this.settings.voice_mode === "off") { this.draw(); return; }
    if (text.replace(/[^\p{L}]/gu, "").length < 2) { this.draw(); return; }
    // Always-on mode accepts a wake phrase or a reply within 30 seconds of speech. Ignore background audio.
    if (this.settings.voice_mode === "always" && this.settings.wake !== false) {
      const named = /^\s*(?:эй\s*,?\s*)?(?:элиз|eliz)/i.test(text);
      if (!named && Date.now() - (this.lastReplyAt || 0) > 30000) {
        this.hint("слышу фон — зови «Элиза, …»", 2500); this.draw(); return;
      }
    }
    this.hint("«" + text.slice(0, 80) + (text.length > 80 ? "…" : "") + "»", 5000);
    try {
      // Use the page chat for panel input.
      const job = window.elyChatSend ? await window.elyChatSend(text)
        : (await api("/api/chat/send", {text})).job;
      if (job) {
        this.myJobs.add(job);
        if (this.myJobs.size > 128) this.myJobs.delete(this.myJobs.values().next().value);
      }
    } catch (e) { this.hint("Не отправилось: " + e.message); }
    this.draw();
  },
  async poll() {
    const request = this.pollRequest = (this.pollRequest || 0) + 1;
    let s;
    try { s = await api("/api/avatar/state"); } catch (e) { return; }
    if (request < (this.lastPoll || 0)) return;
    this.lastPoll = request;
    if (!DESKTOP && this.settings && typeof s.desktop_alive === "boolean"
        && this.settings.desktop_alive !== s.desktop_alive) {
      this.settings.desktop_alive = s.desktop_alive;
      if (s.desktop_alive) this.mouth.stop(false);
      this.apply();
    }
    const first = this.lastReply === null;
    this.server = s;
    if (this.puppet) {
      // Explicit gestures take temporary priority.
      this.puppet.emotion = (s.act && s.act.emotion) || s.emotion || "neutral";
      this.puppet.intensity = typeof s.intensity === "number" ? s.intensity : 1;
      this.puppet.neco = !!s.neco;
      this.puppet.sound = s.sound || null;
      this.puppet.bodyState = s.body;
    }
    if (!this.gmTimer) this.gmTimer = setInterval(() => this.draw(), 1500);   // GM scene without a pending response
    if (s.act && s.act.id !== this.lastAct) {
      if (!(this.puppet?.iris && s.body?.layers?.gesture?.id === s.act.id) && this.lastAct !== undefined && this.puppet && this.puppet.perform) this.puppet.perform(s.act.name);
      this.lastAct = s.act.id;
    } else if (!s.act && this.lastAct === undefined) this.lastAct = null;
    if (!first && s.reply && s.reply !== this.lastReply && s.reply_text) {
      this.lastReplyAt = Date.now(); if (this.puppet) this.puppet.replyMark = s.reply; this.decideSpeak(s);
    }
    this.lastReply = s.reply || "";
    this.noteOutcome(s);
    this.draw();
  },
  decideSpeak(s) {
    const mode = this.settings.speak;
    const mine = this.myJobs.delete(s.reply);
    if (this.quietHere() || this.haloOnly || mode === "never") return;
    // Play spontaneous speech like an ordinary reply.
    if (mode === "voice" && !mine && !s.own) return;
    if (mode === "always" && !mine && !s.own && document.visibilityState !== "visible") return;
    this.ears.paused = true;
    this.mouth.say(s.reply_text).catch(e => this.hint("Не сказала: " + e.message))
      .finally(() => { this.ears.paused = !!this.mouth.request; });
  },
  hint(text, ms = 6000) { this.hintText = text; this.hintUntil = Date.now() + ms; this.draw(); },

  /* Companion interactions */
  toggleQuick(on) {
    const box = this.root && this.root.querySelector(".ely-quick");
    if (!box) return;
    box.hidden = on === undefined ? !box.hidden : !on;
    const stage = this.root.querySelector(".ely-stage");
    stage.setAttribute("aria-expanded", String(!box.hidden));
    if (!box.hidden) box.querySelector("button").focus();
    else if (box.contains(document.activeElement)) stage.focus();
  },
  async quick(what) {
    this.toggleQuick(false);
    if (what === "@wave") { if (this.puppet && this.puppet.perform) this.puppet.perform("wave"); return; }
    try {
      if (typeof show === "function") await show("chat");
      const box = document.querySelector("#say");
      if (!box) return;
      if (what === "chat") { box.focus(); return; }
      box.value = what;
      if (typeof send === "function") await send();
    } catch (e) { this.hint("Не вышло: " + e.message); }
  },
  watchViews() {
    if (DESKTOP || typeof window.show !== "function" || window.show.__ely) return;
    const orig = window.show;
    const wrapped = async function (name) {
      const out = await orig.apply(this, arguments);
      try { Ely.onView(name); } catch (e) { /* Optional feedback must never interrupt the conversation. */ }
      return out;
    };
    wrapped.__ely = true;
    window.show = wrapped;
  },
  onView(name) {
    const say = VIEW_LINES[name];
    if (!say || !this.puppet || this.haloOnly) return;
    const st = (this.server && this.server.state) || "idle";
    if (st !== "idle" || (this.mouth && this.mouth.speaking)) return;
    this.seenViews = this.seenViews || {};
    const now = Date.now();
    if (now - (this.seenViews[name] || 0) < 15 * 60 * 1000) return;
    this.seenViews[name] = now;
    if (say[0] && this.puppet.perform) this.puppet.perform(say[0]);
    if (say[1]) this.hint(say[1], 5500);
  },
  /* React when a long turn finishes. */
  noteOutcome(s) {
    const busy = s.state === "thinking" || s.state === "working";
    if (busy && !this.busySince) this.busySince = Date.now();
    if (busy || !this.busySince) return;
    const long = Date.now() - this.busySince > 40000;
    this.busySince = 0;
    if (!this.puppet || !this.puppet.perform || this.haloOnly) return;
    if (s.emotion === "annoyed") { this.puppet.perform("no"); this.hint("Не вышло — подробности в ответе", 5000); }
    else if (long) this.puppet.perform("nod");
  },
  // GM scene in the Games tab (static/game.js)
  gmScene() {
    if (DESKTOP) return "";
    try {
      // view and G are globals from page.py and game.js.
      if (typeof view === "undefined" || view !== "games" || typeof G === "undefined" || !G.key) return "";
      return G.waiting ? "read" : "wait";
    } catch (e) { return ""; }
  },
  draw() {
    if (!this.root || !this.puppet) return;
    if ("gm" in this.puppet) this.puppet.gm = this.gmScene();
    let st = this.server.state || "idle";
    if (this.mouth && this.mouth.speaking) st = "speaking";
    if (this.local) st = this.local;
    else if (st === "idle" && this.ears && this.ears.mode === "always" && this.ears.stream) st = "listening";
    this.puppet.state = st === "hearing" ? "thinking" : st;
    this.ears.paused = this.mouth.speaking;
    let line = STATE_WORDS[st] || "";
    if (st === "working" && this.server.tool) line = "работает: " + this.server.tool;
    if (this.quietHere()) line = "Элиза на рабочем столе";
    if (Date.now() < this.hintUntil) line = this.hintText;
    const box = this.root.querySelector(".ely-status");
    if (box.textContent !== line) box.textContent = line;
    if (BODY && this.puppet.anchor) {   // Position the bubble above the head.
      const a = this.puppet.anchor();
      if (a) { box.style.left = Math.round(a[0]) + "px"; box.style.top = Math.round(a[1] - 8) + "px"; }
    }
    this.root.dataset.state = st;
    this.root.querySelector(".ely-mic").setAttribute("aria-pressed", String(this.local === "listening"));
  },

  /* Avatar controls in panel settings */
  async settingsCard(el) {
    if (!el) return;
    let s;
    try { s = await api("/api/avatar/settings"); } catch (e) { el.textContent = "Аватар: " + e.message; return; }
    const opt = (v, cur, label) => `<option value="${v}"${String(v) === String(cur) ? " selected" : ""}>${label}</option>`;
    el.innerHTML = `<div class="card ely-cfg"><h2>Элиза: аватар и голос</h2>
      <div class="ely-grid">
        <label>Аватар в панели<select data-k="avatar">${opt("true", s.avatar, "показывать")}${opt("false", s.avatar, "скрыть")}</select></label>
        <label>Микрофон<select data-k="voice_mode">${opt("off", s.voice_mode, "выключен")}${opt("button", s.voice_mode, "по кнопке (держать или Ctrl+Пробел)")}${opt("always", s.voice_mode, "слушать всегда")}</select></label>
        <label>Озвучивать ответы<select data-k="speak">${opt("never", s.speak, "никогда")}${opt("voice", s.speak, "на голосовые вопросы")}${opt("always", s.speak, "всегда")}</select></label>
        <label>Голос<select data-k="voice">${opt("", s.voice, "как в Telegram")}${(s.voices || []).map(v => opt(v.key, s.voice, v.title)).join("")}</select></label>
        <label>«Слушать всегда»<select data-k="wake">${opt("true", s.wake, "только «Элиза, …» и ответы ей")}${opt("false", s.wake, "всё подряд")}</select></label>
        <label>Чуткость микрофона<select data-k="sensitivity">${[1, 2, 3, 4, 5].map(n => opt(n, s.sensitivity, n === 1 ? "1 — только громко" : n === 5 ? "5 — ловит шёпот" : String(n))).join("")}</select></label>
        <label>Вид<select data-k="avatar_kind">${opt("3d", s.avatar_kind, "3D — модель")}${opt("2d", s.avatar_kind, "2D — портрет")}</select></label>
        <label>Качество 3D<select data-k="quality">${opt("high", s.quality, "высокое — свечение, плотная картинка")}${opt("low", s.quality, "экономное — меньше видеопамяти")}</select></label>
        <label>Размер<select data-k="size">${opt("s", s.size, "маленькая")}${opt("m", s.size, "средняя")}${opt("l", s.size, "большая")}</select></label>
        <label>На рабочем столе<select data-k="desktop">${opt("false", s.desktop, "нет")}${opt("true", s.desktop, "окно поверх всех окон")}</select></label>
      </div>
      <p class="sub">Распознавание: ${s.stt ? "готово" : "<b>не поднято</b>"} · синтез: ${s.tts ? "готов" : "<b>не поднят</b>"} · окно на столе: ${s.desktop_alive ? "открыто" : "закрыто"}.
        Когда окно на рабочем столе открыто, слушает и говорит оно, а панель молчит.</p></div>`;
    el.querySelectorAll("select").forEach(sel => sel.addEventListener("change", async () => {
      let v = sel.value;
      if (v === "true" || v === "false") v = v === "true";
      else if (sel.dataset.k === "sensitivity") v = Number(v);
      try {
        this.settings = await api("/api/avatar/settings", {[sel.dataset.k]: v});
        if (["avatar", "quality", "avatar_kind"].includes(sel.dataset.k)) location.reload();
        else { this.apply(); this.settingsCard(el); }
      } catch (e) { alert("Не сохранилось: " + e.message); }
    }));
  },
  renderSettingsOnly() { /* Keep settings available when the avatar is hidden. */ },
};
window.ElyAvatar = Ely;
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => Ely.boot());
else Ely.boot();
})();
