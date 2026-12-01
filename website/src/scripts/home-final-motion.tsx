import { createRoot, type Root } from 'react-dom/client';

const colors = ['#3d5149', '#8c9c78', '#c59355', '#4c6970'];
const mount = document.querySelector<HTMLElement>('[data-final-motion]');
const toggle = document.querySelector<HTMLButtonElement>('[data-final-toggle]');
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');

if (mount && toggle && 'IntersectionObserver' in window) {
  let root: Root | undefined;
  let ColorBends: typeof import('../components/react-bits/ColorBends').default;
  let paused = false;
  let inView = false;
  let unavailable = false;

  const sync = async () => {
    if (!inView || unavailable) return;
    toggle.hidden = reduced.matches || !ColorBends;
    if (reduced.matches || paused) {
      root?.render(null);
      return;
    }

    if (!ColorBends) {
      try {
        ColorBends = (await import('../components/react-bits/ColorBends')).default;
      } catch {
        unavailable = true;
        return;
      }
      if (reduced.matches || paused) return;
    }

    root ??= createRoot(mount, {
      onUncaughtError: () => {
        unavailable = true;
        toggle.hidden = true;
      },
    });
    root.render(
      <ColorBends
        className="home-final-color-bends"
        colors={colors}
        rotation={34}
        speed={0.12}
        scale={0.98}
        frequency={1.18}
        warpStrength={0.64}
        mouseInfluence={0.7}
        parallax={0.7}
        noise={0}
        intensity={1.3}
      />,
    );
    toggle.hidden = false;
  };

  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    observer.disconnect();
    inView = true;
    void sync();
  });
  observer.observe(mount);

  toggle.addEventListener('click', () => {
    paused = !paused;
    toggle.textContent = paused ? 'Resume background motion' : 'Pause background motion';
    void sync();
  });
  reduced.addEventListener('change', () => void sync());
}
