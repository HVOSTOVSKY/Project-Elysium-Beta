/* Additional effects */
(() => {
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const finePointer = matchMedia('(pointer: fine)').matches;
  const hasIO = 'IntersectionObserver' in window;
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const root = document.documentElement;

  // Mark the page only after JavaScript starts
  root.classList.add('fx-js');

  /* Trigger once on entry */
  const onceVisible = (el, fn) => {
    if (!hasIO) return fn();
    const io = new IntersectionObserver(es => {
      if (!es.some(e => e.isIntersecting)) return;
      io.disconnect(); fn();
    }, { rootMargin: '0px 0px -12% 0px' });
    io.observe(el);
  };

  /* Track visibility continuously */
  const watchVisible = (el, fn, margin = '120px') => {
    if (!hasIO) return fn(true);
    new IntersectionObserver(es => es.forEach(e => fn(e.isIntersecting)),
      { rootMargin: margin }).observe(el);
  };

  /* Keep a readable copy for assistive technology */
  const srCopy = text => {
    const s = document.createElement('span');
    s.className = 'fx-sr'; s.textContent = text; return s;
  };

  /* Pause the animation loop when hidden */
  const runLoop = (el, step) => {
    if (reduced) return;
    let visible = !hasIO, raf = 0, last = 0;
    const frame = now => {
      raf = 0;
      if (!visible || document.hidden) return;
      const dt = last ? Math.min(64, now - last) : 16; last = now;
      step(dt);
      raf = requestAnimationFrame(frame);
    };
    const kick = () => {
      if (raf || !visible || document.hidden) return;
      last = 0; raf = requestAnimationFrame(frame);
    };
    watchVisible(el, v => { visible = v; kick(); });
    document.addEventListener('visibilitychange', kick);
    kick();
  };

  /* Attach a background canvas to the marked host */
  const liveCanvas = (host, setup) => {
    let cv = host;
    if (host.tagName !== 'CANVAS') {
      cv = document.createElement('canvas');
      host.prepend(cv);
    }
    cv.classList.add('fx-canvas');
    cv.setAttribute('aria-hidden', 'true');
    const box = cv.parentElement;
    if (getComputedStyle(box).position === 'static') box.style.position = 'relative';
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    const st = { cv, ctx, w: 1, h: 1, t: 0,
      color: getComputedStyle(host).color || '#7c6cff' };
    const size = () => {
      const r = box.getBoundingClientRect();
      const dpr = Math.min(devicePixelRatio || 1, 2);
      st.w = Math.max(1, Math.round(r.width || innerWidth));
      st.h = Math.max(1, Math.round(r.height || innerHeight * .6));
      cv.width = Math.round(st.w * dpr); cv.height = Math.round(st.h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      st.color = getComputedStyle(host).color || st.color;
    };
    const api = setup(st, host);
    const rebuild = () => { size(); api.reset(); api.still(); };
    rebuild();
    // Resize with the container
    if ('ResizeObserver' in window) {
      let pending = 0, prev = st.w + 'x' + st.h;
      new ResizeObserver(() => {
        if (pending) return;
        pending = requestAnimationFrame(() => {
          pending = 0;
          const r = box.getBoundingClientRect();
          const key = Math.round(r.width) + 'x' + Math.round(r.height);
          if (key !== prev) { prev = key; rebuild(); }
        });
      }).observe(box);
    }
    runLoop(host, dt => api.draw(dt));
  };

  /* Smooth value noise */
  const hash = (x, y) => {
    const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
    return s - Math.floor(s);
  };
  const noise = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y);
    const xf = x - xi, yf = y - yi;
    const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
    const a = hash(xi, yi), b = hash(xi + 1, yi);
    const c = hash(xi, yi + 1), d = hash(xi + 1, yi + 1);
    return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
  };

  /* Letter and word reveals */
  $$('[data-split]').forEach(el => {
    if (reduced) return;
    const text = el.textContent.trim().replace(/\s+/g, ' ');
    if (!text) return;
    const words = el.dataset.split === 'words';
    const vis = document.createElement('span');
    vis.setAttribute('aria-hidden', 'true');
    let i = 0;
    text.split(' ').forEach((w, wi, all) => {
      // Keep each word together across line breaks
      const word = document.createElement('span');
      word.className = 'fx-w';
      (words ? [w] : [...w]).forEach(part => {
        const s = document.createElement('span');
        s.className = 'fx-sp'; s.textContent = part;
        s.style.setProperty('--i', i++);
        word.append(s);
      });
      vis.append(word);
      if (wi < all.length - 1) vis.append(' ');
    });
    el.textContent = '';
    el.append(srCopy(text), vis);
    el.classList.add('fx-split');
    onceVisible(el, () => el.classList.add('on'));
  });

  /* Marquee with repeated content */
  $$('[data-marquee]').forEach(box => {
    const speed = parseFloat(box.dataset.marquee) || 60;
    const track = document.createElement('div');
    const group = document.createElement('div');
    track.className = 'fx-mq-track'; group.className = 'fx-mq-group';
    group.append(...box.childNodes);
    track.append(group); box.append(track);
    box.classList.add('fx-marquee');
    if (reduced) { box.classList.add('fx-mq-static'); return; }
    const fill = () => {
      $$('.fx-mq-clone', track).forEach(n => n.remove());
      const gw = group.getBoundingClientRect().width;
      const bw = box.getBoundingClientRect().width;
      if (!gw) return;
      const copies = Math.ceil(bw / gw) + 1;
      for (let k = 0; k < copies; k++) {
        const c = group.cloneNode(true);
        c.classList.add('fx-mq-clone'); c.setAttribute('aria-hidden', 'true');
        // Remove cloned links from keyboard navigation
        $$('a,button,[tabindex]', c).forEach(n => n.setAttribute('tabindex', '-1'));
        track.append(c);
      }
      track.style.setProperty('--mq-w', gw + 'px');
      track.style.setProperty('--mq-dur', (gw / Math.abs(speed)).toFixed(2) + 's');
      track.style.animationDirection = speed < 0 ? 'reverse' : 'normal';
    };
    fill();
    if ('ResizeObserver' in window) {
      let w0 = box.clientWidth;
      new ResizeObserver(() => {
        if (box.clientWidth !== w0) { w0 = box.clientWidth; fill(); }
      }).observe(box);
    }
    if (document.fonts) document.fonts.ready.then(fill);
    watchVisible(box, v => box.classList.toggle('fx-paused', !v), '0px');
  });

  /* Reveal curtain */
  if (!reduced && CSS.supports('clip-path', 'inset(0 0 0 0)')) {
    $$('[data-clip-reveal]').forEach(el => {
      el.classList.add('fx-clip');
      onceVisible(el, () => el.classList.add('on'));
    });
  }

  /* Text cutout */
  $$('[data-text-mask]').forEach(el => {
    const v = el.dataset.textMask.trim();
    if (v) {
      el.style.setProperty('--mask-img',
        /^(url|linear-|radial-|conic-)/.test(v) ? v : `url("${v}")`);
      el.classList.add('fx-mask-img');
    }
    watchVisible(el, vis => el.classList.toggle('fx-paused', !vis), '0px');
  });

  /* Duotone image */
  const duoCache = new Map();
  let duoDefs = null;
  const probe = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const toRGB = c => {
    // Parse CSS colors with a single-pixel canvas
    probe.clearRect(0, 0, 1, 1);
    probe.fillStyle = '#000'; probe.fillStyle = c;
    probe.fillRect(0, 0, 1, 1);
    return [...probe.getImageData(0, 0, 1, 1).data].slice(0, 3).map(n => (n / 255).toFixed(3));
  };
  $$('.duotone').forEach(el => {
    if (!probe) return;
    const cs = getComputedStyle(el);
    const dark = cs.getPropertyValue('--duo-dark').trim() || '#1b1340';
    const light = cs.getPropertyValue('--duo-light').trim() || '#ffcf5c';
    const key = dark + '|' + light;
    if (!duoCache.has(key)) {
      const NS = 'http://www.w3.org/2000/svg';
      if (!duoDefs) {
        duoDefs = document.createElementNS(NS, 'svg');
        duoDefs.setAttribute('aria-hidden', 'true');
        duoDefs.setAttribute('width', '0'); duoDefs.setAttribute('height', '0');
        duoDefs.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';
        document.body.append(duoDefs);
      }
      const id = 'fx-duo-' + duoCache.size;
      const [d, l] = [toRGB(dark), toRGB(light)];
      const f = document.createElementNS(NS, 'filter');
      f.id = id; f.setAttribute('color-interpolation-filters', 'sRGB');
      // Compute luminance before mapping the two colors
      f.innerHTML =
        '<feColorMatrix type="matrix" values=".2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 0 0 0 1 0"/>' +
        '<feComponentTransfer>' +
        `<feFuncR type="table" tableValues="${d[0]} ${l[0]}"/>` +
        `<feFuncG type="table" tableValues="${d[1]} ${l[1]}"/>` +
        `<feFuncB type="table" tableValues="${d[2]} ${l[2]}"/>` +
        '</feComponentTransfer>';
      duoDefs.append(f);
      duoCache.set(key, id);
    }
    el.style.filter = `url(#${duoCache.get(key)})`;
  });

  /* Flow field */
  $$('[data-flowfield]').forEach(host => liveCanvas(host, st => {
    const want = +host.dataset.flowfield || 0;
    const SC = .0032;
    let ps = [];
    const angle = (x, y) =>
      noise(x * SC + st.t, y * SC - st.t * .6) * Math.PI * 4;
    const spawn = p => {
      p.x = Math.random() * st.w; p.y = Math.random() * st.h;
      p.life = 80 + Math.random() * 220; return p;
    };
    return {
      reset() {
        const n = want || Math.min(900, Math.round(st.w * st.h / 2400));
        ps = Array.from({ length: n }, () => spawn({}));
      },
      // Static frame for reduced motion
      still() {
        const { ctx } = st;
        ctx.clearRect(0, 0, st.w, st.h);
        ctx.strokeStyle = st.color; ctx.globalAlpha = .35; ctx.lineWidth = 1;
        ctx.beginPath();
        ps.forEach(p => {
          let { x, y } = p;
          ctx.moveTo(x, y);
          for (let k = 0; k < 26; k++) {
            const a = angle(x, y);
            x += Math.cos(a) * 3; y += Math.sin(a) * 3;
            ctx.lineTo(x, y);
          }
        });
        ctx.stroke(); ctx.globalAlpha = 1;
      },
      draw(dt) {
        const { ctx } = st;
        st.t += dt * .00004;
        // Fade earlier trails gradually
        ctx.globalCompositeOperation = 'destination-out';
        ctx.fillStyle = 'rgba(0,0,0,.035)';
        ctx.fillRect(0, 0, st.w, st.h);
        ctx.globalCompositeOperation = 'source-over';
        ctx.strokeStyle = st.color; ctx.globalAlpha = .8; ctx.lineWidth = 1.1;
        ctx.beginPath();
        const sp = dt / 16 * 1.7;
        for (const p of ps) {
          const a = angle(p.x, p.y);
          const nx = p.x + Math.cos(a) * sp, ny = p.y + Math.sin(a) * sp;
          ctx.moveTo(p.x, p.y); ctx.lineTo(nx, ny);
          p.x = nx; p.y = ny;
          if (--p.life < 0 || nx < 0 || ny < 0 || nx > st.w || ny > st.h) spawn(p);
        }
        ctx.stroke(); ctx.globalAlpha = 1;
      }
    };
  }));

  /* Topographic contours */
  $$('[data-topo]').forEach(host => liveCanvas(host, st => {
    const levels = clamp(+host.dataset.topo || 10, 3, 24);
    const CELL = 14;
    let cols = 0, rows = 0, f = null, acc = 0;
    const sample = () => {
      const t = st.t;
      for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
        const x = i * CELL, y = j * CELL;
        f[j * cols + i] = noise(x * .0042 + t, y * .0042) * .7 +
                          noise(x * .011 - t * 1.4, y * .011 + t * .5) * .3;
      }
    };
    const render = () => {
      const { ctx } = st;
      ctx.clearRect(0, 0, st.w, st.h);
      ctx.strokeStyle = st.color;
      for (let k = 1; k < levels; k++) {
        const iso = .15 + .7 * k / levels;
        // Emphasize every fourth contour
        const major = k % 4 === 0;
        ctx.lineWidth = major ? 1.4 : .8;
        ctx.globalAlpha = major ? .55 : .3;
        ctx.beginPath();
        for (let j = 0; j < rows - 1; j++) for (let i = 0; i < cols - 1; i++) {
          const a = f[j * cols + i], b = f[j * cols + i + 1];
          const c = f[(j + 1) * cols + i + 1], d = f[(j + 1) * cols + i];
          const idx = (a > iso) << 3 | (b > iso) << 2 | (c > iso) << 1 | (d > iso);
          if (idx === 0 || idx === 15) continue;
          const x = i * CELL, y = j * CELL;
          const T = [x + CELL * (iso - a) / (b - a), y];
          const R = [x + CELL, y + CELL * (iso - b) / (c - b)];
          const B = [x + CELL * (iso - d) / (c - d), y + CELL];
          const L = [x, y + CELL * (iso - a) / (d - a)];
          const seg = (p, q) => { ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); };
          switch (idx) {
            case 1: case 14: seg(L, B); break;
            case 2: case 13: seg(B, R); break;
            case 3: case 12: seg(L, R); break;
            case 4: case 11: seg(T, R); break;
            case 6: case 9: seg(T, B); break;
            case 7: case 8: seg(T, L); break;
            case 5: seg(T, L); seg(B, R); break;
            case 10: seg(T, R); seg(L, B); break;
          }
        }
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    };
    return {
      reset() {
        cols = Math.ceil(st.w / CELL) + 2; rows = Math.ceil(st.h / CELL) + 2;
        f = new Float32Array(cols * rows);
      },
      still() { sample(); render(); },
      draw(dt) {
        acc += dt;
        if (acc < 60) return;
        st.t += acc * .000035; acc = 0;
        sample(); render();
      }
    };
  }));

  /* Truchet tiles */
  $$('[data-truchet]').forEach(host => liveCanvas(host, st => {
    const S = clamp(+host.dataset.truchet || 40, 16, 160);
    let cols = 0, rows = 0, kind = null, spin = [], acc = 0;
    const tile = (i, j, rot = 0) => {
      const { ctx } = st;
      const x = i * S, y = j * S, h = S / 2;
      ctx.save();
      // Clip to the current cell during rotation
      ctx.beginPath(); ctx.rect(x, y, S, S); ctx.clip();
      ctx.clearRect(x, y, S, S);
      ctx.translate(x + h, y + h);
      ctx.rotate((kind[j * cols + i] ? Math.PI / 2 : 0) + rot);
      ctx.strokeStyle = st.color; ctx.globalAlpha = .5;
      ctx.lineWidth = Math.max(1.5, S / 14); ctx.lineCap = 'butt';
      ctx.beginPath(); ctx.arc(-h, -h, h, 0, Math.PI / 2); ctx.stroke();
      ctx.beginPath(); ctx.arc(h, h, h, Math.PI, Math.PI * 1.5); ctx.stroke();
      ctx.restore();
    };
    return {
      reset() {
        cols = Math.ceil(st.w / S); rows = Math.ceil(st.h / S);
        kind = Uint8Array.from({ length: cols * rows }, () => Math.random() < .5 ? 1 : 0);
        spin = [];
      },
      still() {
        st.ctx.clearRect(0, 0, st.w, st.h);
        for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) tile(i, j);
      },
      draw(dt) {
        acc += dt;
        if (acc > 140 && spin.length < 6) {
          acc = 0;
          spin.push({ i: Math.random() * cols | 0, j: Math.random() * rows | 0, p: 0 });
        }
        spin = spin.filter(s => {
          s.p = Math.min(1, s.p + dt / 520);
          const e = s.p < .5 ? 2 * s.p * s.p : 1 - Math.pow(-2 * s.p + 2, 2) / 2;
          if (s.p >= 1) {
            kind[s.j * cols + s.i] ^= 1; tile(s.i, s.j); return false;
          }
          tile(s.i, s.j, e * Math.PI / 2); return true;
        });
      }
    };
  }));

  /* Before and after */
  $$('[data-compare]').forEach(box => {
    const [before, after] = box.children;
    if (!before || !after) return;
    before.classList.add('fx-cmp-before'); after.classList.add('fx-cmp-after');
    box.classList.add('fx-compare');
    const value = parseFloat(box.dataset.compare);
    const start = clamp(Number.isFinite(value) ? value : 50, 0, 100);
    const range = document.createElement('input');
    range.type = 'range'; range.min = 0; range.max = 100; range.step = .5;
    range.value = start; range.className = 'fx-cmp-range';
    const lang = (box.closest('[lang]')?.lang || 'en').toLowerCase().split('-')[0];
    const label = new Map([
      ['ru', 'Сравнение до и после'], ['ja', '変更前と変更後を比較'], ['zh', '比较前后效果'],
    ]).get(lang) || 'Compare before and after';
    range.setAttribute('aria-label', box.dataset.label || label);
    const handle = document.createElement('span');
    handle.className = 'fx-cmp-handle'; handle.setAttribute('aria-hidden', 'true');
    box.append(handle, range);
    const set = () => box.style.setProperty('--pos', range.value + '%');
    range.addEventListener('input', set);
    set();
  });

  /* Pointer tilt */
  if (!reduced && finePointer) {
    $$('[data-tilt]').forEach(el => {
      const max = +el.dataset.tilt || 8;
      let raf = 0, px = .5, py = .5;
      el.classList.add('fx-tilt');
      const apply = () => {
        raf = 0;
        el.style.transform =
          `perspective(900px) rotateX(${(.5 - py) * max * 2}deg) rotateY(${(px - .5) * max * 2}deg)`;
        el.style.setProperty('--gx', (px * 100).toFixed(1) + '%');
        el.style.setProperty('--gy', (py * 100).toFixed(1) + '%');
      };
      el.addEventListener('pointermove', e => {
        const r = el.getBoundingClientRect();
        px = clamp((e.clientX - r.left) / r.width);
        py = clamp((e.clientY - r.top) / r.height);
        el.classList.add('fx-tilt-on');
        if (!raf) raf = requestAnimationFrame(apply);
      });
      el.addEventListener('pointerleave', () => {
        el.classList.remove('fx-tilt-on');
        el.style.transform = '';
      });
    });
  }

  /* Card stack */
  $$('[data-stack]').forEach(box => {
    const cards = [...box.children];
    box.classList.add('fx-stack');
    cards.forEach((c, i) => { c.classList.add('fx-stack-card'); c.style.setProperty('--i', i); });
    if (reduced || cards.length < 2) return;
    let near = false, raf = 0;
    const update = () => {
      raf = 0;
      for (let i = 0; i < cards.length - 1; i++) {
        const a = cards[i].getBoundingClientRect();
        const b = cards[i + 1].getBoundingClientRect();
        // Zero means the next card has not advanced yet
        const p = clamp(1 - (b.top - a.top) / Math.max(1, a.height));
        cards[i].style.setProperty('--cover', p.toFixed(3));
      }
    };
    watchVisible(box, v => { near = v; if (v) update(); }, '200px');
    addEventListener('scroll', () => {
      if (near && !raf) raf = requestAnimationFrame(update);
    }, { passive: true });
  });

  /* Horizontal scrolling */
  $$('[data-hscroll]').forEach(sec => {
    const track = sec.querySelector('.fx-track') || sec.firstElementChild;
    if (!track) return;
    track.classList.add('fx-track');
    if (reduced) { sec.classList.add('fx-hs-native'); return; }
    const pin = document.createElement('div');
    pin.className = 'fx-hs-pin';
    track.before(pin); pin.append(track);
    sec.classList.add('fx-hs');
    let dist = 0, near = false, raf = 0;
    const measure = () => {
      dist = Math.max(0, track.scrollWidth - pin.clientWidth);
      sec.style.height = (pin.offsetHeight + dist) + 'px';
      update();
    };
    const update = () => {
      raf = 0;
      const p = dist ? clamp(-sec.getBoundingClientRect().top / dist) : 0;
      track.style.transform = `translate3d(${(-p * dist).toFixed(1)}px,0,0)`;
    };
    measure();
    addEventListener('resize', measure, { passive: true });
    if (document.fonts) document.fonts.ready.then(measure);
    watchVisible(sec, v => { near = v; if (v) update(); }, '100px');
    addEventListener('scroll', () => {
      if (near && !raf) raf = requestAnimationFrame(update);
    }, { passive: true });
  });

  /* Typewriter */
  $$('[data-typewriter]').forEach(el => {
    if (reduced) return;
    const full = el.textContent.trim().replace(/\s+/g, ' ');
    if (!full) return;
    const speed = +el.dataset.typewriter || 40;
    const shown = document.createElement('span');
    const caret = document.createElement('span');
    const rest = document.createElement('span');
    caret.className = 'fx-caret'; rest.className = 'fx-tw-rest';
    const vis = document.createElement('span');
    vis.setAttribute('aria-hidden', 'true');
    vis.append(shown, caret, rest);
    rest.textContent = full;
    el.textContent = ''; el.append(srCopy(full), vis);
    el.classList.add('fx-typewriter');
    onceVisible(el, () => {
      let i = 0;
      const tick = () => {
        i++;
        shown.textContent = full.slice(0, i); rest.textContent = full.slice(i);
        if (i >= full.length) { el.classList.add('fx-tw-done'); return; }
        // Pause after punctuation
        const ch = full[i - 1];
        const extra = /[.,!?:;—]/.test(ch) ? speed * 6 : 0;
        setTimeout(tick, speed * (.6 + Math.random() * .8) + extra);
      };
      setTimeout(tick, 250);
    });
  });

  /* Hand-drawn underline */
  const NS = 'http://www.w3.org/2000/svg';
  const UD = {
    line: ['0 0 200 20', 'M3 13 C 38 6, 74 5, 110 9 S 172 15, 197 7'],
    circle: ['0 0 200 80', 'M114 7 C 58 2, 8 14, 6 40 C 4 66, 70 76, 118 73 C 168 70, 196 56, 194 36 C 192 16, 150 4, 92 10']
  };
  $$('[data-underline-draw]').forEach(el => {
    const kind = el.dataset.underlineDraw === 'circle' ? 'circle' : 'line';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', UD[kind][0]);
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('fx-ud-svg', 'fx-ud-' + kind);
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', UD[kind][1]);
    // Normalize path length
    path.setAttribute('pathLength', '1');
    path.setAttribute('vector-effect', 'non-scaling-stroke');
    svg.append(path);
    el.append(svg);
    el.classList.add('fx-ud');
    if (reduced) el.classList.add('on');
    else onceVisible(el, () => setTimeout(() => el.classList.add('on'), 200));
  });

  /* Liquid shape */
  $$('[data-blob]').forEach(el => {
    const N = clamp(+el.dataset.blob || 7, 4, 12);
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 200 200');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('fx-blob-svg');
    const path = document.createElementNS(NS, 'path');
    svg.append(path); el.prepend(svg);
    el.classList.add('fx-blob');
    const seed = Math.random() * 100;
    let t = 0;
    const shape = () => {
      const pts = [];
      for (let k = 0; k < N; k++) {
        const a = k / N * Math.PI * 2;
        const r = 62 + 30 * noise(seed + k * 1.7, t);
        pts.push([100 + Math.cos(a) * r, 100 + Math.sin(a) * r]);
      }
      let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
      for (let k = 0; k < N; k++) {
        const p0 = pts[(k - 1 + N) % N], p1 = pts[k];
        const p2 = pts[(k + 1) % N], p3 = pts[(k + 2) % N];
        const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
        const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
        d += ` C${c1[0].toFixed(1)} ${c1[1].toFixed(1)} ${c2[0].toFixed(1)} ${c2[1].toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
      }
      path.setAttribute('d', d + 'Z');
    };
    shape();
    runLoop(el, dt => { t += dt * .00035; shape(); });
  });

  /* Percentage ring */
  $$('[data-ring]').forEach(el => {
    const v = clamp(parseFloat(el.dataset.ring) || 0, 0, 100);
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', '0 0 100 100');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('fx-ring-svg');
    svg.innerHTML = '<circle class="fx-ring-bg" cx="50" cy="50" r="44" pathLength="100"/>' +
                    '<circle class="fx-ring-fg" cx="50" cy="50" r="44" pathLength="100"/>';
    const num = document.createElement('b');
    num.className = 'fx-ring-num';
    const fig = document.createElement('div');
    fig.className = 'fx-ring-fig';
    fig.append(svg, num);
    el.prepend(fig);
    el.classList.add('fx-ring');
    el.setAttribute('role', 'img');
    el.setAttribute('aria-label', `${v}% — ${el.textContent.trim()}`);
    el.style.setProperty('--val', v);
    const done = () => { el.classList.add('on'); num.textContent = Math.round(v) + '%'; };
    if (reduced) return done();
    num.textContent = '0%';
    onceVisible(el, () => {
      el.classList.add('on');
      const t0 = performance.now(), dur = 1400;
      const step = now => {
        const p = Math.min(1, (now - t0) / dur);
        num.textContent = Math.round(v * (1 - Math.pow(1 - p, 3))) + '%';
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  });

  /* Spotlight */
  $$('[data-spotlight]').forEach(el => {
    const r = +el.dataset.spotlight || 140;
    el.style.setProperty('--r', r + 'px');
    el.classList.add('fx-spotlight');
    if (!CSS.supports('mask-image', 'none') && !CSS.supports('-webkit-mask-image', 'none')) return;
    let tx = 0, ty = 0, x = 0, y = 0, raf = 0;
    const follow = () => {
      // Smooth pointer tracking with a short delay
      x += (tx - x) * (reduced ? 1 : .2); y += (ty - y) * (reduced ? 1 : .2);
      el.style.setProperty('--x', x.toFixed(1) + 'px');
      el.style.setProperty('--y', y.toFixed(1) + 'px');
      raf = Math.abs(tx - x) + Math.abs(ty - y) > .5 ? requestAnimationFrame(follow) : 0;
    };
    el.addEventListener('pointerenter', e => {
      const b = el.getBoundingClientRect();
      x = tx = e.clientX - b.left; y = ty = e.clientY - b.top;
    });
    el.addEventListener('pointermove', e => {
      const b = el.getBoundingClientRect();
      tx = e.clientX - b.left; ty = e.clientY - b.top;
      if (!raf) raf = requestAnimationFrame(follow);
    });
  });

  /* Reading progress */
  $$('[data-scroll-progress]').forEach(bar => {
    bar.classList.add('fx-progress');
    bar.setAttribute('aria-hidden', 'true');
    const sel = bar.dataset.scrollProgress;
    const target = sel ? document.querySelector(sel) : null;
    if (!target && CSS.supports('animation-timeline: scroll()')) {
      bar.classList.add('fx-progress-css'); return;
    }
    let raf = 0;
    const update = () => {
      raf = 0;
      let p;
      if (target) {
        const r = target.getBoundingClientRect();
        p = clamp(-r.top / Math.max(1, r.height - innerHeight));
      } else {
        p = clamp(scrollY / Math.max(1, root.scrollHeight - innerHeight));
      }
      bar.style.transform = `scaleX(${p.toFixed(4)})`;
    };
    addEventListener('scroll', () => { if (!raf) raf = requestAnimationFrame(update); }, { passive: true });
    addEventListener('resize', update, { passive: true });
    update();
  });

  /* Scroll-driven motion */
  if (!reduced && !CSS.supports('animation-timeline: view()')) {
    $$('[data-kinetic-scroll]').forEach(el => {
      el.classList.add('fx-k-io');
      onceVisible(el, () => el.classList.add('on'));
    });
  }

  /* Grain is implemented entirely in CSS */
})();
