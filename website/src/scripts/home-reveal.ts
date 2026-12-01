// Adapted from Hyperblur's Hero Scroll Expand registry component.
// https://hyperblur.dev/r/hero-scroll-expand.json
const reveal = document.querySelector<HTMLElement>('[data-preview-reveal]');
const stage = reveal?.querySelector<HTMLElement>('[data-preview-stage]');
const header = document.querySelector<HTMLElement>('.site-header');
const productStory = document.querySelector<HTMLElement>('#product-story');

function ease(x: number) {
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

function clamp01(x: number) {
  return Math.min(1, Math.max(0, x));
}

if (reveal && stage) {
  const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
  let frame = 0;

  const measure = () => {
    frame = 0;
    if (header && productStory) {
      const story = productStory.getBoundingClientRect();
      const headerBottom = header.getBoundingClientRect().bottom;
      header.toggleAttribute('data-over-product-story', story.top <= headerBottom + 1 && story.bottom > headerBottom);
    }
    if (preference.matches) return;
    const rect = reveal.getBoundingClientRect();
    const top = header?.offsetHeight ?? 0;
    const span = rect.height - stage.offsetHeight;
    const distance = top - rect.top;
    const approach = Math.min(150, span * 0.28);
    const progress = span > 1 ? clamp01((distance + approach) / (span * 0.74 + approach)) : 0;
    const expansion = 0.8 * ease(progress) + 0.2 * progress;
    const theater = expansion > 0.8 && distance < span + stage.offsetHeight * 0.58;
    header?.toggleAttribute('data-preview-theater', theater);
    reveal.style.setProperty('--preview-progress', expansion.toFixed(4));
  };

  const onScroll = () => {
    if (!frame) frame = requestAnimationFrame(measure);
  };

  const updateHeader = () => {
    const height = `${header?.offsetHeight ?? 0}px`;
    reveal.style.setProperty('--preview-header', height);
    if (header) productStory?.style.setProperty('--product-story-header', height);
    onScroll();
  };

  const configure = () => {
    updateHeader();
    if (preference.matches) {
      delete reveal.dataset.scrollReady;
      header?.removeAttribute('data-preview-theater');
      return;
    }
    reveal.dataset.scrollReady = '';
  };

  const layout = new ResizeObserver(updateHeader);
  if (header) layout.observe(header);
  if (productStory) layout.observe(productStory);
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', updateHeader);
  preference.addEventListener('change', configure);
  configure();
}

export {};
