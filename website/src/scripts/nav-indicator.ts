const nav = document.querySelector<HTMLElement>('.nav-links');
const indicator = nav?.querySelector<HTMLElement>('.nav-indicator');

if (nav && indicator) {
  const animated = window.matchMedia('(min-width: 761px) and (prefers-reduced-motion: no-preference)');
  const links = nav.querySelectorAll<HTMLAnchorElement>('.nav-link');
  const currentLabel = nav.querySelector<HTMLElement>('[aria-current="page"] .nav-link-label');
  let frame = 0;

  const moveTo = (label: HTMLElement | null) => {
    if (!animated.matches || !label) {
      indicator.style.opacity = '0';
      return;
    }

    const labelRect = label.getBoundingClientRect();
    const navRect = nav.getBoundingClientRect();
    indicator.style.transform = `translateX(${labelRect.left - navRect.left}px)`;
    indicator.style.width = `${labelRect.width}px`;
    indicator.style.opacity = '1';
  };

  const reset = () => moveTo(currentLabel);
  const sync = () => {
    cancelAnimationFrame(frame);
    indicator.classList.remove('is-ready');
    reset();
    if (!animated.matches) return;
    frame = requestAnimationFrame(() => {
      // Resolve the snapped position before enabling transitions.
      void indicator.offsetWidth;
      indicator.classList.add('is-ready');
    });
  };

  for (const link of links) {
    const label = link.querySelector<HTMLElement>('.nav-link-label');
    link.addEventListener('pointerenter', (event) => {
      if (event.pointerType !== 'touch') moveTo(label);
    });
    link.addEventListener('focus', () => moveTo(label));
  }

  nav.addEventListener('pointerleave', reset);
  nav.addEventListener('focusout', (event) => {
    if (!(event.relatedTarget instanceof Node) || !nav.contains(event.relatedTarget)) reset();
  });
  window.addEventListener('resize', sync);
  animated.addEventListener('change', sync);
  void document.fonts.ready.then(sync);
  sync();
}

export {};
