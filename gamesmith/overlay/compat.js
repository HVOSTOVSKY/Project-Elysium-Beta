/* GameSmith compatibility fixes for Windows games on Linux. Always included, independently of the cheat menu. */
(function () {
  'use strict';
  if (window.__GS_COMPAT__) return;
  const C = { caseFixed: 0, caseMissed: 0, errors: [], failed: [] };
  window.__GS_COMPAT__ = C;

  window.addEventListener('error', function (e) {
    if (C.errors.length > 5) return;
    C.errors.push({
      message: String(e.message || ''),
      file: String(e.filename || '').split('/').pop(),
      line: e.lineno || 0,
      stack: (e.error && e.error.stack) ? String(e.error.stack).slice(0, 1200) : '',
    });
  }, true);

  window.addEventListener('unhandledrejection', function (e) {
    if (C.errors.length > 5) return;
    C.errors.push({ message: 'необработанный отказ: ' + String(e.reason).slice(0, 200) });
  });

  C.console = [];
  ['error', 'warn'].forEach(function (lvl) {
    const orig = console[lvl];
    console[lvl] = function () {
      if (C.console.length < 80) {
        C.console.push(lvl + ': ' + Array.prototype.map.call(arguments, function (a) {
          try { return typeof a === 'string' ? a : (a && a.message) || JSON.stringify(a); }
          catch (e) { return String(a); }
        }).join(' ').slice(0, 240));
      }
      return orig.apply(console, arguments);
    };
  });


  const CaseFix = (function () {
    let fs, path, base = null;
    const dirCache = new Map();

    try {
      fs = require('fs');
      path = require('path');
      const main = (process.mainModule && process.mainModule.filename) || '';
      let b = main ? path.dirname(main) : '';
      if (b && !fs.existsSync(path.join(b, 'img')) && fs.existsSync(path.join(b, 'www', 'img'))) {
        b = path.join(b, 'www');
      }
      base = b && fs.existsSync(path.join(b, 'img')) ? b : null;
    } catch (e) {
      base = null;
    }

    function listing(dir) {
      if (dirCache.has(dir)) return dirCache.get(dir);
      let map = null;
      try {
        map = {};
        for (const n of fs.readdirSync(dir)) map[n.toLowerCase()] = n;
      } catch (e) { map = null; }
      dirCache.set(dir, map);
      return map;
    }

    function fix(rel) {
      if (!base || !rel || /^(https?:|data:|blob:|chrome-extension:)/.test(String(rel))) return null;
      let clean;
      try {
        clean = decodeURIComponent(String(rel).split('?')[0].split('#')[0]).replace(/^\.?\//, '');
      } catch (e) { return null; }
      if (!clean || clean.startsWith('..')) return null;
      try {
        if (fs.existsSync(path.join(base, clean))) return null;
      } catch (e) { return null; }
      let cur = base; const out = [];
      for (const part of clean.split('/')) {
        const map = listing(cur);
        if (!map) return null;
        const real = map[part.toLowerCase()];
        if (real === undefined) { C.caseMissed++; return null; }
        out.push(real);
        cur = path.join(cur, real);
      }
      C.caseFixed++;
      return out.join('/');
    }
    return { fix, active: () => !!base };
  })();
  C.caseFix = CaseFix;


  (function (open) {
    XMLHttpRequest.prototype.open = function (m, url) {
      const better = CaseFix.fix(url);
      if (better) arguments[1] = better;
      const shown = String(url).slice(-80);
      this.addEventListener('load', function () {
        if (this.status >= 400 && C.failed.length < 40) C.failed.push(shown + ' → ' + this.status);
      });
      this.addEventListener('error', function () {
        if (C.failed.length < 40) C.failed.push(shown + ' → сбой');
      });
      return open.apply(this, arguments);
    };
  })(XMLHttpRequest.prototype.open);

  (function () {
    const d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'src');
    if (!d || !d.set) return;
    Object.defineProperty(HTMLImageElement.prototype, 'src', {
      configurable: true, enumerable: d.enumerable, get: d.get,
      set: function (v) { return d.set.call(this, CaseFix.fix(v) || v); },
    });
  })();

  if (typeof fetch === 'function') {
    const orig = fetch;
    window.fetch = function (input, init) {
      if (typeof input === 'string') input = CaseFix.fix(input) || input;
      return orig.call(this, input, init);
    };
  }


  const Cursor = (function () {
    const st = { mode: 'off', dx: 0, dy: 0, x: 0, y: 0, el: null, raw: { x: 0, y: 0 } };
    try {
      const s = JSON.parse(localStorage.getItem('gamesmith.cursor') || '{}');
      if (s.mode) st.mode = s.mode;
      st.dx = s.dx || 0;
      st.dy = s.dy || 0;
    } catch (e) { /* Empty */ }

    const save = () => {
      try {
        localStorage.setItem('gamesmith.cursor',
          JSON.stringify({ mode: st.mode, dx: st.dx, dy: st.dy }));
      } catch (e) { /* Empty */ }
    };

    function ensureEl() {
      if (st.el) return st.el;
      const d = document.createElement('div');
      d.id = 'gs-cursor';
      d.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;pointer-events:none;'
        + 'z-index:2147483646;display:none';
      d.innerHTML = '<svg width="26" height="30" viewBox="0 0 26 30" '
        + 'style="position:absolute;left:-2px;top:-2px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.8))">'
        + '<path d="M3 2 L3 22 L8.5 17 L12 25.5 L16 24 L12.5 15.5 L20 15.5 Z" '
        + 'fill="#ffffff" stroke="#111111" stroke-width="1.6" stroke-linejoin="round"/></svg>';
      document.body.appendChild(d);
      st.el = d;
      return d;
    }

    function place() {
      if (st.mode !== 'draw') return;
      const d = ensureEl();
      d.style.display = 'block';
      d.style.transform = `translate(${st.x}px, ${st.y}px)`;
    }

    document.addEventListener('mousemove', function (e) {
      st.raw.x = e.clientX;
      st.raw.y = e.clientY;
      st.x = e.clientX + st.dx;
      st.y = e.clientY + st.dy;
      place();
    }, true);

    function apply() {
      const hide = st.mode === 'draw';
      document.documentElement.style.cursor = hide ? 'none' : '';
      if (document.body) document.body.style.cursor = hide ? 'none' : '';
      const cv = document.querySelector('canvas');
      if (cv) cv.style.cursor = hide ? 'none' : '';
      if (st.el) st.el.style.display = hide ? 'block' : 'none';
      if (hide) place();
    }

    function patchEngine() {
      if (typeof Graphics === 'undefined' || Graphics.__gsCursor) return;
      const px = Graphics.pageToCanvasX, py = Graphics.pageToCanvasY;
      if (typeof px !== 'function' || typeof py !== 'function') return;
      Graphics.pageToCanvasX = function (x) { return px.call(this, x + st.dx); };
      Graphics.pageToCanvasY = function (y) { return py.call(this, y + st.dy); };
      Graphics.__gsCursor = true;
    }

    function setMode(m) { st.mode = m; save(); apply(); }
    function setOffset(dx, dy) { st.dx = dx | 0; st.dy = dy | 0; save(); }

    const ready = () => {
      apply();
      patchEngine();
      setTimeout(patchEngine, 1500);
      setTimeout(patchEngine, 5000);
    };
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', ready);
    } else {
      ready();
    }

    return { state: st, setMode, setOffset, apply, patchEngine };
  })();
  C.cursor = Cursor;

  C.report = () => ({
    'починка регистра': { работает: CaseFix.active(), исправлено: C.caseFixed, ненайдено: C.caseMissed },
    'неудачные загрузки': C.failed.length,
    'ошибки': C.errors.map((e) => e.message + (e.file ? ' (' + e.file + ':' + e.line + ')' : '')),
    'курсор': { режим: Cursor.state.mode, сдвиг: Cursor.state.dx + ',' + Cursor.state.dy },
  });
})();
