import { createRoot, type Root } from 'react-dom/client';
import HomeDownloadLink from '../components/HomeDownloadLink';
import Magnet from '../components/react-bits/Magnet';
import ShinyText from '../components/react-bits/ShinyText';

const motion = window.matchMedia('(prefers-reduced-motion: no-preference) and (forced-colors: none)');
const pointer = window.matchMedia('(hover: hover) and (pointer: fine)');
const heading = document.querySelector<HTMLElement>('[data-hero-shine]');
const download = document.querySelector<HTMLElement>('[data-hero-download]');
const headline = heading?.textContent?.trim();

if (heading && headline && 'IntersectionObserver' in window) {
  let root: Root | undefined;
  const sync = () => {
    if (motion.matches) {
      root ??= createRoot(heading);
      root.render(
        <ShinyText
          text={headline}
          color="#e9e1d3"
          shineColor="#f7ce96"
          trigger="view"
          speed={1.65}
          angle={112}
          shineWidth={58}
          direction="right"
        />,
      );
    } else {
      root?.render(headline);
    }
  };
  sync();
  motion.addEventListener('change', sync);
}

if (download && pointer.matches && motion.matches) {
  createRoot(download).render(
    <Magnet padding={24} magnetStrength={5} maxOffset={6} tilt={3} innerClassName="home-download-spring">
      <HomeDownloadLink />
    </Magnet>,
  );
}
