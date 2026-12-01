for (const navigation of document.querySelectorAll<HTMLElement>('[data-docs-navigation]')) {
  const search = navigation.querySelector<HTMLInputElement>('[data-docs-search]');
  const label = navigation.querySelector<HTMLElement>('[data-docs-search-label]');
  const empty = navigation.querySelector<HTMLElement>('[data-docs-empty]');
  if (!search || !label || !empty) continue;

  const groups = Array.from(navigation.querySelectorAll<HTMLElement>('[data-docs-group]'), group => ({
    group,
    items: Array.from(group.querySelectorAll<HTMLElement>('[data-docs-item]'), item => ({
      item,
      text: (item.dataset.docsItem ?? '').toLowerCase(),
    })),
  }));

  search.addEventListener('input', () => {
    const terms = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    for (const { group, items } of groups) {
      for (const { item, text } of items) item.hidden = !terms.every(term => text.includes(term));
      group.hidden = items.every(({ item }) => item.hidden);
    }
    empty.hidden = groups.some(({ group }) => !group.hidden);
  });
  label.hidden = false;
}

const header = document.querySelector<HTMLElement>('.docs-header');
const content = document.querySelector<HTMLElement>('[data-docs-content]');
const headings = Array.from(content?.querySelectorAll<HTMLElement>('h2[id], h3[id]') ?? []);
const tocLinks = Array.from(document.querySelectorAll<HTMLAnchorElement>('[data-docs-heading]'));
const rails = document.querySelectorAll<HTMLElement>('[data-docs-progress]');

if (headings.length > 1 && tocLinks.length > 0) {
  let frame = 0;
  let active = '';

  const updateReadingPosition = () => {
    frame = 0;
    const top = (header?.offsetHeight ?? 0) + 24;
    const readingLine = Math.max(top, Math.min(innerHeight * 0.4, 240));
    const offsets = headings.map(heading => heading.getBoundingClientRect().top);
    const anchorIndex = headings.findIndex(heading => '#' + heading.id === location.hash);
    const activeIndex = anchorIndex >= 0 && Math.abs(offsets[anchorIndex] - top) < 14
      ? anchorIndex
      : Math.max(0, offsets.findLastIndex(offset => offset <= readingLine));
    const first = offsets[0];
    const last = offsets[offsets.length - 1];
    const progress = Math.min(1, Math.max(0, (readingLine - first) / Math.max(last - first, 1)));

    for (const rail of rails) rail.style.transform = `scaleY(${progress})`;
    if (active === headings[activeIndex].id) return;
    active = headings[activeIndex].id;
    for (const link of tocLinks) {
      if (link.dataset.docsHeading === active) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  };

  const scheduleUpdate = () => {
    if (!frame) frame = requestAnimationFrame(updateReadingPosition);
  };
  addEventListener('scroll', scheduleUpdate, { passive: true });
  addEventListener('resize', scheduleUpdate);
  addEventListener('hashchange', scheduleUpdate);
  if (content) new ResizeObserver(scheduleUpdate).observe(content);
  scheduleUpdate();
}

const mobileMenu = document.querySelector<HTMLDetailsElement>('.docs-mobile-nav');
document.addEventListener('click', event => {
  if (mobileMenu?.open && event.target instanceof Node && !mobileMenu.contains(event.target)) {
    mobileMenu.open = false;
  }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && mobileMenu?.open) {
    mobileMenu.open = false;
    mobileMenu.querySelector('summary')?.focus();
  }
});
document.querySelector('.docs-mobile-toc')?.addEventListener('click', event => {
  if (event.target instanceof Element && event.target.closest('[data-docs-heading]')) {
    const details = event.currentTarget as HTMLDetailsElement;
    // Collapse before the browser measures the fragment's scroll position.
    details.open = false;
  }
});

if (navigator.clipboard?.writeText) {
  for (const code of document.querySelectorAll<HTMLElement>('.docs-prose pre > code')) {
    const pre = code.parentElement;
    if (!pre) continue;
    const wrap = document.createElement('div');
    wrap.className = 'docs-code';
    pre.before(wrap);
    const button = document.createElement('button');
    button.className = 'docs-copy';
    button.type = 'button';
    button.textContent = 'Copy';
    const status = document.createElement('span');
    status.className = 'docs-sr-only';
    status.setAttribute('role', 'status');
    wrap.append(button, pre, status);
    let reset: ReturnType<typeof setTimeout>;
    button.addEventListener('click', async () => {
      clearTimeout(reset);
      try {
        await navigator.clipboard.writeText((code.textContent ?? '').trimEnd());
        button.textContent = 'Copied';
        status.textContent = 'Code copied to clipboard.';
      } catch {
        button.textContent = 'Copy failed';
        status.textContent = 'Clipboard unavailable. Select the code to copy it.';
      }
      reset = setTimeout(() => {
        button.textContent = 'Copy';
        status.textContent = '';
      }, 2000);
    });
  }
}
