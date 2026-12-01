import { motionValue, scroll, springValue } from 'motion';

// Scroll progress follows Shadcn Space Timeline 01. The path is rendered as a folded ribbon.
// https://shadcnspace.com/r/timeline-01.json
interface Point {
  x: number;
  y: number;
}

interface Sample extends Point {
  angle: number;
  distance: number;
}

function centerline(points: Point[], width: number, height: number, mobile: boolean) {
  const [first, ...rest] = points;
  const center = mobile ? 18 : width / 2;
  const bend = mobile ? 13 : 78;
  let path = `M ${center} 2 C ${center} ${first.y * 0.60}, ${first.x + bend * 0.55} ${first.y * 0.64}, ${first.x} ${first.y}`;

  let from = first;
  for (const to of rest) {
    const rise = to.y - from.y;
    const direction = Math.sign(to.x - from.x);
    const middle = (from.x + to.x) / 2;
    const lead = from.x - direction * bend;
    const arrival = to.x - direction * bend * 0.78;
    path += ` C ${lead} ${from.y + rise * 0.19}, ${lead} ${from.y + rise * 0.38}, ${middle} ${from.y + rise * 0.5}`;
    path += ` S ${arrival} ${from.y + rise * 0.81}, ${to.x} ${to.y}`;
    from = to;
  }

  const end = Math.min(height - 10, from.y + (mobile ? 102 : 156));
  return path + ` C ${from.x - bend * 0.33} ${from.y + (end - from.y) * 0.36}, ${center} ${from.y + (end - from.y) * 0.61}, ${center} ${end}`;
}

const position = ({ x, y }: Point) => `${x.toFixed(2)} ${y.toFixed(2)}`;
const openPath = (points: Point[]) => 'M' + points.map(position).join('L');

function buildRibbon(path: SVGPathElement, mobile: boolean) {
  const length = path.getTotalLength();
  const divisions = Math.max(100, Math.ceil(length / 5));
  const samples: Sample[] = [];
  const left: Point[] = [];
  const right: Point[] = [];
  const fold: Point[] = [];
  const marks: string[] = [];
  const halfWidth = mobile ? 13 : 30;

  for (let index = 0; index <= divisions; index++) {
    const t = index / divisions;
    const distance = t * length;
    const current = path.getPointAtLength(distance);
    const before = path.getPointAtLength(Math.max(0, distance - 2));
    const after = path.getPointAtLength(Math.min(length, distance + 2));
    const angle = Math.atan2(after.y - before.y, after.x - before.x);
    const tilt = Math.cos(t * Math.PI * 6.2 + 0.45);
    const taper = Math.min(1, 0.33 + t * 7, 0.28 + (1 - t) * 7);
    const width = halfWidth * (0.32 + 0.68 * tilt * tilt) * taper;
    const across = (offset: number) => ({
      x: current.x - Math.sin(angle) * offset,
      y: current.y + Math.cos(angle) * offset,
    });
    left.push(across(-width));
    right.push(across(width));
    fold.push(across(width * tilt * 0.44));
    samples.push({ x: current.x, y: current.y, distance, angle });
    if (!mobile && index % 3 === 0 && index > 3 && index < divisions - 3) {
      marks.push(openPath([across(width * tilt * 0.44), across(width * 0.82)]));
    }
  }

  const closed = (a: Point[], b: Point[]) => openPath(a.concat(b.slice().reverse())) + 'Z';
  return {
    samples,
    length,
    shapes: {
      outline: closed(left, right),
      top: closed(left, fold),
      under: closed(fold, right),
      ridge: openPath(fold),
      marks: marks.join(''),
    },
  };
}

function atHeight(samples: Sample[], height: number) {
  let low = 0;
  let high = samples.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (samples[middle].y < height) low = middle;
    else high = middle;
  }

  const a = samples[low];
  const b = samples[high];
  const fraction = Math.max(0, Math.min(1, (height - a.y) / Math.max(b.y - a.y, 0.001)));
  return {
    x: a.x + (b.x - a.x) * fraction,
    y: a.y + (b.y - a.y) * fraction,
    distance: a.distance + (b.distance - a.distance) * fraction,
    angle: (a.angle + (b.angle - a.angle) * fraction) * 180 / Math.PI,
  };
}

function wireTimeline(timeline: HTMLElement, cable: SVGSVGElement) {
  const center = cable.querySelector<SVGPathElement>('[data-ribbon-center]');
  const fill = cable.querySelector<SVGPathElement>('[data-setup-progress]');
  const mask = cable.querySelector<SVGMaskElement>('[data-ribbon-mask]');
  const runner = cable.querySelector<SVGGElement>('[data-setup-runner]');
  const layers = cable.querySelectorAll<SVGPathElement>('[data-ribbon-shape]');
  const steps = Array.from(timeline.querySelectorAll<HTMLElement>('[data-setup-step]'), element => ({
    element,
    node: element.querySelector<HTMLElement>('.setup-node')!,
  }));
  if (!center || !fill || !mask || !runner || !steps.length) return;

  const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
  const narrow = window.matchMedia('(max-width: 760px)');
  const progress = motionValue(0);
  const smoothProgress = springValue(progress, { stiffness: 156, damping: 26, restDelta: 0.001 });
  let stopScroll: (() => void) | undefined;
  let anchors: Point[] = [];
  let ribbon: ReturnType<typeof buildRibbon> | undefined;
  let height = 0;

  const update = (value: number) => {
    if (!ribbon?.length || preference.matches) return;
    const y = value * height;
    const tip = atHeight(ribbon.samples, y);
    fill.style.strokeDashoffset = String(1 - tip.distance / ribbon.length);
    runner.setAttribute('transform', `translate(${position(tip)}) rotate(${tip.angle}) scale(${narrow.matches ? 0.63 : 1})`);
    steps.forEach(({ element }, index) => {
      if (anchors[index].y <= y && !element.hasAttribute('data-revealed')) element.dataset.revealed = '';
    });
  };

  const measure = () => {
    const rect = timeline.getBoundingClientRect();
    height = rect.height;
    anchors = steps.map(({ node }) => {
      const box = node.getBoundingClientRect();
      return { x: box.left + box.width / 2 - rect.left, y: box.top + box.height / 2 - rect.top };
    });
    const mobile = narrow.matches;
    cable.setAttribute('viewBox', `0 0 ${rect.width} ${height}`);
    mask.setAttribute('x', '-45');
    mask.setAttribute('y', '-45');
    mask.setAttribute('width', String(rect.width + 90));
    mask.setAttribute('height', String(height + 90));
    const path = centerline(anchors, rect.width, height, mobile);
    center.setAttribute('d', path);
    fill.setAttribute('d', path);
    fill.setAttribute('stroke-width', mobile ? '38' : '82');
    ribbon = buildRibbon(center, mobile);
    for (const layer of layers) {
      const name = layer.dataset.ribbonShape as keyof typeof ribbon.shapes;
      layer.setAttribute('d', ribbon.shapes[name]);
    }
    timeline.dataset.wired = '';
    update(smoothProgress.get());
  };

  const configure = () => {
    stopScroll?.();
    if (preference.matches) {
      delete timeline.dataset.animated;
      return;
    }
    timeline.dataset.animated = '';
    stopScroll = scroll(value => progress.set(value), {
      target: timeline,
      offset: ['start 68%', 'end 68%'],
    });
  };

  for (const { element } of steps) element.addEventListener('focusin', () => { element.dataset.revealed = ''; });
  smoothProgress.on('change', update);
  new ResizeObserver(measure).observe(timeline);
  preference.addEventListener('change', configure);
  measure();
  configure();
}

const timeline = document.querySelector<HTMLElement>('[data-setup-timeline]');
const cable = timeline?.querySelector<SVGSVGElement>('[data-setup-cable]');
if (timeline && cable) wireTimeline(timeline, cable);
