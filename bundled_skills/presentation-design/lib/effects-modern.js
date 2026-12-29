/* Progressive browser enhancements */
(() => {
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* View transitions */
  $$('[data-transition]').forEach(btn => {
    btn.addEventListener('click', () => {
      const target = document.querySelector(btn.dataset.transition);
      if (!target) return;
      const apply = () => target.classList.toggle('open');
      // Apply the update immediately without transition support
      if (!document.startViewTransition || reduced) return apply();
      document.startViewTransition(apply);
    });
  });

  /* Smooth scrolling */
  const smooth = document.body.dataset.smooth;
  if (smooth && !reduced) {
    const ease = parseFloat(smooth) || .08;
    let target = scrollY, current = scrollY, running = false;
    addEventListener('wheel', e => {
      e.preventDefault();
      target = Math.max(0, Math.min(
        document.body.scrollHeight - innerHeight, target + e.deltaY));
      if (!running) { running = true; requestAnimationFrame(loop); }
    }, { passive: false });
    function loop(){
      current += (target - current) * ease;
      scrollTo(0, current);
      if (Math.abs(target - current) > .5) requestAnimationFrame(loop);
      else { running = false; current = target = scrollY; }
    }
  }

  /* Web Animations API */
  $$('[data-sequence]').forEach(box => {
    const kids = [...box.children];
    if (reduced) return;
    const io = new IntersectionObserver(es => {
      if (!es[0].isIntersecting) return;
      io.disconnect();
      kids.forEach((el, i) => {
        el.animate([
          { opacity: 0, transform: 'translateY(26px) scale(.96)' },
          { opacity: 1, transform: 'none' }
        ], {
          duration: 620, delay: i * 90, fill: 'both',
          easing: 'cubic-bezier(.2,.7,.3,1)'
        });
      });
    }, { threshold: .2 });
    io.observe(box);
  });

  /* Scroll tracking */
  if (CSS.supports('animation-timeline: scroll()') && !reduced) {
    $$('[data-scroll-anim]').forEach(el => {
      el.style.animationTimeline = 'view()';
      el.style.animationRange = 'entry 0% cover 40%';
    });
  } else {
    // Fallback to regular scroll events
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (!e.isIntersecting) return;
      e.target.classList.add('on'); io.unobserve(e.target);
    }), { threshold: .15 });
    $$('[data-scroll-anim]').forEach(el => { el.classList.add('rv'); io.observe(el); });
  }

  /* Custom cursor */
  if (document.body.hasAttribute('data-cursor') &&
      matchMedia('(pointer: fine)').matches && !reduced) {
    const dot = document.createElement('div');
    dot.style.cssText = `position:fixed;top:0;left:0;width:14px;height:14px;
      border-radius:50%;border:1px solid currentColor;pointer-events:none;
      z-index:9999;transform:translate(-50%,-50%);
      transition:width .2s,height .2s,opacity .2s;mix-blend-mode:difference`;
    document.body.appendChild(dot);
    let x = innerWidth / 2, y = innerHeight / 2, cx = x, cy = y;
    addEventListener('pointermove', e => { x = e.clientX; y = e.clientY; }, {passive:true});
    (function follow(){
      // Interpolate toward the pointer
      cx += (x - cx) * .18; cy += (y - cy) * .18;
      dot.style.translate = `${cx}px ${cy}px`;
      requestAnimationFrame(follow);
    })();
    document.addEventListener('pointerover', e => {
      const over = e.target.closest('a,button,[role="button"],input,summary');
      dot.style.width = dot.style.height = over ? '38px' : '14px';
    });
  }

  /* Copy and share */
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
  $$('[data-share]').forEach(btn => {
    if (!navigator.share) { btn.hidden = true; return; }
    btn.addEventListener('click', () => navigator.share({
      title: document.title, url: location.href
    }).catch(() => {}));
  });
})();
