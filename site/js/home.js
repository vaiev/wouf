/* The home page: the dot field behind the hero, the run that plays when it is seen, words that light up as
   they are read down, sections that rise in. Everything stands still with reduced motion or without this script. */
(() => {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

  // sections rise in once; the sheet hides them only when this script runs
  const rise = [...document.querySelectorAll('[data-rise]')];
  if (!still && 'IntersectionObserver' in window) {
    document.documentElement.setAttribute('data-rise-on', '');
    const seen = new IntersectionObserver(entries => entries.forEach(e => {
      if (e.isIntersecting) { e.target.setAttribute('data-in', ''); seen.unobserve(e.target); }
    }), { rootMargin: '0px 0px -10% 0px' });
    rise.forEach(n => seen.observe(n));
  }

  // the statement: each word lights up as the block crosses the middle of the window
  const say = document.querySelector('[data-words]');
  if (say && !still) {
    const words = [];
    const walker = document.createTreeWalker(say, NodeFilter.SHOW_TEXT);
    const texts = [];
    while (walker.nextNode()) texts.push(walker.currentNode);
    texts.forEach(node => {
      const frag = document.createDocumentFragment();
      node.textContent.split(/(\s+)/).forEach(part => {
        if (!part.trim()) { if (part) frag.append(part); return; }
        const span = document.createElement('span');
        span.className = 'w';
        span.textContent = part;
        words.push(span);
        frag.append(span);
      });
      node.replaceWith(frag);
    });
    let queued = false;
    const light = () => {
      queued = false;
      const box = say.getBoundingClientRect();
      const done = (innerHeight * 0.82 - box.top) / (box.height + innerHeight * 0.36);
      const upTo = Math.round(Math.max(0, Math.min(1, done)) * words.length);
      words.forEach((w, i) => w.toggleAttribute('data-lit', i < upTo));
    };
    const ask = () => { if (!queued) { queued = true; requestAnimationFrame(light); } };
    addEventListener('scroll', ask, { passive: true });
    addEventListener('resize', ask);
    light();
  }

  // the run: its lines come one after another, then it rests; a press plays it again
  const run = document.querySelector('[data-run]');
  if (run) {
    const steps = [...run.querySelectorAll('[data-step]')];
    let timers = [];
    const play = () => {
      timers.forEach(clearTimeout); timers = [];
      run.setAttribute('data-play', '');
      steps.forEach(s => s.removeAttribute('data-on'));
      steps.forEach((s, i) => timers.push(setTimeout(() => s.setAttribute('data-on', ''), 500 + i * 620)));
    };
    const again = run.querySelector('[data-run-again]');
    if (!still) {
      // it starts when it is seen, not while it is still below the fold
      if ('IntersectionObserver' in window) {
        const first = new IntersectionObserver(es => { if (es[0].isIntersecting) { first.disconnect(); play(); } }, { threshold: 0.35 });
        first.observe(run);
      } else play();
      if (again) { again.hidden = false; again.addEventListener('click', play); }
    }
  }

  // the dot field
  const canvas = document.querySelector('.lp-grid canvas');
  if (canvas && canvas.getContext) {
    const ctx = canvas.getContext('2d');
    const GAP = 26;
    let w = 0, h = 0, px = -9999, py = -9999, visible = true, t0 = performance.now(), quiet = [];
    const fit = () => {
      const r = canvas.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2);
      w = r.width; h = r.height; canvas.width = w * d; canvas.height = h * d; ctx.setTransform(d, 0, 0, d, 0, 0);
      // the dots stay faint behind the words, so the words stay easy to read
      quiet = [...document.querySelectorAll('.lp-copy, .lp-factlist, .lp-note')].map(n => {
        const b = n.getBoundingClientRect();
        return [b.left - r.left - 14, b.top - r.top - 14, b.right - r.left + 14, b.bottom - r.top + 14];
      });
    };
    const draw = now => {
      const t = (now - t0) / 1000;
      ctx.clearRect(0, 0, w, h);
      for (let y = GAP / 2; y < h; y += GAP) {
        for (let x = GAP / 2; x < w; x += GAP) {
          // two waves crossing, and a glow that follows the pointer
          const wave = Math.sin(x * 0.011 + t * 0.9) * Math.cos(y * 0.014 - t * 0.65) + Math.sin((x + y) * 0.006 - t * 0.5);
          const near = Math.max(0, 1 - Math.hypot(x - px, y - py) / 190);
          // a ring that widens from the middle of the field every few seconds
          const ring = Math.max(0, 1 - Math.abs(Math.hypot(x - w * 0.5, y - h * 0.45) - ((t % 7) / 7) * Math.max(w, h) * 0.9) / 70) * (1 - (t % 7) / 7) * Math.min(1, (t % 7) * 1.2);
          const calm = quiet.some(q => x > q[0] && x < q[2] && y > q[1] && y < q[3]) ? 0.3 : 1;
          const a = (Math.max(0, wave) * 0.42 + near * 0.7 + ring * 0.5 + 0.1) * calm;
          const hue = 268 - 70 * Math.max(0, Math.sin(x * 0.004 + y * 0.003 + t * 0.2));
          ctx.fillStyle = `oklch(0.78 0.13 ${hue} / ${Math.min(0.9, a)})`;
          const r = 1 + Math.max(0, wave) * 0.8 + near * 1.3 + ring * 0.9;
          ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fill();
        }
      }
    };
    let last = 0, running = false;
    const loop = now => {
      if (!visible) { running = false; return; }  // off screen the loop rests; seeing the field again restarts it
      if (now - last > 33) { last = now; draw(now); }
      requestAnimationFrame(loop);
    };
    const STILL_AT = t0 + 4000;  // the one frame shown with reduced motion
    fit(); draw(still ? STILL_AT : t0);
    const refit = () => { fit(); draw(still ? STILL_AT : performance.now()); };
    addEventListener('resize', refit);
    // the hero grows once fonts and the run have settled: measure again whenever its size changes
    if ('ResizeObserver' in window) new ResizeObserver(refit).observe(canvas.parentElement);
    if (!still) {
      const away = () => { px = py = -9999; };
      addEventListener('pointermove', e => {
        if (e.pointerType === 'touch') return;
        const r = canvas.getBoundingClientRect(); px = e.clientX - r.left; py = e.clientY - r.top;
      }, { passive: true });
      document.documentElement.addEventListener('pointerleave', away);
      if ('IntersectionObserver' in window) new IntersectionObserver(es => {
        const was = visible; visible = es[0].isIntersecting;
        if (visible && !was && !running) { running = true; requestAnimationFrame(loop); }
      }).observe(canvas);
      running = true; requestAnimationFrame(loop);
    }
  }
})();
