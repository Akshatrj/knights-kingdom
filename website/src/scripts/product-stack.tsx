import { createRoot, type Root } from 'react-dom/client';
import ProductStack from '../components/ProductStack';

const mount = document.querySelector<HTMLElement>('[data-product-stack-mount]');
const fallback = document.querySelector<HTMLElement>('[data-product-stack-fallback]');
const reduced = window.matchMedia('(prefers-reduced-motion: reduce), (max-height: 520px)');

if (mount && fallback) {
  let root: Root | undefined;

  const sync = () => {
    if (reduced.matches) {
      mount.hidden = true;
      fallback.hidden = false;
      root?.unmount();
      root = undefined;
      return;
    }
    mount.hidden = false;
    fallback.hidden = true;
    root ??= createRoot(mount);
    root.render(<ProductStack animated />);
  };

  sync();
  reduced.addEventListener('change', sync);
}
