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
    show('latency', number(s.latency_s, 's'));
    show('speed', number(s.tokens_per_second, 'tok/s'));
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
  finally { el('send').disabled = false; await refresh(); }
});
refresh();
setInterval(refresh, 5000);
