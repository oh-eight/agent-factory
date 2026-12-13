// Plays the <section class="scene"> elements of a release page as one GSAP
// timeline, with chapters, keyboard control and a read-as-a-page mode.
//
//   Film.run([{ build(tl, q, el) {...}, hold: 2 }, ...])
//
// build() adds the scene's own tweens to tl (a timeline that starts when the
// scene is on screen); q(sel) selects inside the scene. Reduced motion, or
// ?read in the URL, opens the page in read mode with every scene at its end.
(function () {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  const H = {
    // Typewriter: reveals el's text one character at a time.
    type(tl, el, text, cps = 38, at) {
      const o = { n: 0 };
      tl.set(el, { textContent: '' }, at);
      return tl.to(o, { n: text.length, duration: text.length / cps, ease: 'none',
        onUpdate: () => { el.textContent = text.slice(0, Math.round(o.n)); } }, at === undefined ? '>' : at);
    },
    // Counts el up (or down) from `from` to `to`, formatted by fmt.
    count(tl, el, from, to, fmt, dur = 1.4, at) {
      const o = { v: from };
      return tl.to(o, { v: to, duration: dur, ease: 'power2.out',
        onStart: () => { el.textContent = fmt(from); },
        onUpdate: () => { el.textContent = fmt(o.v); },
        onComplete: () => { el.textContent = fmt(to); } }, at);
    },
    // Splits el's words into spans and returns them, for staggered reveals.
    words(el) {
      const parts = el.textContent.split(/(\s+)/);
      el.textContent = '';
      return parts.map((w) => {
        if (/^\s+$/.test(w)) { el.append(w); return null; }
        const s = document.createElement('span'); s.textContent = w; s.style.display = 'inline-block'; el.append(s); return s;
      }).filter(Boolean);
    },
  };

  function run(defs) {
    const film = document.querySelector('.film');
    const scenes = [...film.querySelectorAll('.scene')];
    const qs = new URLSearchParams(location.search);
    const read = qs.has('read') || (reduced && !qs.has('play'));
    const reel = buildReel(scenes, read);

    const children = scenes.map((el, i) => {
      const tl = gsap.timeline();
      const q = (s) => el.querySelectorAll(s);
      (defs[i] && defs[i].build || (() => {}))(tl, q, el, H);
      return tl;
    });

    if (read) {
      film.classList.add('read');
      document.body.classList.add('reading');
      children.forEach((tl) => tl.progress(1, false).pause());
      return;
    }

    const master = gsap.timeline({ paused: true, onUpdate: tick, onComplete: () => setPlaying(false) });
    const starts = [];
    scenes.forEach((el, i) => {
      starts.push(master.duration());
      master.addLabel('s' + i);
      master.set(el, { visibility: 'visible' });
      master.to(el, { opacity: 1, duration: 0.6, ease: 'power1.out' });
      master.add(children[i], '<');
      master.to({}, { duration: (defs[i] && defs[i].hold) ?? 2.2 });
      if (i < scenes.length - 1) master.to(el, { opacity: 0, duration: 0.5, ease: 'power1.in' }).set(el, { visibility: 'hidden' });
    });
    starts.push(master.duration());

    function tick() {
      const t = master.time();
      reel.chapters.forEach((b, i) => {
        const p = Math.min(1, Math.max(0, (t - starts[i]) / (starts[i + 1] - starts[i])));
        b.style.setProperty('--p', p);
        b.classList.toggle('now', t >= starts[i] && t < starts[i + 1]);
      });
      reel.time.textContent = fmt(t) + ' / ' + fmt(master.duration());
      if (window.onFilmScene) {
        const i = starts.findIndex((s, k) => t >= s && t < starts[k + 1]);
        if (i !== tick.last) { tick.last = i; window.onFilmScene(i); }
      }
    }
    function fmt(s) { s = Math.floor(s); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }
    function setPlaying(on) {
      reel.play.textContent = on ? 'Pause' : (master.progress() >= 1 ? 'Replay' : 'Play');
      reel.play.setAttribute('aria-pressed', on);
    }
    function play() { if (master.progress() >= 1) master.restart(); else master.play(); setPlaying(true); }
    function pause() { master.pause(); setPlaying(false); }
    function current() { const t = master.time(); return Math.max(0, starts.findIndex((s, k) => t >= s && t < starts[k + 1])); }
    function go(i) {
      i = Math.max(0, Math.min(scenes.length - 1, i));
      // Seek to just after the scene's fade-in so it shows fully built from its start.
      master.seek(starts[i] + 0.001, false);
      scenes.forEach((el, k) => { if (k !== i) gsap.set(el, { opacity: 0, visibility: 'hidden' }); });
      play();
    }
    reel.play.onclick = () => (master.isActive() ? pause() : play());
    reel.prev.onclick = () => go(current() - 1);
    reel.next.onclick = () => go(current() + 1);
    reel.chapters.forEach((b, i) => { b.onclick = () => go(i); });
    addEventListener('keydown', (e) => {
      if (e.target.closest('input, textarea')) return;
      if (e.key === ' ' || e.key === 'k') { e.preventDefault(); reel.play.click(); }
      if (e.key === 'ArrowRight') go(current() + 1);
      if (e.key === 'ArrowLeft') go(current() - 1);
    });
    let resume = false;
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && master.isActive()) { resume = true; pause(); }
      else if (!document.hidden && resume) { resume = false; play(); }
    });
    window.Film.master = master; window.Film.starts = starts;
    tick();
    setTimeout(play, 400);
  }

  function buildReel(scenes, read) {
    const nav = document.createElement('nav');
    nav.className = 'reel'; nav.setAttribute('aria-label', 'Film controls');
    nav.innerHTML = `<div class="btns">
        <button type="button" data-act="prev" aria-label="Previous scene">‹</button>
        <button type="button" data-act="play" aria-pressed="false">Play</button>
        <button type="button" data-act="next" aria-label="Next scene">›</button>
      </div>
      <div class="chapters"></div>
      <div class="btns"><span class="time">0:00</span>
        <button type="button" data-act="mode">${read ? 'Play as a film' : 'Read as a page'}</button></div>`;
    const ch = nav.querySelector('.chapters');
    const chapters = scenes.map((s, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('aria-label', 'Scene ' + (i + 1) + ': ' + (s.dataset.title || ''));
      b.innerHTML = '<i></i><span></span>';
      b.querySelector('span').textContent = s.dataset.title || '';
      ch.append(b);
      return b;
    });
    nav.querySelector('[data-act=mode]').onclick = () => {
      const u = new URL(location.href);
      if (read) { u.searchParams.delete('read'); if (reduced) u.searchParams.set('play', ''); } else u.searchParams.set('read', '');
      location.href = u.toString();
    };
    document.body.append(nav);
    return { play: nav.querySelector('[data-act=play]'), prev: nav.querySelector('[data-act=prev]'), next: nav.querySelector('[data-act=next]'),
      time: nav.querySelector('.time'), chapters };
  }

  window.Film = { run, H };
})();
