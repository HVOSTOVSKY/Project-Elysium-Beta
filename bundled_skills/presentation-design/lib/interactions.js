/* Interactive controls */
(() => {
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* Scroll reveal */
  const io = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (!e.isIntersecting) return;
      e.target.classList.add('on');
      io.unobserve(e.target);
    });
  }, { threshold: .12, rootMargin: '0px 0px -8% 0px' });
  $$('.rv, .stagger, .split').forEach(el => io.observe(el));

  /* Letter reveal */
  $$('.split').forEach(el => {
    const walk = node => [...node.childNodes].map(n => {
      if (n.nodeType === 3) {
        return [...n.textContent].map(c =>
          `<span class="ch">${c === ' ' ? '&nbsp;' : c}</span>`).join('');
      }
      if (n.nodeType === 1) {
        const inner = walk(n);
        const tag = n.tagName.toLowerCase();
        const cls = n.className ? ` class="${n.className}"` : '';
        return `<${tag}${cls}>${inner}</${tag}>`;
      }
      return '';
    }).join('');
    el.innerHTML = walk(el);
    $$('.ch', el).forEach((c, i) => c.style.transitionDelay = `${i * 26}ms`);
  });

  /* Cursor glow reads --mx and --my */
  $$('.h-spot').forEach(el => {
    el.addEventListener('pointermove', e => {
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', `${e.clientX - r.left}px`);
      el.style.setProperty('--my', `${e.clientY - r.top}px`);
    });
  });

  /* Counters use data-count */
  $$('[data-count]').forEach(el => {
    const target = parseFloat(el.dataset.count);
    const suffix = el.dataset.suffix || '';
    const dur = +(el.dataset.dur || 1400);
    if (reduced) { el.textContent = target.toLocaleString('ru-RU') + suffix; return; }
    const obs = new IntersectionObserver(es => {
      if (!es[0].isIntersecting) return;
      obs.disconnect();
      const t0 = performance.now();
      const tick = now => {
        const p = Math.min(1, (now - t0) / dur);
        const eased = 1 - Math.pow(1 - p, 3);          // Ease out
        const value = target * eased;
        el.textContent = (target % 1 ? value.toFixed(1)
          : Math.round(value).toLocaleString('ru-RU')) + suffix;
        if (p < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }, { threshold: .5 });
    obs.observe(el);
  });

  /* Parallax */
  const par = $$('[data-parallax]');
  if (par.length && !reduced) {
    let ticking = false;
    addEventListener('scroll', () => {
      if (ticking) return;
      ticking = true;
      requestAnimationFrame(() => {
        const y = scrollY;
        par.forEach(el => {
          el.style.transform = `translate3d(0,${y * +el.dataset.parallax}px,0)`;
        });
        ticking = false;
      });
    }, { passive: true });
  }

  /* Tabs */
  $$('[data-tabs]').forEach(box => {
    const btns = $$('[data-tab]', box);
    const show = name => {
      btns.forEach(b => b.setAttribute('aria-selected', b.dataset.tab === name));
      $$(`[data-panel]`, box.parentElement || document)
        .forEach(p => p.hidden = p.dataset.panel !== name);
    };
    btns.forEach(b => b.addEventListener('click', () => show(b.dataset.tab)));
    if (btns[0]) show(btns[0].dataset.tab);
  });

  /* Arrow-key slide navigation */
  const slides = $$('.slide');
  if (slides.length) {
    let i = 0;
    const bar = document.querySelector('.slide-bar');
    const num = document.querySelector('.slide-num');
    const show = n => {
      i = Math.max(0, Math.min(slides.length - 1, n));
      slides.forEach((s, k) => s.classList.toggle('on', k === i));
      if (bar) bar.style.width = `${(i + 1) / slides.length * 100}%`;
      if (num) num.textContent = `${i + 1} / ${slides.length}`;
      location.hash = `s${i + 1}`;
    };
    addEventListener('keydown', e => {
      if (['ArrowRight', 'ArrowDown', ' ', 'PageDown'].includes(e.key)) { e.preventDefault(); show(i + 1); }
      if (['ArrowLeft', 'ArrowUp', 'PageUp'].includes(e.key)) { e.preventDefault(); show(i - 1); }
      if (e.key === 'Home') show(0);
      if (e.key === 'End') show(slides.length - 1);
    });
    addEventListener('click', e => {
      if (e.target.closest('a,button,input,textarea')) return;
      show(i + (e.clientX > innerWidth / 2 ? 1 : -1));
    });
    show(Math.max(0, (+location.hash.replace('#s', '') || 1) - 1));
  }

  /* Draw SVG paths */
  $$('path.draw, circle.draw, rect.draw').forEach(el => {
    const len = el.getTotalLength ? el.getTotalLength() : 300;
    el.style.strokeDasharray = len;
    el.style.strokeDashoffset = reduced ? 0 : len;
    const obs = new IntersectionObserver(es => {
      if (!es[0].isIntersecting) return;
      obs.disconnect();
      el.style.transition = `stroke-dashoffset ${+(el.dataset.dur || 1600)}ms var(--ease)`;
      el.style.strokeDashoffset = 0;
    }, { threshold: .3 });
    obs.observe(el);
  });

  /* Theme switch */
  $$('[data-theme-toggle]').forEach(btn => {
    btn.addEventListener('click', () => {
      const themes = (btn.dataset.themeToggle || 't-ink t-carbon').split(/\s+/);
      const now = themes.findIndex(t => document.body.classList.contains(t));
      document.body.classList.remove(...themes);
      document.body.classList.add(themes[(now + 1) % themes.length]);
    });
  });

  /* Copy code */
  $$('[data-copy]').forEach(btn => {
    const key = Symbol.for('elysium.presentation.copy');
    if (btn[key]) return;
    btn[key] = true;
    const lang = (btn.closest('[lang]')?.lang || 'en').toLowerCase().split('-')[0];
    const [copied, manual] = new Map([
      ['ru', ['Скопировано', 'Выделите и скопируйте']],
      ['ja', ['コピーしました', '選択してコピーしてください']],
      ['zh', ['已复制', '请选中并复制']],
    ]).get(lang) || ['Copied', 'Select and copy'];
    let timer, revision = 0, original;
    btn.addEventListener('click', async () => {
      const src = document.querySelector(btn.dataset.copy);
      if (!src) return;
      const current = ++revision;
      clearTimeout(timer);
      original ??= Array.from(btn.childNodes);
      let message = copied;
      try {
        await navigator.clipboard.writeText(src.textContent);
      } catch {
        message = manual;
      }
      if (current !== revision) return;
      btn.textContent = message;
      timer = setTimeout(() => {
        btn.replaceChildren(...original);
        original = null;
      }, 1800);
    });
  });
})();
