const el = id => document.getElementById(id);
const show = (id, value) => { el(id).textContent = value; };
const number = (value, unit) => typeof value === 'number' ? value.toFixed(2) + ' ' + unit : 'Unavailable';
const screens = [...document.querySelectorAll('.screen')];
function showScreen() {
  const id = location.hash.slice(1);
  const active = screens.find(screen => screen.id === id) || el('home');
  for (const screen of screens) screen.hidden = screen !== active;
  el('menu').open = false;
  window.scrollTo(0, 0);
}
showScreen();
window.addEventListener('hashchange', showScreen);
el('menu').addEventListener('click', event => {
  if (event.target.closest('a')) el('menu').open = false;
});

async function refresh() {
  try {
    const response = await fetch('/api/status');
    if (!response.ok) throw new Error('Dashboard status unavailable');
    const s = await response.json();
    const connection = s.connected ? 'Connected' : 'Disconnected';
    const model = s.connected ? s.model : 'Model unavailable';
    const mode = !s.connected ? 'Server disconnected'
      : s.simulated ? 'Simulated preview · No device measurements'
      : 'Live endpoint · Hardware unverified';
    show('connection', connection);
    show('server-connection', connection);
    show('mode', mode);
    show('server-mode', mode);
    show('model', model);
    show('server-model', model);
    show('lab-model', model);
    show('latency', number(s.connected ? s.latency_s : null, 's'));
    show('speed', number(s.connected ? s.tokens_per_second : null, 'tok/s'));
    show('uptime', number(s.dashboard_uptime_s, 's'));
    show('errors', s.error_count);
    const t = s.device_snapshot || {};
    show('ram', number(t.available_ram_mb, 'MiB'));
    show('battery', number(t.battery_temperature_c, '°C'));
    show('snapshot', t.captured_at ? `Snapshot: ${t.source}; ${new Date(t.captured_at * 1000).toLocaleString()}. Metrics: ${s.metrics}.` : `No device telemetry snapshot supplied. Metrics: ${s.metrics}.`);
  } catch (e) {
    show('connection', 'Disconnected');
    show('server-connection', 'Disconnected');
    show('mode', e.message);
    show('server-mode', e.message);
  }
}
const resultTabs = [el('response-tab'), el('benchmark-tab')];
function selectResult(tab, focus = false) {
  for (const item of resultTabs) {
    const selected = item === tab;
    item.setAttribute('aria-selected', selected);
    item.tabIndex = selected ? 0 : -1;
    el(item.getAttribute('aria-controls')).hidden = !selected;
  }
  if (focus) tab.focus();
}
for (const tab of resultTabs) {
  tab.addEventListener('click', () => selectResult(tab));
  tab.addEventListener('keydown', event => {
    if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
      event.preventDefault();
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - resultTabs.indexOf(tab);
      selectResult(resultTabs[index], true);
    }
  });
}

let maxTokens = 128;
el('open-config').addEventListener('click', () => {
  el('generation-limit').value = maxTokens;
  el('model-config').showModal();
});
el('cancel-config').addEventListener('click', () => el('model-config').close());
el('config-form').addEventListener('submit', event => {
  event.preventDefault();
  maxTokens = el('generation-limit').valueAsNumber;
  el('model-config').close();
});
const templates = [...document.querySelectorAll('[data-template]')];
for (const template of templates) {
  template.addEventListener('click', () => {
    const previous = templates.find(item => item.getAttribute('aria-pressed') === 'true');
    const prefix = previous?.dataset.template || '';
    const input = el('prompt');
    const content = input.value.startsWith(prefix) ? input.value.slice(prefix.length) : input.value;
    input.value = template.dataset.template + content;
    for (const item of templates) item.setAttribute('aria-pressed', item === template);
    input.focus();
  });
}
el('clear-prompt').addEventListener('click', () => {
  el('prompt').value = '';
  el('prompt').focus();
});

function updateLabBenchmark(result) {
  const timing = result?.timings || {};
  show('first-token', 'Unavailable');
  show('prefill-speed', number(timing.prompt_per_second, 'tok/s'));
  show('decode-speed', number(timing.predicted_per_second, 'tok/s'));
  show('lab-latency', number(result?.latency_s, 's'));
  show('lab-run-mode', result?.simulated ? 'Simulated timings'
    : result ? 'Last request · Non-streaming' : 'Waiting for timings…');
}

el('chat').addEventListener('submit', async event => {
  event.preventDefault();
  el('send').disabled = true;
  selectResult(resultTabs[0]);
  updateLabBenchmark(null);
  show('answer', 'Waiting for the server…');
  try {
    const r = await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({prompt: el('prompt').value, max_tokens: maxTokens})});
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || 'Request failed');
    show('answer', data.answer);
    updateLabBenchmark(data);
  } catch (e) {
    show('answer', e.message);
    show('lab-run-mode', 'Request failed. No timings available.');
  }
  finally { el('send').disabled = false; await Promise.all([refresh(), refreshHistory()]); }
});
refresh();
setInterval(refresh, 5000);

async function refreshHistory() {
  try {
    const response = await fetch('/api/history');
    if (!response.ok) throw new Error('History unavailable');
    const {events} = await response.json();
    el('history').replaceChildren();
    for (const event of events) {
      const row = document.createElement('tr');
      const cells = [
        new Date(event.timestamp).toLocaleTimeString() + ' · ' + event.request_id.slice(0, 8),
        event.execution_mode || 'UNVERIFIED', event.model_name || 'Unavailable',
        event.success ? 'Success' : (event.error_type || 'Failed'),
        number(event.latency_s, 's'), number(event.generation_tokens_per_second, 'tok/s'),
        number(event.ram_before_mb, 'MiB') + ' / ' + number(event.ram_after_mb, 'MiB'),
        number(event.battery_temperature_c, '°C')
      ];
      for (const value of cells) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      row.title = event.request_id;
      el('history').append(row);
    }
    show('history-status', events.length ? 'Latest ' + events.length + ' requests' : 'No recorded requests yet.');
  } catch (error) { show('history-status', error.message); }
}
el('export-evidence').addEventListener('click', () => {
  window.location.href = '/api/evidence.' + el('evidence-format').value;
});
refreshHistory();
setInterval(refreshHistory, 3000);

async function refreshTuning() {
  try {
    const response = await fetch('/api/auto-tune');
    if (!response.ok) throw new Error('Tuning result unavailable');
    const {result} = await response.json();
    el('tune-models').replaceChildren();
    if (!result) {
      show('tune-status', 'No tuning run yet.');
      return;
    }
    show('tune-status', result.best
      ? result.mode + ' · ' + result.model + ' · context ' + result.context + ' · '
        + result.best.threads + ' threads · ' + number(result.best.median_tokens_per_second, 'tok/s')
      : result.mode + ' · No measured winner.');
    for (const model of result.recommendations) {
      const item = document.createElement('li');
      const estimate = model.fits_estimate === null ? 'RAM unavailable'
        : model.fits_estimate ? 'passes RAM estimate' : 'below RAM estimate';
      item.textContent = model.profile + (model.experimental ? ' (experimental)' : '')
        + ' · context ' + model.context + ' · ' + estimate;
      el('tune-models').append(item);
    }
  } catch (error) { show('tune-status', error.message); }
}
refreshTuning();
setInterval(refreshTuning, 5000);

async function loadModelProfiles() {
  try {
    const response = await fetch('/api/model-profiles');
    if (!response.ok) throw new Error('Model profiles unavailable');
    const catalogue = await response.json();
    const labels = {'qwen3-1.7b': 'Qwen3 1.7B', 'qwen2.5-3b': 'Qwen2.5 3B Instruct', 'qwen3-4b': 'Qwen3 4B'};
    for (const [id, profile] of Object.entries(catalogue.models)) {
      const card = document.createElement('details');
      card.className = 'model-card';
      card.open = id === catalogue.default;
      const summary = document.createElement('summary');
      const name = document.createElement('strong');
      name.textContent = labels[id] || id;
      const meta = document.createElement('span');
      meta.textContent = profile.quantization + ' · ' + (profile.size / 1e9).toFixed(2) + ' GB';
      summary.append(name, meta);
      const detail = document.createElement('p');
      detail.textContent = profile.runtime;
      const context = document.createElement('p');
      context.textContent = 'Recommended context ' + profile.recommended_context + ' · ' + profile.license;
      card.append(summary, detail, context);
      el('model-profiles').append(card);
    }
    show('catalogue-status', '');
  } catch (e) { show('catalogue-status', e.message); }
}
loadModelProfiles();
