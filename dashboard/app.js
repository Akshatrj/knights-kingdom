const el = id => document.getElementById(id);
const show = (id, value) => { el(id).textContent = value; };
const number = (value, unit) => typeof value === 'number' ? value.toFixed(2) + ' ' + unit : 'Unavailable';
async function refresh() {
  try {
    const response = await fetch('/api/status');
    if (!response.ok) throw new Error('Dashboard status unavailable');
    const s = await response.json();
    show('connection', s.connected ? 'Connected' : 'Disconnected');
    show('mode', s.simulated ? 'SIMULATED / MOCK — no inference or Realme measurements' : 'LIVE ENDPOINT — verify physical device before claiming Realme results');
    show('model', s.connected ? s.model : 'Unavailable');
    show('latency', number(s.connected ? s.latency_s : null, 's'));
    show('speed', number(s.connected ? s.tokens_per_second : null, 'tok/s'));
    show('uptime', number(s.dashboard_uptime_s, 's'));
    show('errors', s.error_count);
    const t = s.device_snapshot || {};
    show('ram', number(t.available_ram_mb, 'MiB'));
    show('battery', number(t.battery_temperature_c, '°C'));
    show('snapshot', t.captured_at ? `Snapshot: ${t.source}; ${new Date(t.captured_at * 1000).toLocaleString()}. Metrics: ${s.metrics}.` : `No device telemetry snapshot supplied. Metrics: ${s.metrics}.`);
  } catch (e) { show('connection', e.message); }
}
el('chat').addEventListener('submit', async event => {
  event.preventDefault();
  el('send').disabled = true;
  show('answer', 'Waiting for the server…');
  try {
    const r = await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({prompt: el('prompt').value})});
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || 'Request failed');
    show('answer', data.answer);
  } catch (e) { show('answer', e.message); }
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
