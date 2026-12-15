(() => {
  const root = document.querySelector('[data-reader]');
  if (!root) return;
  const buttons = [...root.querySelectorAll('[data-article-select]')];
  const panels = [...root.querySelectorAll('[data-article-panel]')];
  const details = root.querySelector('[data-index-details]');
  const position = root.querySelector('[data-content-position]');
  const mobile = matchMedia('(max-width: 800px)');
  const ids = buttons.map(button => button.dataset.articleSelect);
  if (mobile.matches && details) details.open = false;

  const select = (id, { scroll = false, updateHash = true } = {}) => {
    const index = ids.indexOf(String(id));
    if (index < 0) return;
    buttons.forEach((button, i) => {
      const active = i === index;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', String(active));
    });
    panels.forEach(panel => { panel.hidden = panel.dataset.articlePanel !== String(id); });
    if (position) position.textContent = `نوشتهٔ ${index + 1} از ${ids.length}`;
    if (updateHash) history.replaceState(null, '', `#article-${id}`);
    if (mobile.matches && details) details.open = false;
    if (scroll) {
      const target = root.querySelector(`[data-article-panel="${CSS.escape(String(id))}"]`);
      target?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
    }
  };

  buttons.forEach(button => button.addEventListener('click', () => select(button.dataset.articleSelect, { scroll: mobile.matches })));
  root.querySelectorAll('[data-reader-prev],[data-reader-next]').forEach(button => button.addEventListener('click', () => select(button.dataset.target, { scroll: mobile.matches })));
  document.addEventListener('keydown', event => {
    if (!root.contains(event.target) && ![document.body, document.documentElement].includes(event.target)) return;
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const target = event.target;
    if (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName || '')) return;
    const active = buttons.findIndex(button => button.classList.contains('is-active'));
    if (event.key === 'ArrowRight' && active > 0) { event.preventDefault(); select(ids[active - 1]); }
    else if (event.key === 'ArrowLeft' && active >= 0 && active < ids.length - 1) { event.preventDefault(); select(ids[active + 1]); }
    else if (event.key === 'Home' && ids.length) { event.preventDefault(); select(ids[0]); }
    else if (event.key === 'End' && ids.length) { event.preventDefault(); select(ids[ids.length - 1]); }
  });

  const hashId = location.hash.match(/^#article-(\d+)$/)?.[1];
  const initial = hashId && ids.includes(hashId) ? hashId : root.dataset.selected;
  if (initial) select(initial, { scroll: Boolean(hashId), updateHash: Boolean(hashId) });
  else if (ids.length) select(ids[0], { updateHash: false });
})();
