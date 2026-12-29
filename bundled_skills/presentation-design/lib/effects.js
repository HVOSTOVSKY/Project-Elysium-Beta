/* Interactive effects */
(() => {
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const rand = (a, b) => a + Math.random() * (b - a);

  /* Magnetic button */
  $$('[data-magnet]').forEach(el => {
    if (reduced) return;
    const force = +el.dataset.magnet || 16;
    el.style.transition = 'transform .25s cubic-bezier(.2,.7,.3,1)';
    el.addEventListener('pointermove', e => {
      const r = el.getBoundingClientRect();
      const dx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2);
      const dy = (e.clientY - (r.top + r.height / 2)) / (r.height / 2);
      el.style.transform = `translate(${dx * force}px, ${dy * force}px)`;
    });
    el.addEventListener('pointerleave', () => el.style.transform = '');
  });

  /* Character scramble */
  const script = document.documentElement.lang.toLowerCase().split('-')[0];
  const GLYPHS = (new Map([
    ['ru', 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ'],
    ['ja', 'アイウエオカキクケコサシスセソタチツテト'],
    ['zh', '日月星光山川云海天地风雨春夏秋冬'],
  ]).get(script) || 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') + '0123456789#$%&*';
  $$('[data-scramble]').forEach(el => {
    const final = el.textContent;
    if (reduced) return;
    let started = false;
    const io = new IntersectionObserver(es => {
      if (!es[0].isIntersecting || started) return;
      started = true; io.disconnect();
      let frame = 0;
      const total = final.length * 3 + 12;
      const tick = () => {
        // Lock characters in sequence
        const done = Math.floor(frame / 3);
        el.textContent = final.slice(0, done) +
          [...final.slice(done)].map(c =>
            c === ' ' ? ' ' : GLYPHS[Math.floor(Math.random() * GLYPHS.length)]
          ).join('');
        if (frame++ < total) requestAnimationFrame(tick);
        else el.textContent = final;
      };
      tick();
    }, { threshold: .5 });
    io.observe(el);
  });

  /* Counter with eased stopping */
  $$('[data-odometer]').forEach(el => {
    const target = parseFloat(el.dataset.odometer);
    const suffix = el.dataset.suffix || '';
    if (reduced) { el.textContent = target.toLocaleString('ru-RU') + suffix; return; }
    const io = new IntersectionObserver(es => {
      if (!es[0].isIntersecting) return;
      io.disconnect();
      const t0 = performance.now(), dur = +(el.dataset.dur || 1600);
      const step = now => {
        const p = Math.min(1, (now - t0) / dur);
        const v = target * (1 - Math.pow(1 - p, 4));
        // Use decimal commas for Russian labels
        el.textContent = (target % 1 ? v.toFixed(1).replace('.', ',')
          : Math.round(v).toLocaleString('ru-RU')) + suffix;
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    }, { threshold: .6 });
    io.observe(el);
  });

  /* Map scroll position to progress */
  const scrubbed = $$('[data-scrub]');
  if (scrubbed.length && !reduced) {
    let ticking = false;
    const update = () => {
      scrubbed.forEach(el => {
        const r = el.getBoundingClientRect();
        // Zero marks entry into the viewport
        const p = Math.min(1, Math.max(0,
          1 - (r.top + r.height) / (innerHeight + r.height)));
        const mode = el.dataset.scrub;
        if (mode === 'scale')  el.style.transform = `scale(${1 + p * .22})`;
        if (mode === 'rotate') el.style.transform = `rotate(${(p - .5) * 14}deg)`;
        if (mode === 'shift')  el.style.transform = `translateX(${(p - .5) * 120}px)`;
        if (mode === 'fade')   el.style.opacity = String(.25 + p * .75);
      });
      ticking = false;
    };
    addEventListener('scroll', () => {
      if (!ticking) { ticking = true; requestAnimationFrame(update); }
    }, { passive: true });
    update();
  }

  /* Canvas particles */
  $$('[data-particles]').forEach(cv => {
    if (reduced) return;
    const ctx = cv.getContext('2d');
    const count = +cv.dataset.particles || 60;
    const color = getComputedStyle(cv).color || '#7c6cff';
    let w, h, dots = [], mouse = { x: -999, y: -999 };

    const resize = () => {
      const dpr = Math.min(devicePixelRatio, 2);
      w = cv.clientWidth; h = cv.clientHeight;
      cv.width = w * dpr; cv.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    const seed = () => {
      dots = Array.from({ length: count }, () => ({
        x: rand(0, w), y: rand(0, h),
        vx: rand(-.22, .22), vy: rand(-.22, .22), r: rand(.8, 2.2)
      }));
    };
    resize(); seed();
    addEventListener('resize', () => { resize(); seed(); }, { passive: true });
    cv.addEventListener('pointermove', e => {
      const r = cv.getBoundingClientRect();
      mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
    });
    cv.addEventListener('pointerleave', () => mouse = { x: -999, y: -999 });

    const loop = () => {
      ctx.clearRect(0, 0, w, h);
      dots.forEach(d => {
        d.x += d.vx; d.y += d.vy;
        if (d.x < 0 || d.x > w) d.vx *= -1;
        if (d.y < 0 || d.y > h) d.vy *= -1;
        ctx.globalAlpha = .55;
        ctx.fillStyle = color;
        ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, Math.PI * 2); ctx.fill();
      });
      // Connect nearby particles only
      for (let i = 0; i < dots.length; i++) {
        for (let j = i + 1; j < dots.length; j++) {
          const dx = dots[i].x - dots[j].x, dy = dots[i].y - dots[j].y;
          const dist = Math.hypot(dx, dy);
          if (dist > 120) continue;
          ctx.globalAlpha = (1 - dist / 120) * .18;
          ctx.strokeStyle = color; ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(dots[i].x, dots[i].y); ctx.lineTo(dots[j].x, dots[j].y);
          ctx.stroke();
        }
        const md = Math.hypot(dots[i].x - mouse.x, dots[i].y - mouse.y);
        if (md < 160) {
          ctx.globalAlpha = (1 - md / 160) * .35;
          ctx.strokeStyle = color;
          ctx.beginPath();
          ctx.moveTo(dots[i].x, dots[i].y); ctx.lineTo(mouse.x, mouse.y);
          ctx.stroke();
        }
      }
      requestAnimationFrame(loop);
    };
    loop();
  });
})();
