(() => {
  const root = document.querySelector('[data-carousel]');
  if (!root) return;
  const windowEl = root.querySelector('[data-carousel-window]');
  const track = root.querySelector('[data-carousel-track]');
  const dotsHost = root.querySelector('[data-carousel-dots]');
  const prev = root.querySelector('[data-carousel-prev]');
  const next = root.querySelector('[data-carousel-next]');
  const cards = [...track.querySelectorAll('.quote-card')];
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let index = 0, maxIndex = 0, step = 0, dots = [], timer = 0;
  let hovered = false, focused = false;

  const stop = () => { clearTimeout(timer); timer = 0; };
  const schedule = () => {
    stop();
    if (reduced.matches || hovered || focused || maxIndex < 1) return;
    timer = setTimeout(() => move(index + 1), 6200);
  };
  const paint = (instant = false) => {
    track.style.transition = instant || reduced.matches ? 'none' : '';
    track.style.transform = `translateX(${index * step}px)`;
    dots.forEach((dot, i) => dot.setAttribute('aria-current', String(i === index)));
    if (instant) requestAnimationFrame(() => { track.style.transition = ''; });
  };
  const move = value => {
    if (!maxIndex) return;
    index = (value + maxIndex + 1) % (maxIndex + 1);
    paint();
    schedule();
  };
  const measure = () => {
    if (!cards.length) return;
    const style = getComputedStyle(track);
    const gap = parseFloat(style.columnGap || style.gap) || 0;
    step = cards[0].getBoundingClientRect().width + gap;
    const visibleCards = step > 0 ? Math.max(1, Math.floor((windowEl.clientWidth + gap) / step)) : 1;
    maxIndex = Math.max(0, cards.length - visibleCards);
    index = Math.min(index, maxIndex);
    dotsHost.replaceChildren();
    dots = Array.from({ length: maxIndex + 1 }, (_, i) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'carousel-dot';
      button.setAttribute('aria-label', `نمایش بخش ${i + 1}`);
      button.addEventListener('click', () => move(i));
      dotsHost.append(button);
      return button;
    });
    prev.hidden = next.hidden = dotsHost.hidden = maxIndex < 1;
    root.classList.toggle('carousel-static', maxIndex === 0);
    paint(true);
  };
  prev.addEventListener('click', () => move(index - 1));
  next.addEventListener('click', () => move(index + 1));
  root.addEventListener('mouseenter', () => { hovered = true; stop(); });
  root.addEventListener('mouseleave', () => { hovered = false; schedule(); });
  root.addEventListener('focusin', () => { focused = true; stop(); });
  root.addEventListener('focusout', event => { if (!root.contains(event.relatedTarget)) { focused = false; schedule(); } });
  root.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === 'ArrowLeft') { event.preventDefault(); move(index + 1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); move(index - 1); }
  });
  let startX = null, startY = null;
  windowEl.addEventListener('touchstart', event => {
    if (event.touches.length !== 1) return;
    startX = event.touches[0].clientX; startY = event.touches[0].clientY; stop();
  }, { passive: true });
  windowEl.addEventListener('touchend', event => {
    if (startX === null) return;
    const dx = event.changedTouches[0].clientX - startX;
    const dy = event.changedTouches[0].clientY - startY;
    startX = startY = null;
    if (Math.abs(dx) > 42 && Math.abs(dx) > Math.abs(dy)) move(dx > 0 ? index + 1 : index - 1);
    else schedule();
  }, { passive: true });
  window.addEventListener('resize', () => requestAnimationFrame(measure), { passive: true });
  if (reduced.addEventListener) reduced.addEventListener('change', schedule); else reduced.addListener(schedule);
  if (document.fonts?.ready) document.fonts.ready.then(measure);
  measure(); schedule();
})();
