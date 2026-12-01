import { createRoot } from 'react-dom/client';
import { CloudShader } from '../components/aceternity/cloud-shader';

const sky = document.querySelector<HTMLElement>('[data-cloud-scene]');
const toggle = document.querySelector<HTMLButtonElement>('[data-cloud-toggle]');

if (sky && toggle) {
  const root = createRoot(sky);
  let paused = false;
  const showControls = () => {
    sky.dataset.ready = '';
    toggle.hidden = false;
  };

  function render() {
    root.render(
      <CloudShader
        count={6}
        speed={0.42}
        cloudColor="#dee2dd"
        skyTopColor="#263f59"
        skyBottomColor="#7891a4"
        paused={paused}
        onReady={showControls}
      />,
    );
  }

  toggle.addEventListener('click', () => {
    paused = !paused;
    toggle.textContent = paused ? 'Play cloud motion' : 'Pause cloud motion';
    render();
  });

  render();
}
