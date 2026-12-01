import { createRoot } from 'react-dom/client';
import ImpactIntro from '../components/ImpactIntro';
import GlareHover from '../components/react-bits/GlareHover';
import ScrollReveal from '../components/react-bits/ScrollReveal';

const intro = document.querySelector<HTMLElement>('[data-impact-intro]');
const paperUrl = intro?.querySelector<HTMLAnchorElement>('.impact-stat a')?.href;

if (intro && paperUrl && 'IntersectionObserver' in window && 'ResizeObserver' in window) {
  createRoot(intro).render(<ImpactIntro paperUrl={paperUrl} motion={{ GlareHover, ScrollReveal }} />);
}
