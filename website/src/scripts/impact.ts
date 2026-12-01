const controls = document.querySelector<HTMLFieldSetElement>('[data-lifespan-controls]');
const baseline = document.querySelector<HTMLInputElement>('#baseline-years');
const additional = document.querySelector<HTMLInputElement>('#extra-years');
const baselineLabel = document.querySelector<HTMLOutputElement>('[data-baseline-label]');
const additionalLabel = document.querySelector<HTMLOutputElement>('[data-extra-label]');
const percentLabel = document.querySelector<HTMLElement>('[data-lifespan-percent]');
const bar = document.querySelector<HTMLElement>('[data-lifespan-bar]');
const result = document.querySelector<HTMLElement>('[data-lifespan-result]');

if (controls && baseline && additional && baselineLabel && additionalLabel && percentLabel && bar && result) {
  const years = (count: number) => count === 1 ? '1 year' : `${count} years`;

  const update = () => {
    const original = baseline.valueAsNumber;
    const extra = additional.valueAsNumber;
    const total = original + extra;
    const share = original / total * 100;
    baselineLabel.value = years(original);
    additionalLabel.value = years(extra);
    percentLabel.textContent = `${Math.round(share)}%`;
    bar.style.width = `${share}%`;
    result.textContent = extra === 0
      ? `${years(total)} total · same manufacturing footprint per year`
      : `${years(total)} total · ${Math.round(100 - share)}% less manufacturing footprint per year`;
  };

  controls.hidden = false;
  controls.addEventListener('input', update);
  update();
}
