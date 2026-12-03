const el = id => document.getElementById(id);
const show = (id, value) => { const node = el(id); if (node) node.textContent = value; };

/* ─── Metric Typography Formatter (Requirement 3) ─── */
function setMetric(id, value, unit = '', isFailedRead = false) {
  const node = el(id);
  if (!node) return;
  if (isFailedRead) {
    node.textContent = 'Unavailable';
    node.className = 'metric-val unavailable';
  } else if (value === null || value === undefined || (typeof value === 'number' && isNaN(value))) {
    node.textContent = 'Not measured';
    node.className = 'metric-val not-measured';
  } else {
    const formatted = typeof value === 'number' ? value.toFixed(2) + (unit ? ' ' + unit : '') : String(value);
    node.textContent = formatted;
    node.className = 'metric-val measured';
  }
}

function setTelemetryMetric(id, value, unit = '', loading = false) {
  const node = el(id);
  if (!node) return;
  if (loading) {
    node.textContent = 'Reading device stats…';
    node.className = 'metric-val loading';
    return;
  }
  if (value === null || value === undefined || (typeof value === 'number' && isNaN(value))) {
    node.replaceChildren(document.createTextNode('Unavailable on this device '));
    const info = document.createElement('span');
    info.className = 'info-affordance';
    info.textContent = 'ⓘ';
    info.title = 'Some phones or connection modes do not expose this sensor.';
    node.appendChild(info);
    node.className = 'metric-val unavailable';
    return;
  }
  const formatted = typeof value === 'number' ? value.toFixed(2) + (unit ? ' ' + unit : '') : String(value);
  node.textContent = formatted;
  node.className = 'metric-val measured';
}

function setErrorChip(count) {
  const node = el('errors');
  if (!node) return;
  const n = Number.isFinite(Number(count)) ? Math.max(0, Math.trunc(Number(count))) : 0;
  if (n === 0) {
    node.textContent = 'All good';
    node.className = 'error-chip ok';
    node.title = 'No observed errors — open Flight Recorder log';
  } else {
    node.textContent = `${n} ${n === 1 ? 'issue' : 'issues'}`;
    node.className = 'error-chip warn';
    node.title = `${n} observed issue(s) — open Flight Recorder log`;
  }
}

const formatMetric = (value, unit) => Number.isFinite(value)
  ? value.toFixed(2) + ' ' + unit : 'Not measured';
const CHAT_TIMEOUT_MS = 120_000;
let currentSessionId = null;
let currentAbortController = null;
let chatSessions = [];

/* ─── Keyboard Shortcut Labeling (Requirement 7) ─── */
function initShortcutLabel() {
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/i.test(navigator.userAgent || navigator.platform);
  const label = el('cmd-k-label');
  if (label) {
    label.textContent = isMac ? '⌘K' : 'Ctrl+K';
  }
}
initShortcutLabel();

/* ─── Theme Switch Toggle & Light-Mode Shade Picker ─── */
const LIGHT_SHADES = ['paper', 'studio', 'mist', 'sage'];
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
let currentThemePreference = 'dark';
let currentLightShade = 'paper';
try {
  const saved = localStorage.getItem('theme_preference') || localStorage.getItem('theme');
  if (['light', 'dark', 'system'].includes(saved)) currentThemePreference = saved;
  const savedShade = localStorage.getItem('junkyard_light_shade');
  if (LIGHT_SHADES.includes(savedShade)) currentLightShade = savedShade;
} catch (_) {}

function renderLightShade() {
  document.documentElement.dataset.lightShade = currentLightShade;
  const swatches = document.querySelectorAll('#light-shade-picker .shade-swatch');
  for (const btn of swatches) {
    const active = btn.dataset.shade === currentLightShade;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  }
}

function applyLightShade(shade) {
  if (!LIGHT_SHADES.includes(shade)) return;
  currentLightShade = shade;
  try { localStorage.setItem('junkyard_light_shade', shade); } catch (_) {}
  renderLightShade();
}

function renderTheme() {
  const theme = currentThemePreference === 'system'
    ? (systemTheme.matches ? 'dark' : 'light') : currentThemePreference;
  document.documentElement.dataset.theme = theme;
  el('theme-toggle-checkbox').checked = theme === 'light';
  show('theme-switch-label', theme === 'light' ? 'Light mode' : 'Dark mode');
  const picker = el('light-shade-picker');
  if (picker) picker.hidden = theme !== 'light';
  renderLightShade();
}

function applyTheme(theme) {
  currentThemePreference = theme;
  try { localStorage.setItem('theme_preference', theme); } catch (_) {}
  renderTheme();
}

systemTheme.addEventListener('change', renderTheme);
el('theme-toggle-checkbox').addEventListener('change', (e) => {
  applyTheme(e.target.checked ? 'light' : 'dark');
});
for (const btn of document.querySelectorAll('#light-shade-picker .shade-swatch')) {
  btn.addEventListener('click', () => applyLightShade(btn.dataset.shade));
}
renderTheme();

/* ─── Navigation & Breadcrumbs (Requirement 5) ─── */
const screens = [...document.querySelectorAll('.screen')];
const navItems = [...document.querySelectorAll('.tools-nav .nav-item')];

function updateRoute() {
  let hash = location.hash.slice(1);
  if (!hash && new URLSearchParams(location.search).get('view') === 'chat') {
    hash = 'home';
  }
  if (hash === 'prompt-lab') {
    location.hash = '#home';
    return;
  }
  const activeScreen = screens.find(s => s.id === hash.split('/')[0]) || el('home');
  for (const s of screens) {
    s.hidden = s !== activeScreen;
  }

  for (const item of navItems) {
    const targetHash = item.dataset.hash;
    const selected = targetHash === activeScreen.id;
    item.classList.toggle('active', selected);
    if (selected) item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
  }

  const breadcrumbCurrent = el('top-page-name');
  if (breadcrumbCurrent) {
    if (activeScreen.id === 'home') breadcrumbCurrent.textContent = 'Chat';
    else if (activeScreen.id === 'edge-server') breadcrumbCurrent.textContent = 'AI Server';
    else if (activeScreen.id === 'flight-recorder') breadcrumbCurrent.textContent = 'Flight Recorder';
    else if (activeScreen.id === 'auto-tune') breadcrumbCurrent.textContent = 'Auto-Tune';
    else if (activeScreen.id === 'models') breadcrumbCurrent.textContent = 'Models Catalog';
    else if (activeScreen.id === 'cluster') {
      breadcrumbCurrent.textContent = 'Cluster Command Center';
      if (typeof refreshCluster === 'function') refreshCluster();
    }
  }

  closeSidebar();
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', updateRoute);

/* ─── Collapsible Sidebar & Mobile Drawer ─── */
const sidebar = el('sidebar');
const sidebarBackdrop = el('sidebar-backdrop');
const sidebarToggle = el('sidebar-toggle');
const sidebarClose = el('sidebar-close');

const mobileSidebar = window.matchMedia('(max-width: 768px)');

function syncSidebar() {
  const expanded = mobileSidebar.matches
    ? sidebar.classList.contains('open') : !sidebar.classList.contains('collapsed');
  if (!expanded && sidebar.contains(document.activeElement)) sidebarToggle.focus();
  sidebar.inert = !expanded;
  sidebar.setAttribute('aria-hidden', String(!expanded));
  sidebarToggle.setAttribute('aria-expanded', String(expanded));
  sidebarBackdrop.classList.toggle('active', mobileSidebar.matches && expanded);
}

function toggleSidebar() {
  if (mobileSidebar.matches) sidebar.classList.toggle('open');
  else sidebar.classList.toggle('collapsed');
  syncSidebar();
}

function closeSidebar() {
  sidebar.classList.remove('open');
  syncSidebar();
}

sidebarToggle.addEventListener('click', toggleSidebar);
sidebarClose.addEventListener('click', closeSidebar);
sidebarBackdrop.addEventListener('click', closeSidebar);
sidebar.querySelectorAll('a[href^="#"]').forEach(link => link.addEventListener('click', closeSidebar));
mobileSidebar.addEventListener('change', closeSidebar);
updateRoute();

/* ─── Dashboard Uptime ─── */
let dashboardSessionSeconds = 0;
let lastServerUptimeReceived = null;
let lastServerUptimeTimestamp = null;

function tickUptime() {
  dashboardSessionSeconds += 1;
  let currentUptime = dashboardSessionSeconds;
  if (lastServerUptimeReceived !== null && lastServerUptimeTimestamp !== null) {
    const elapsedSincePoll = (performance.now() - lastServerUptimeTimestamp) / 1000;
    currentUptime = Math.floor(lastServerUptimeReceived + elapsedSincePoll);
  }
  setMetric('uptime', currentUptime, 's');
}
setInterval(tickUptime, 1000);

/* ─── Status & Telemetry Polling with 4s Timeout (Requirement 1, 2, 3) ─── */
let serverIsSimulated = false;
let lastCheckedTimeString = 'Never';

function setSkeleton(isLoading) {
  const cards = document.querySelectorAll('#edge-server .metric-card');
  for (const c of cards) {
    c.classList.toggle('skeleton', isLoading);
  }
}

function updateModePill(mode) {
  const sidebarBadge = el('mode-badge');
  const topBadge = el('top-mode-badge');
  const cleanMode = mode || 'UNKNOWN';

  let badgeClass = 'mode-badge unknown';
  if (cleanMode === 'REAL_DEVICE') badgeClass = 'mode-badge real';
  else if (cleanMode === 'MAC_LOCAL') badgeClass = 'mode-badge mac';
  else if (cleanMode === 'SIMULATED') badgeClass = 'mode-badge simulated';

  if (sidebarBadge) {
    sidebarBadge.textContent = cleanMode;
    sidebarBadge.className = badgeClass;
  }
  if (topBadge) {
    topBadge.textContent = cleanMode;
    topBadge.className = badgeClass + ' top-badge';
  }
}

let statusPending = false;
let hasFetchedStatus = false;
let isGenerating = false;

function syncGeneratingDots(active) {
  isGenerating = !!active;
  el('sidebar-status-dot')?.classList.toggle('is-generating', isGenerating);
  el('input-status-dot')?.classList.toggle('is-generating', isGenerating);
}

async function refresh() {
  if (statusPending) return;
  statusPending = true;
  const statusDot = el('sidebar-status-dot');
  const inputStatusDot = el('input-status-dot');
  const errorBanner = el('server-error-banner');

  if (statusDot) {
    statusDot.className = 'status-dot checking';
    statusDot.classList.toggle('is-generating', isGenerating);
  }
  setSkeleton(true);
  if (!hasFetchedStatus) {
    setTelemetryMetric('ram', null, 'MiB', true);
    setTelemetryMetric('battery', null, '°C', true);
  }

  // 4s Timeout via AbortController (Requirement 1)
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4000);

  try {
    const response = await fetch('/api/status', { signal: controller.signal });
    if (!response.ok) throw new Error('HTTP ' + response.status + ' response');
    const s = await response.json();

    serverIsSimulated = !!s.simulated;
    lastCheckedTimeString = new Date().toLocaleTimeString();

    if (s.dashboard_uptime_s !== undefined && s.dashboard_uptime_s !== null) {
      lastServerUptimeReceived = s.dashboard_uptime_s;
      lastServerUptimeTimestamp = performance.now();
    }

    hasFetchedStatus = true;
    setErrorChip(s.error_count);
    if (!s.connected) {
      throw new Error(s.error || 'Connection failed to local server backend');
    }

    // Hide error banner on success
    if (errorBanner) errorBanner.hidden = true;

    const executionMode = s.simulated ? 'SIMULATED' : s.execution_mode || 'UNKNOWN';
    updateModePill(executionMode);

    // Sidebar status
    const modelStr = s.connected ? s.model : 'Model unavailable';
    show('model', modelStr);
    const connLabel = s.connected
      ? (s.worker_label ? `Connected · ${s.worker_label}` : 'Connected')
      : 'Disconnected';
    show('connection', connLabel);

    if (statusDot) {
      statusDot.className = 'status-dot ' + (s.simulated ? 'simulated' : (s.connected ? 'online is-connected' : 'offline'));
      statusDot.classList.toggle('is-generating', isGenerating);
    }
    if (inputStatusDot) {
      inputStatusDot.className = 'status-indicator-dot ' + (s.connected ? 'online is-connected' : '');
      inputStatusDot.classList.toggle('is-generating', isGenerating);
    }

    const modeText = el('mode');
    if (modeText) {
      if (s.simulated) {
        modeText.textContent = 'Simulated preview · No device measurements';
      } else if (s.worker_label) {
        modeText.textContent = `${s.worker_label} · ${executionMode}`;
      } else {
        modeText.textContent = 'Live endpoint · ' + (executionMode === 'UNKNOWN' ? 'Mode unverified' : executionMode);
      }
    }

    // AI Server Grouped Metrics (Requirement 3 & 4)
    setMetric('server-connection', s.connected ? 'Connected' : 'Disconnected', '', !s.connected);
    setMetric('server-model', s.connected ? s.model : null, '', !s.connected);
    setMetric('latency', s.connected ? s.latency_s : null, 's');
    setMetric('speed', s.connected ? s.tokens_per_second : null, 'tok/s');

    const snap = s.simulated ? {} : s.device_snapshot || {};
    setTelemetryMetric('ram', snap.available_ram_mb, 'MiB', false);
    setTelemetryMetric('battery', snap.battery_temperature_c, '°C', false);

    const snapNote = el('snapshot');
    if (snapNote) {
      snapNote.textContent = snap.captured_at
        ? `Snapshot: ${snap.source}; ${new Date(snap.captured_at * 1000).toLocaleString()}. Metrics: ${s.metrics}.`
        : `No device telemetry snapshot supplied. Metrics: ${s.metrics || 'unknown'}.`;
    }

  } catch (err) {
    hasFetchedStatus = true;
    serverIsSimulated = false;
    show('snapshot', 'No device telemetry available.');
    lastCheckedTimeString = new Date().toLocaleTimeString();

    // Show Error Banner with retry & start hint (Requirement 1)
    if (errorBanner) {
      errorBanner.hidden = false;
      const errorMeta = el('server-error-meta');
      if (errorMeta) errorMeta.textContent = `Last checked: ${lastCheckedTimeString} · (${err.name === 'AbortError' ? '4s timeout exceeded' : err.message})`;
    }

    updateModePill('UNKNOWN');
    if (statusDot) {
      statusDot.className = 'status-dot offline';
      statusDot.classList.toggle('is-generating', isGenerating);
    }
    if (inputStatusDot) {
      inputStatusDot.className = 'status-indicator-dot';
      inputStatusDot.classList.toggle('is-generating', isGenerating);
    }

    show('model', 'Model unavailable');
    show('connection', 'Disconnected');
    const modeText = el('mode');
    if (modeText) modeText.textContent = 'Server unreachable';

    setMetric('server-connection', 'Offline', '', true);
    setMetric('server-model', null, '', true);
    setMetric('latency', null, 's');
    setMetric('speed', null, 'tok/s');
    setTelemetryMetric('ram', null, 'MiB', false);
    setTelemetryMetric('battery', null, '°C', false);

  } finally {
    clearTimeout(timeoutId);
    statusPending = false;
    setSkeleton(false);
  }
}

const retryBtn = el('server-retry-btn');
if (retryBtn) {
  retryBtn.addEventListener('click', refresh);
}
refresh();
setInterval(refresh, 5000);

/* ─── Flight Recorder History (/api/history) ─── */
let lastFocusedReceipt = '';
function selectedReceipt() {
  const match = location.hash.match(/^#flight-recorder\/([a-f0-9-]{36})$/i);
  return match ? match[1] : '';
}

async function refreshHistory() {
  const target = selectedReceipt();
  if (!target) lastFocusedReceipt = '';
  try {
    const query = target ? '?request_id=' + encodeURIComponent(target) : '';
    const response = await fetch('/api/history' + query);
    if (!response.ok) throw new Error('History unavailable');
    const {events, selected} = await response.json();
    if (target !== selectedReceipt()) return;
    if (selected && !events.some(event => event.request_id === target)) events.unshift(selected);
    const tbody = el('history');
    if (!tbody) return;
    tbody.replaceChildren();
    for (const event of events) {
      const row = document.createElement('tr');
      const cells = [
        new Date(event.timestamp).toLocaleTimeString() + ' · ' + (event.request_id ? event.request_id.slice(0, 8) : ''),
        event.execution_mode || 'UNKNOWN',
        event.model_name || 'Unavailable',
        event.success ? 'Success' : (event.error_type || 'Failed'),
        formatMetric(event.latency_s, 's'),
        formatMetric(event.generation_tokens_per_second, 'tok/s'),
        formatMetric(event.ram_before_mb, 'MiB') + ' / ' + formatMetric(event.ram_after_mb, 'MiB'),
        formatMetric(event.battery_temperature_c, '°C')
      ];
      for (const value of cells) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      row.title = event.request_id || '';
      if (target && event.request_id === target) {
        row.className = 'receipt-selected';
        row.setAttribute('aria-current', 'true');
      }
      tbody.append(row);
    }
    show('history-status', events.length
      ? 'Latest ' + events.length + (events.length === 1 ? ' request' : ' requests')
      : 'No recorded requests yet.');
    if (target) {
      show('history-status', selected ? 'Receipt ' + target : 'Receipt ' + target + ' is not available yet.');
      if (selected && target !== lastFocusedReceipt) {
        tbody.querySelector('.receipt-selected')?.scrollIntoView({block: 'nearest'});
        lastFocusedReceipt = target;
      }
    }
  } catch (error) {
    show('history-status', error.message);
  }
}
const exportBtn = el('export-evidence');
if (exportBtn) {
  exportBtn.addEventListener('click', () => {
    window.location.href = '/api/evidence.' + el('evidence-format').value;
  });
}
window.addEventListener('hashchange', () => {
  if (location.hash.startsWith('#flight-recorder')) refreshHistory();
});
refreshHistory();
setInterval(refreshHistory, 3000);

/* ─── Auto-Tune Polling (/api/auto-tune) ─── */
async function refreshTuning() {
  try {
    const response = await fetch('/api/auto-tune');
    if (!response.ok) throw new Error('Tuning result unavailable');
    const {result} = await response.json();
    const list = el('tune-models');
    if (!list) return;
    list.replaceChildren();

    const existingBar = el('tune-bar-chart');
    if (existingBar) existingBar.remove();

    if (!result) {
      show('tune-status', 'No tuning run yet.');
      return;
    }
    show('tune-status', result.best
      ? result.mode + ' · ' + result.model + ' · context ' + result.context + ' · '
        + result.best.threads + ' threads · ' + (result.best.median_tokens_per_second ? result.best.median_tokens_per_second.toFixed(2) + ' tok/s' : 'Not measured')
      : result.mode + ' · No measured winner.');

    if (result.best && typeof result.best.median_tokens_per_second === 'number') {
      const barWrap = document.createElement('div');
      barWrap.id = 'tune-bar-chart';
      barWrap.className = 'tune-bar-container';
      const speed = result.best.median_tokens_per_second || 0;
      const meta = document.createElement('div');
      meta.className = 'tune-bar-meta';
      const threads = document.createElement('span');
      threads.textContent = 'Optimal CPU threads: ' + result.best.threads;
      const measuredSpeed = document.createElement('strong');
      measuredSpeed.textContent = formatMetric(speed, 'tok/s');
      meta.append(threads, measuredSpeed);
      barWrap.append(meta);
      if (speed > 0) {
        const track = document.createElement('div');
        track.className = 'tune-bar-track';
        const fill = document.createElement('div');
        fill.className = 'tune-bar-fill';
        fill.style.width = '100%';
        track.append(fill);
        barWrap.append(track);
      }
      list.before(barWrap);
    }

    for (const model of (result.recommendations || [])) {
      const item = document.createElement('li');
      const estimate = model.fits_estimate === null ? 'RAM unavailable'
        : model.fits_estimate ? 'passes RAM estimate' : 'below RAM estimate';
      item.textContent = model.profile + (model.experimental ? ' (experimental)' : '')
        + ' · context ' + model.context + ' · ' + estimate;
      list.append(item);
    }
  } catch (error) {
    show('tune-status', error.message);
  }
}
refreshTuning();
setInterval(refreshTuning, 5000);

/* ─── Models Catalog (/api/model-profiles) ─── */
async function loadModelProfiles() {
  try {
    const response = await fetch('/api/model-profiles');
    if (!response.ok) throw new Error('Model profiles unavailable');
    const catalogue = await response.json();
    const container = el('model-profiles');
    if (!container) return;
    container.replaceChildren();
    const labels = {'qwen3-1.7b': 'Qwen3 1.7B', 'qwen2.5-3b': 'Qwen2.5 3B Instruct', 'qwen3-4b': 'Qwen3 4B'};
    for (const [id, profile] of Object.entries(catalogue.models || {})) {
      const card = document.createElement('details');
      card.className = 'model-card';
      card.open = id === catalogue.default;
      const summary = document.createElement('summary');
      const name = document.createElement('span');
      name.textContent = labels[id] || id;
      const meta = document.createElement('span');
      meta.className = 'mode-badge';
      meta.textContent = profile.quantization + ' · ' + (profile.size / 1e9).toFixed(2) + ' GB';
      summary.append(name, meta);
      const detail = document.createElement('p');
      detail.textContent = profile.runtime;
      const context = document.createElement('p');
      context.textContent = 'Recommended context ' + profile.recommended_context + ' · ' + profile.license;
      card.append(summary, detail, context);
      container.append(card);
    }
    show('catalogue-status', '');
  } catch (e) {
    show('catalogue-status', e.message);
  }
}
loadModelProfiles();

/* ─── Lightweight Markdown Renderer (Escaped & Safe) ─── */
function escapeHtml(str) {
  const div = document.createElement('div');
  div.textContent = str;
  return div.innerHTML;
}

function escapeMarkdownHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function renderInlineMarkdown(escapedText) {
  const codeSpans = [];
  let text = escapedText.replace(/`([^`]+)`/g, (_, code) => {
    const idx = codeSpans.length;
    codeSpans.push(`<code>${code}</code>`);
    return `\u0000CODE_${idx}\u0000`;
  });

  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
    return `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  });
  text = text.replace(/\*\*([^*]+?)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/(^|[^*])\*([^*]+?)\*(?!\*)/g, '$1<em>$2</em>');

  return text.replace(/\u0000CODE_(\d+)\u0000/g, (_, idx) => codeSpans[Number(idx)] || '');
}

function renderMarkdown(raw) {
  if (!raw) return '';
  const lines = String(raw).replace(/\r\n/g, '\n').split('\n');
  const codeBlocks = [];
  const processedLines = [];

  for (let i = 0; i < lines.length; i += 1) {
    const fenceMatch = lines[i].match(/^```([a-zA-Z0-9_-]*)\s*$/);
    if (fenceMatch) {
      const lang = escapeMarkdownHtml(fenceMatch[1] || 'text');
      const codeLines = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        codeLines.push(lines[i]);
        i += 1;
      }
      const idx = codeBlocks.length;
      const escapedCode = escapeMarkdownHtml(codeLines.join('\n').replace(/\n+$/, ''));
      codeBlocks.push(
        `<pre><div class="code-header"><span>${lang}</span><button class="mini-btn copy-code-btn" type="button">Copy</button></div><code>${escapedCode}</code></pre>`
      );
      processedLines.push(`\u0000BLOCK_${idx}\u0000`);
    } else {
      processedLines.push(lines[i]);
    }
  }

  const out = [];
  let para = [];
  let quote = [];
  let listStack = [];

  const flushPara = () => {
    if (!para.length) return;
    out.push(`<p>${para.map(l => renderInlineMarkdown(escapeMarkdownHtml(l))).join('<br>')}</p>`);
    para = [];
  };

  const flushQuote = () => {
    if (!quote.length) return;
    out.push(`<blockquote><p>${quote.map(l => renderInlineMarkdown(escapeMarkdownHtml(l))).join('<br>')}</p></blockquote>`);
    quote = [];
  };

  const closeLists = (targetDepth = 0) => {
    while (listStack.length > targetDepth) {
      const top = listStack.pop();
      if (top.openLi) out.push('</li>');
      out.push(`</${top.tag}>`);
    }
  };

  for (const line of processedLines) {
    const trimmed = line.trim();
    const blockMatch = trimmed.match(/^\u0000BLOCK_(\d+)\u0000$/);
    if (blockMatch) {
      flushPara();
      flushQuote();
      closeLists(0);
      out.push(codeBlocks[Number(blockMatch[1])] || '');
      continue;
    }
    if (!trimmed) {
      flushPara();
      flushQuote();
      closeLists(0);
      continue;
    }

    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      flushPara();
      flushQuote();
      closeLists(0);
      const level = headingMatch[1].length;
      out.push(`<h${level}>${renderInlineMarkdown(escapeMarkdownHtml(headingMatch[2].trim()))}</h${level}>`);
      continue;
    }

    if (/^(?:---+|\*\*\*+|___+)\s*$/.test(trimmed)) {
      flushPara();
      flushQuote();
      closeLists(0);
      out.push('<hr>');
      continue;
    }

    const quoteMatch = line.match(/^>\s?(.*)$/);
    if (quoteMatch) {
      flushPara();
      closeLists(0);
      quote.push(quoteMatch[1]);
      continue;
    }
    flushQuote();

    const listMatch = line.match(/^(\s*)([-*]|\d+\.)\s+(.+)$/);
    if (listMatch) {
      flushPara();
      const indent = listMatch[1].length;
      const tag = /^\d+\./.test(listMatch[2]) ? 'ol' : 'ul';
      const targetDepth = indent >= 2 && listStack.length >= 1 ? 2 : 1;

      if (listStack.length > targetDepth) {
        closeLists(targetDepth);
      }
      if (listStack.length < targetDepth) {
        out.push(`<${tag}>`);
        listStack.push({tag, openLi: false});
      } else if (listStack[listStack.length - 1].tag !== tag) {
        closeLists(targetDepth - 1);
        out.push(`<${tag}>`);
        listStack.push({tag, openLi: false});
      }

      const current = listStack[listStack.length - 1];
      if (current.openLi) out.push('</li>');
      out.push(`<li>${renderInlineMarkdown(escapeMarkdownHtml(listMatch[3]))}`);
      current.openLi = true;
      continue;
    }

    closeLists(0);
    para.push(line);
  }

  flushPara();
  flushQuote();
  closeLists(0);
  return out.join('');
}

/* ─── Chat Sessions & Sidebar Empty State (Requirement 6) ─── */
function renderSessionsList() {
  const container = el('recent-chats');
  const clearBtn = el('clear-chats-btn');
  if (!container) return;
  container.replaceChildren();

  // Hide or show "Clear all chats" (Requirement 6)
  if (clearBtn) {
    clearBtn.hidden = chatSessions.length === 0;
  }

  // "No chats yet" empty-state (Requirement 6)
  if (!chatSessions.length) {
    const emptyNotice = document.createElement('div');
    emptyNotice.className = 'chat-empty-msg';
    emptyNotice.textContent = 'No chats yet';
    container.append(emptyNotice);
    return;
  }

  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterdayStart = todayStart - 86400000;

  const groups = {
    'Today': [],
    'Yesterday': [],
    'Earlier': []
  };

  for (const session of chatSessions) {
    const time = session.created_at || Date.now();
    if (time >= todayStart) {
      groups['Today'].push(session);
    } else if (time >= yesterdayStart) {
      groups['Yesterday'].push(session);
    } else {
      groups['Earlier'].push(session);
    }
  }

  for (const [groupName, groupSessions] of Object.entries(groups)) {
    if (!groupSessions.length) continue;
    const header = document.createElement('div');
    header.className = 'chat-group-title';
    header.textContent = groupName;
    container.append(header);

    for (const session of groupSessions) {
      const item = document.createElement('div');
      item.className = 'chat-item' + (session.id === currentSessionId ? ' active' : '');
      item.setAttribute('role', 'listitem');

      const title = document.createElement('button');
      title.type = 'button';
      title.className = 'chat-item-title';
      title.textContent = session.title || 'Untitled conversation';

      const actions = document.createElement('div');
      actions.className = 'chat-item-actions';

      const renameBtn = document.createElement('button');
      renameBtn.className = 'chat-item-btn';
      renameBtn.innerHTML = '✎';
      renameBtn.title = 'Rename chat';
      renameBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const newTitle = prompt('Rename chat:', session.title || '');
        if (newTitle && newTitle.trim()) {
          session.title = newTitle.trim();
          renderSessionsList();
        }
      });

      const del = document.createElement('button');
      del.className = 'chat-item-btn';
      del.innerHTML = '✕';
      del.title = 'Delete chat';
      del.addEventListener('click', (e) => {
        e.stopPropagation();
        deleteSession(session.id);
      });

      actions.append(renameBtn, del);
      item.append(title, actions);
      title.addEventListener('click', () => loadSession(session.id));
      container.append(item);
    }
  }
}

function openChat(exchanges) {
  if (location.hash !== '#home') location.hash = '#home';
  updateRoute();
  clearDraft();
  userScrolledUp = false;
  jumpLatestBtn.hidden = true;
  renderSessionsList();
  renderExchanges(exchanges);
}

function loadSession(id) {
  const session = chatSessions.find(s => s.id === id);
  if (!session) return;
  currentSessionId = id;
  openChat(session.exchanges);
}

function startNewChat() {
  currentSessionId = null;
  openChat([]);
  promptInput.focus();
}

function deleteSession(id) {
  chatSessions = chatSessions.filter(session => session.id !== id);
  if (currentSessionId === id) {
    currentSessionId = null;
    clearDraft();
    renderExchanges([]);
  }
  renderSessionsList();
}

function clearAllChats() {
  if (chatSessions.length && confirm('Clear all chats in this tab? This cannot be undone.')) {
    chatSessions = [];
    currentSessionId = null;
    clearDraft();
    renderSessionsList();
    renderExchanges([]);
  }
}

el('clear-chats-btn').addEventListener('click', clearAllChats);
el('new-chat-btn').addEventListener('click', startNewChat);

function renderExchanges(exchanges) {
  const emptyState = el('empty-state');
  const container = el('exchanges-container');
  if (!container) return;
  container.replaceChildren();

  if (!exchanges || !exchanges.length) {
    if (emptyState) emptyState.hidden = false;
    return;
  }
  if (emptyState) emptyState.hidden = true;

  for (const ex of exchanges) {
    container.append(createExchangeElement(ex));
  }
  scrollToBottom();
}

const replyNodes = new WeakMap();

function selectedReply(exchange) {
  return exchange.versions[exchange.selected];
}

function createExchangeElement(ex) {
  const reply = selectedReply(ex);
  const turn = document.createElement('div');
  turn.className = 'exchange-turn';

  // User Row
  const userRow = document.createElement('div');
  userRow.className = 'user-row';
  const userBubble = document.createElement('div');
  userBubble.className = 'user-bubble';
  userBubble.textContent = ex.prompt;

  const userActions = document.createElement('div');
  userActions.className = 'turn-actions';
  const editBtn = document.createElement('button');
  editBtn.className = 'mini-btn';
  editBtn.textContent = 'Edit';
  editBtn.addEventListener('click', () => {
    const input = el('prompt');
    if (input) {
      input.value = ex.prompt;
      adjustTextareaHeight(input);
      input.focus();
    }
  });
  userActions.append(editBtn);
  userRow.append(userBubble, userActions);

  // AI Row
  const aiRow = document.createElement('div');
  aiRow.className = 'ai-row';

  const threadLine = document.createElement('div');
  threadLine.className = 'thread-line';

  const avatar = document.createElement('div');
  avatar.className = 'ai-avatar' + (reply.generating ? ' pulsing' : '');
  avatar.textContent = 'AI';

  const content = document.createElement('div');
  content.className = 'ai-content';

  const markdown = document.createElement('div');
  markdown.className = 'ai-markdown';
  replyNodes.set(reply, markdown);
  if (reply.generating && !reply.answer) {
    markdown.innerHTML = `
      <div class="newtons-cradle" role="status" aria-label="Thinking…">
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
      </div>
    `;
  } else if (reply.generating) {
    markdown.classList.add('live-reply');
    markdown.innerHTML = renderMarkdown(reply.answer);
  } else {
    markdown.innerHTML = renderMarkdown(reply.answer);
  }

  markdown.querySelectorAll('.copy-code-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const code = btn.closest('pre').querySelector('code').textContent;
      navigator.clipboard.writeText(code).then(() => {
        btn.textContent = 'Copied!';
        setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
      });
    });
  });

  const meta = document.createElement('div');
  meta.className = 'turn-meta';

  if (reply.simulated) {
    const simBadge = document.createElement('span');
    simBadge.className = 'mode-badge simulated';
    simBadge.textContent = 'SIMULATED';
    meta.append(simBadge);
  }
  if (reply.status) {
    const status = document.createElement('span');
    status.textContent = reply.status;
    meta.append(status);
  }

  const actions = document.createElement('div');
  actions.className = 'turn-actions';
  const copyBtn = document.createElement('button');
  copyBtn.className = 'mini-btn';
  copyBtn.textContent = 'Copy';
  copyBtn.addEventListener('click', () => {
    navigator.clipboard.writeText(reply.answer).then(() => {
      copyBtn.textContent = 'Copied!';
      setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
    });
  });

  if (ex.versions.length > 1) {
    const select = document.createElement('select');
    select.className = 'reply-version';
    select.setAttribute('aria-label', 'Response version');
    ex.versions.forEach((_, index) => {
      select.add(new Option(`Response ${index + 1} of ${ex.versions.length}`, index));
    });
    select.value = ex.selected;
    select.disabled = reply.generating;
    select.addEventListener('change', () => {
      ex.selected = Number(select.value);
      const replacement = createExchangeElement(ex);
      turn.replaceWith(replacement);
      replacement.querySelector('.reply-version')?.focus();
    });
    actions.append(select);
  }

  if (!reply.generating) {
    if (reply.answer) actions.append(copyBtn);
    const retryBtn = document.createElement('button');
    retryBtn.className = 'mini-btn';
    retryBtn.textContent = 'Retry';
    retryBtn.addEventListener('click', () => handleSendPrompt(ex.prompt, ex));
    actions.append(retryBtn);
    meta.append(replyDetails(reply));
  }
  meta.append(actions);
  content.append(markdown, meta);
  aiRow.append(threadLine, avatar, content);
  turn.append(userRow, aiRow);
  return turn;
}

function replyDetails(reply) {
  const details = document.createElement('details');
  details.className = 'reply-details';
  details.open = !!reply.detailsOpen;
  details.addEventListener('toggle', () => { reply.detailsOpen = details.open; });
  const summary = document.createElement('summary');
  summary.textContent = 'Details';
  const rows = document.createElement('dl');
  const workerLabel = reply.workerSerial
    ? `${reply.workerSerial}${reply.simulated ? ' (SIMULATED)' : ''}`
    : null;
  const detailRows = [
    ['Model', reply.model || 'Unavailable'],
    ['Time', new Date(reply.timestamp).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})],
    ['Latency', formatMetric(reply.latency, 's')],
    ['Generation speed', formatMetric(reply.speed, 'tok/s')],
  ];
  if (workerLabel) detailRows.splice(1, 0, ['Worker', workerLabel]);
  for (const [label, value] of detailRows) {
    const term = document.createElement('dt');
    const description = document.createElement('dd');
    term.textContent = label;
    description.textContent = value;
    rows.append(term, description);
  }
  details.append(summary, rows);
  if (reply.requestId) {
    const link = document.createElement('a');
    link.href = '#flight-recorder/' + encodeURIComponent(reply.requestId);
    link.textContent = 'View Flight Recorder receipt';
    details.append(link);
  }
  return details;
}

/* ─── Smart Scroll to Bottom ─── */
const chatFeed = el('chat-feed');
const jumpLatestBtn = el('jump-latest-btn');
let userScrolledUp = false;

if (chatFeed) {
  chatFeed.addEventListener('scroll', () => {
    const fromBottom = chatFeed.scrollHeight - chatFeed.scrollTop - chatFeed.clientHeight;
    userScrolledUp = fromBottom > 100;
    if (jumpLatestBtn) jumpLatestBtn.hidden = !userScrolledUp;
  });
}
function scrollToBottom() {
  if (chatFeed && !userScrolledUp) {
    chatFeed.scrollTop = chatFeed.scrollHeight;
  }
}
if (jumpLatestBtn) {
  jumpLatestBtn.addEventListener('click', () => {
    if (chatFeed) {
      chatFeed.scrollTop = chatFeed.scrollHeight;
      jumpLatestBtn.hidden = true;
      userScrolledUp = false;
    }
  });
}

/* ─── Suggestion Chips ─── */
document.querySelectorAll('.suggestion-chip').forEach(chip => {
  chip.addEventListener('click', () => {
    const promptInput = el('prompt');
    if (promptInput) {
      promptInput.value = chip.dataset.prompt;
      promptInput.focus();
      adjustTextareaHeight(promptInput);
    }
  });
});

/* ─── Auto-growing Textarea ─── */
const promptInput = el('prompt');
function adjustTextareaHeight(textarea) {
  if (!textarea) return;
  textarea.style.height = 'auto';
  textarea.style.height = Math.min(textarea.scrollHeight, 180) + 'px';
}
if (promptInput) {
  promptInput.addEventListener('input', () => adjustTextareaHeight(promptInput));
  promptInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      el('chat').requestSubmit();
    }
  });
}

function clearDraft() {
  promptInput.value = '';
  adjustTextareaHeight(promptInput);
}

const clearPromptBtn = el('clear-prompt');
if (clearPromptBtn) {
  clearPromptBtn.addEventListener('click', () => {
    if (promptInput) {
      clearDraft();
      promptInput.focus();
    }
  });
}

/* ─── Prompt Submission ─── */
async function readReply(response, onEvent) {
  const contentType = (response.headers.get('content-type') || '').toLowerCase();
  if (contentType.includes('application/json')) {
    const data = await response.json();
    const text = data.choices?.[0]?.message?.content ?? data.content ?? '';
    if (text) onEvent({type: 'delta', text});
    onEvent({type: 'final', ...data});
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = '';
  let finished = false;
  try {
    if (contentType.includes('text/event-stream')) {
      let lastMeta = {};
      while (true) {
        const {done, value} = await reader.read();
        if (done) break;
        pending += decoder.decode(value, {stream: true}).replace(/\r\n/g, '\n');
        let frameEnd;
        while ((frameEnd = pending.indexOf('\n\n')) !== -1) {
          const frame = pending.slice(0, frameEnd);
          pending = pending.slice(frameEnd + 2);
          for (const rawLine of frame.split('\n')) {
            if (!rawLine.startsWith('data:')) continue;
            const payload = rawLine.slice(5).trim();
            if (!payload) continue;
            if (payload === '[DONE]') {
              finished = true;
              onEvent({type: 'final', ...lastMeta});
              continue;
            }
            const chunk = JSON.parse(payload);
            const deltaText = chunk.choices?.[0]?.delta?.content;
            if (deltaText) onEvent({type: 'delta', text: deltaText});
            if (chunk.error || chunk.worker_serial || chunk.timings || chunk.receipt || chunk.model) {
              lastMeta = {...lastMeta, ...chunk};
            }
          }
        }
      }
      if (!finished) {
        if (Object.keys(lastMeta).length) {
          onEvent({type: 'final', ...lastMeta});
          finished = true;
        } else {
          throw new Error('Connection ended before the reply finished.');
        }
      }
      return;
    }

    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      pending += decoder.decode(value, {stream: true});
      let lineEnd;
      while ((lineEnd = pending.indexOf('\n')) !== -1) {
        const line = pending.slice(0, lineEnd);
        pending = pending.slice(lineEnd + 1);
        if (!line) continue;
        const event = JSON.parse(line);
        onEvent(event);
        if (event.type === 'final') finished = true;
      }
    }
    if (!finished) throw new Error('Connection ended before the reply finished.');
  } finally {
    reader.releaseLock();
  }
}

function recentContext(exchanges, prompt) {
  const encoder = new TextEncoder();
  const decoder = new TextDecoder();
  const decode = bytes => decoder.decode(bytes).replace(/\uFFFD$/, '');
  let budget = Math.min(512, 640 - encoder.encode(prompt).length);
  const history = [];
  for (let i = exchanges.length - 1; i >= 0 && history.length < 3 && budget >= 32; i -= 1) {
    const exchange = exchanges[i];
    const reply = selectedReply(exchange);
    if (!reply.completed || !reply.answer) continue;
    let user = encoder.encode(exchange.prompt);
    let assistant = encoder.encode(reply.answer);
    if (user.length + assistant.length > budget) {
      if (history.length) break;
      user = user.slice(0, budget >> 1);
      assistant = assistant.slice(0, budget - user.length);
    }
    budget -= user.length + assistant.length;
    const turn = {user: decode(user), assistant: decode(assistant)};
    if (turn.user.trim() && turn.assistant.trim()) history.unshift(turn);
  }
  return history;
}

const stopBtn = el('stop');
stopBtn.addEventListener('click', () => currentAbortController?.abort('stopped'));

async function handleSendPrompt(promptText, retry = null) {
  if (!promptText?.trim() || currentAbortController) return;

  let session = chatSessions.find(s => s.id === currentSessionId);
  if (!session) {
    session = {
      id: crypto.randomUUID(),
      title: promptText.slice(0, 36) + (promptText.length > 36 ? '…' : ''),
      created_at: Date.now(),
      exchanges: []
    };
    currentSessionId = session.id;
    chatSessions.unshift(session);
  }

  const index = retry ? session.exchanges.indexOf(retry) : session.exchanges.length;
  if (index < 0) return;
  const context = recentContext(session.exchanges.slice(0, index), promptText);

  const exchange = retry || {prompt: promptText, versions: [], selected: 0};
  const model = el('model').textContent;
  const reply = {answer: '', generating: true, simulated: serverIsSimulated, timestamp: Date.now(),
    model: model === 'Model unavailable' ? null : model};
  exchange.versions.push(reply);
  exchange.selected = exchange.versions.length - 1;
  if (!retry) session.exchanges.push(exchange);
  renderSessionsList();
  if (!retry) userScrolledUp = false;
  renderExchanges(session.exchanges);
  if (!retry) clearDraft();

  const controller = new AbortController();
  currentAbortController = controller;
  const sendBtn = el('send');
  sendBtn.disabled = true;
  sendBtn.hidden = true;
  stopBtn.hidden = false;
  const timeoutId = setTimeout(() => controller.abort('timed out'), CHAT_TIMEOUT_MS);

  let rafId = null;
  const scheduleRender = () => {
    if (rafId !== null) return;
    rafId = requestAnimationFrame(() => {
      rafId = null;
      const node = replyNodes.get(reply);
      if (currentSessionId === session.id && node?.isConnected) {
        node.classList.add('live-reply');
        node.innerHTML = renderMarkdown(reply.answer);
        scrollToBottom();
      }
    });
  };

  syncGeneratingDots(true);
  try {
    const response = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({prompt: promptText, history: context, stream: true, alternate: !!retry, max_tokens: 256}),
      signal: controller.signal
    });

    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || 'Server error occurred');
    }
    await readReply(response, event => {
      if (event.type === 'start') reply.requestId = event.request_id;
      else if (event.type === 'delta') {
        reply.answer += event.text;
        scheduleRender();
      } else if (event.type === 'final') {
        reply.simulated = !!event.simulated;
        if (event.model) reply.model = event.model;
        if (event.worker_serial) reply.workerSerial = event.worker_serial;
        reply.speed = event.timings?.predicted_per_second;
        reply.latency = event.latency_s;
        if (event.receipt) reply.requestId = event.receipt.request_id;
        if (event.error) throw new Error(event.error);
        reply.completed = true;
        if (!reply.answer) reply.status = 'No response text returned.';
      }
    });
  } catch (error) {
    if (controller.signal.reason === 'stopped') reply.status = 'Stopped';
    else if (controller.signal.reason === 'timed out') reply.status = 'No response within 2 minutes.';
    else reply.status = 'Error: ' + error.message;
  } finally {
    if (rafId !== null) cancelAnimationFrame(rafId);
    syncGeneratingDots(false);
    clearTimeout(timeoutId);
    reply.generating = false;
    const node = replyNodes.get(reply);
    if (node?.isConnected) node.classList.remove('live-reply');
    currentAbortController = null;
    stopBtn.hidden = true;
    sendBtn.hidden = false;
    sendBtn.disabled = false;
    if (currentSessionId === session.id) renderExchanges(session.exchanges);
    await Promise.all([refresh(), refreshHistory()]);
  }
}

const chatForm = el('chat');
if (chatForm) {
  chatForm.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = promptInput ? promptInput.value.trim() : '';
    handleSendPrompt(text);
  });
}

/* ─── Command Palette (Cmd+K / Ctrl+K) ─── */
const cmdDialog = el('command-palette');
const cmdInput = el('cmd-input');
const cmdPill = el('cmd-k-trigger');
const commands = [...document.querySelectorAll('.cmd-item')];

function filterCommands() {
  const query = cmdInput.value.trim().toLowerCase();
  for (const button of commands) button.hidden = !button.textContent.toLowerCase().includes(query);
}

cmdInput.addEventListener('input', filterCommands);
cmdInput.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.isComposing) commands.find(button => !button.hidden)?.click();
});

function openCommandPalette() {
  if (cmdDialog) {
    cmdDialog.showModal();
    if (cmdInput) {
      cmdInput.value = '';
      filterCommands();
      cmdInput.focus();
    }
  }
}
function closeCommandPalette() {
  if (cmdDialog && cmdDialog.open) cmdDialog.close();
}
if (cmdPill) cmdPill.addEventListener('click', openCommandPalette);

window.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    openCommandPalette();
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'b') {
    e.preventDefault();
    toggleSidebar();
  }
  if (e.key === 'Escape') {
    closeCommandPalette();
    closeSidebar();
  }
});

if (cmdDialog) {
  cmdDialog.addEventListener('click', (e) => {
    if (e.target === cmdDialog) closeCommandPalette();
  });
}

commands.forEach(btn => {
  btn.addEventListener('click', () => {
    const cmd = btn.dataset.cmd;
    closeCommandPalette();
    if (cmd === 'new-chat') {
      startNewChat();
    } else if (cmd === 'goto-server') {
      location.hash = '#edge-server';
    } else if (cmd === 'goto-recorder') {
      location.hash = '#flight-recorder';
    } else if (cmd === 'goto-autotune') {
      location.hash = '#auto-tune';
    } else if (cmd === 'goto-models') {
      location.hash = '#models';
    } else if (cmd === 'goto-cluster') {
      location.hash = '#cluster';
    } else if (cmd === 'toggle-theme') {
      const nextTheme = currentThemePreference === 'light' ? 'system' : (currentThemePreference === 'system' ? 'dark' : 'light');
      applyTheme(nextTheme);
    } else if (cmd === 'clear-chats') {
      clearAllChats();
    }
  });
});

/* ─── Info Dialog ─── */
const infoBtn = el('info-btn');
const infoDialog = el('info-dialog');
const infoClose = el('info-dialog-close');
if (infoBtn && infoDialog) {
  infoBtn.addEventListener('click', () => infoDialog.showModal());
}
if (infoClose && infoDialog) {
  infoClose.addEventListener('click', () => infoDialog.close());
}
if (infoDialog) {
  infoDialog.addEventListener('click', (e) => {
    if (e.target === infoDialog) infoDialog.close();
  });
}

/* ─── Initialize the recent-chat list ─── */
renderSessionsList();

/* ─── Cluster Command Center ─── */
async function clusterApi(path, method = 'GET', payload = null) {
  const opts = { method, headers: {} };
  if (payload !== null) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(payload);
  }
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || 'Cluster request failed');
  return data;
}

function renderCluster(snap) {
  if (!el('cluster-available-count')) return;
  el('cluster-available-count').textContent = String(snap.counts.available);
  el('cluster-selected-count').textContent = String(snap.counts.selected);
  el('cluster-workers-count').textContent = String(snap.counts.active_workers);
  el('cluster-mode').textContent = snap.simulated ? `${snap.mode} (SIMULATED)` : snap.mode;

  const statusMsg = el('cluster-status-msg');
  if (statusMsg) {
    statusMsg.textContent = snap.last_event || `Discovered ${snap.counts.available} device(s).`;
  }

  const selectedSet = new Set(snap.selected_ids || []);
  const excludedSet = new Set(snap.excluded_ids || []);
  const provisions = snap.provisions || {};
  const list = el('cluster-device-list');
  list.replaceChildren();

  if (!snap.available_devices.length) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = 'No Android devices discovered. Connect phones via ADB or add mock phones to test.';
    list.appendChild(empty);
  } else {
    for (const dev of snap.available_devices) {
      const compat = (snap.compatibility && snap.compatibility[dev.device_id]) || { eligible: false, reasons: [] };
      const isSelected = selectedSet.has(dev.device_id);
      const isExcluded = excludedSet.has(dev.device_id);

      const card = document.createElement('div');
      card.className = 'cluster-device-card';
      card.setAttribute('role', 'listitem');

      const header = document.createElement('div');
      header.className = 'cluster-device-header';

      const labelWrap = document.createElement('label');
      labelWrap.className = 'cluster-checkbox-label';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.checked = isSelected;
      cb.disabled = isExcluded;
      cb.addEventListener('change', () => {
        clusterApi('/api/cluster/select', 'POST', {
          action: cb.checked ? 'select' : 'deselect',
          device_id: dev.device_id,
        }).then(renderCluster).catch(err => { statusMsg.textContent = err.message; });
      });

      const title = document.createElement('strong');
      title.textContent = `${dev.label} (${dev.device_id})`;
      labelWrap.append(cb, title);

      const badges = document.createElement('div');
      badges.className = 'cluster-badges';
      const statusBadge = document.createElement('span');
      statusBadge.className = `mode-badge ${compat.eligible ? 'real' : 'sim'}`;
      statusBadge.textContent = isExcluded ? 'EXCLUDED' : (compat.eligible ? 'COMPATIBLE' : 'INELIGIBLE');
      const sourceBadge = document.createElement('span');
      sourceBadge.className = 'mode-badge';
      sourceBadge.textContent = dev.simulated ? 'SIMULATED' : dev.transport.toUpperCase();
      badges.append(sourceBadge, statusBadge);

      const exBtn = document.createElement('button');
      exBtn.type = 'button';
      exBtn.className = 'secondary-btn';
      exBtn.textContent = isExcluded ? 'Include' : 'Exclude';
      exBtn.addEventListener('click', () => {
        clusterApi('/api/cluster/select', 'POST', {
          action: isExcluded ? 'include' : 'exclude',
          device_id: dev.device_id,
        }).then(renderCluster).catch(err => { statusMsg.textContent = err.message; });
      });
      badges.appendChild(exBtn);

      header.append(labelWrap, badges);

      const details = document.createElement('div');
      details.className = 'cluster-device-details muted';
      const ramText = dev.available_ram_mb != null ? `${dev.available_ram_mb}/${dev.total_ram_mb ?? '?'} MiB RAM` : 'RAM unknown';
      const cpuText = dev.cpu_cores != null ? `${dev.cpu_cores} cores (score ${dev.cpu_score ?? '?'})` : 'CPU unknown';
      const bwText = dev.bandwidth_mbps != null ? `${dev.bandwidth_mbps} Mbps` : 'BW unknown';
      details.textContent = `${dev.architecture} · ${dev.status} · ${ramText} · ${cpuText} · ${bwText}`;

      const prov = provisions[dev.device_id];
      if (prov) {
        const provBadge = document.createElement('span');
        const badgeTone = prov.stage === 'READY'
          ? 'real'
          : ((prov.stage === 'FAILED' || prov.stage === 'BOOTSTRAP_FAILED') ? 'sim' : '');
        provBadge.className = `mode-badge ${badgeTone}`;
        provBadge.textContent = prov.stage;
        badges.appendChild(provBadge);
      }

      card.append(header, details);
      if (prov) {
        const provLine = document.createElement('div');
        const isErr = prov.stage === 'FAILED' || prov.stage === 'BOOTSTRAP_FAILED';
        provLine.className = isErr ? 'cluster-compat-warn' : 'muted';
        if (prov.stage === 'AWAITING_BOOTSTRAP') {
          provLine.className = 'muted cluster-progress-line';
          provLine.textContent = 'Setting up this device automatically…';
        } else {
          const msgText = (prov.message || prov.stage).replace(/\s+at\s+https?:\/\/\S+$/i, '');
          provLine.append(document.createTextNode(msgText));
          if (prov.base_url && !isErr) {
            provLine.append(document.createTextNode(' · '));
            const apiLink = document.createElement('a');
            apiLink.href = `${prov.base_url}/health`;
            apiLink.target = '_blank';
            apiLink.rel = 'noopener noreferrer';
            apiLink.textContent = `API: ${prov.base_url}/health`;
            provLine.appendChild(apiLink);
          }
        }
        card.appendChild(provLine);
      }
      if (!compat.eligible && compat.reasons.length) {
        const warn = document.createElement('div');
        warn.className = 'cluster-compat-warn';
        warn.textContent = compat.reasons.join(' ');
        card.appendChild(warn);
      }
      list.appendChild(card);
    }
  }

  const bsBox = el('cluster-bootstrap-box');
  if (bsBox) {
    const failedBootstrap = Object.values(provisions).filter(
      p => p.stage === 'BOOTSTRAP_FAILED' && p.bootstrap_command
    );
    bsBox.replaceChildren();
    bsBox.hidden = failedBootstrap.length === 0;
    for (const p of failedBootstrap) {
      const row = document.createElement('div');
      row.className = 'cluster-bootstrap-row';
      const label = document.createElement('span');
      label.textContent =
        `We couldn't set ${p.serial} up automatically. Copy this one-time command and paste it into Termux on the phone:`;
      const code = document.createElement('code');
      code.textContent = p.bootstrap_command;
      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'secondary-btn';
      copyBtn.textContent = 'Copy';
      copyBtn.addEventListener('click', () => {
        if (navigator.clipboard) navigator.clipboard.writeText(p.bootstrap_command);
        copyBtn.textContent = 'Copied';
      });
      row.append(label, code, copyBtn);
      bsBox.appendChild(row);
      if (p.error) {
        const reasonEl = document.createElement('div');
        reasonEl.className = 'muted';
        reasonEl.textContent = `Reason: ${p.error}`;
        bsBox.appendChild(reasonEl);
      }
    }
  }

  const lockBadge = el('cluster-lock-badge');
  if (lockBadge) lockBadge.hidden = !snap.inference_active;
  window.__clusterInferenceActive = !!snap.inference_active;

  const openChatBtn = el('cluster-open-chat');
  if (openChatBtn) {
    openChatBtn.hidden = !snap.ready_for_chat;
    if (snap.chat_base_url) {
      openChatBtn.title = `Ready at ${snap.chat_base_url}`;
    }
  }
  const openBrowserBtn = el('cluster-open-browser');
  if (openBrowserBtn) {
    openBrowserBtn.hidden = !snap.ready_for_chat;
  }

  const planEl = el('cluster-plan');
  planEl.replaceChildren();
  if (snap.plan) {
    const p = snap.plan;
    const summary = document.createElement('p');
    const m = p.metrics;
    summary.textContent = m && m.worker_count
      ? `Plan (${p.model_name}, ctx ${p.context}): ${m.worker_count} worker(s) · ${m.model_capacity_mb} MiB capacity (${m.fits_model ? 'fits' : 'insufficient'}) · Prefill ${m.prefill_tps} tok/s · Decode ${m.decode_tps} tok/s · Latency ${m.single_stream_latency_s}s · Aggregate ${m.aggregate_throughput_tps} tok/s`
      : `Plan (${p.model_name}, ctx ${p.context}): no eligible workers scheduled.`;
    planEl.appendChild(summary);
    for (const rec of p.recommendations || []) {
      const note = document.createElement('p');
      note.className = 'muted';
      note.textContent = `• ${rec}`;
      planEl.appendChild(note);
    }
  }

  const workersEl = el('cluster-workers-list');
  workersEl.replaceChildren();
  if (!snap.active_workers.length) {
    const none = document.createElement('p');
    none.className = 'muted';
    none.textContent = 'No active workers. Select devices above and click "Form / Reconfigure Cluster".';
    workersEl.appendChild(none);
  } else {
    for (const w of snap.active_workers) {
      const row = document.createElement('div');
      row.className = 'cluster-worker-row';
      const info = document.createElement('span');
      info.append(
        document.createTextNode(
          `${w.label} (${w.device_id}) — ${w.status} · ${(w.partition_ratio * 100).toFixed(1)}% · ${w.allocated_ram_mb} MiB`
        )
      );
      if (w.base_url) {
        info.append(document.createTextNode(' · '));
        const apiLink = document.createElement('a');
        apiLink.href = `${w.base_url}/health`;
        apiLink.target = '_blank';
        apiLink.rel = 'noopener noreferrer';
        apiLink.textContent = `API: ${w.base_url}/health`;
        info.appendChild(apiLink);
      }
      const actions = document.createElement('div');
      actions.className = 'cluster-btn-group';
      for (const [act, label] of [['stop', 'Stop'], ['restart', 'Restart'], ['remove', 'Remove']]) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'secondary-btn';
        b.textContent = label;
        b.addEventListener('click', () => {
          let stopInf = false;
          if (act === 'remove' && window.__clusterInferenceActive) {
            if (!window.confirm('Inference is currently active. Stop active inference and remove this worker?')) return;
            stopInf = true;
          }
          clusterApi('/api/cluster/worker', 'POST', { action: act, device_id: w.device_id, stop_inference: stopInf })
            .then(renderCluster)
            .catch(err => { statusMsg.textContent = err.message; });
        });
        actions.appendChild(b);
      }
      row.append(info, actions);
      workersEl.appendChild(row);
    }
  }
}

async function refreshCluster() {
  try {
    const snap = await clusterApi('/api/cluster');
    renderCluster(snap);
  } catch (err) {
    const msg = el('cluster-status-msg');
    if (msg) msg.textContent = err.message;
  }
}

function formatGgufSize(sizeMb) {
  if (sizeMb >= 1024) return `${(sizeMb / 1024).toFixed(2)} GB`;
  return `${Math.round(sizeMb)} MiB`;
}

async function refreshClusterModels() {
  const select = el('cluster-model');
  if (!select) return;
  try {
    const data = await clusterApi('/api/models/local');
    const prevValue = select.value;
    select.replaceChildren();

    const presetGroup = document.createElement('optgroup');
    presetGroup.label = 'Built-in Presets';
    for (const [id, info] of Object.entries(data.presets || {})) {
      const opt = document.createElement('option');
      opt.value = id;
      opt.textContent = `${id} (${info.quantization || 'Q4_K_M'})`;
      presetGroup.appendChild(opt);
    }
    select.appendChild(presetGroup);

    const locals = data.local_models || [];
    const savedLocals = locals.filter(m => m.source === 'custom');
    const scannedLocals = locals.filter(m => m.source !== 'custom');

    const savedGroup = document.createElement('optgroup');
    savedGroup.label = 'Saved Local Models';
    if (!savedLocals.length) {
      const noneSaved = document.createElement('option');
      noneSaved.value = '';
      noneSaved.disabled = true;
      noneSaved.textContent = 'No saved models yet — click + Add Model';
      savedGroup.appendChild(noneSaved);
    } else {
      for (const m of savedLocals) {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.dataset.path = m.path;
        opt.textContent = `${m.name} (${formatGgufSize(m.size_mb)}, ~${m.estimated_ram_mb} MiB RAM)`;
        savedGroup.appendChild(opt);
      }
    }
    select.appendChild(savedGroup);

    const localGroup = document.createElement('optgroup');
    localGroup.label = 'Auto-Scanned (~/Models)';
    if (!scannedLocals.length) {
      const noneOpt = document.createElement('option');
      noneOpt.value = '';
      noneOpt.disabled = true;
      noneOpt.textContent = 'No .gguf files found in ~/Models';
      localGroup.appendChild(noneOpt);
    } else {
      for (const m of scannedLocals) {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.dataset.path = m.path;
        opt.textContent = `${m.name} (${formatGgufSize(m.size_mb)}, ~${m.estimated_ram_mb} MiB RAM)`;
        localGroup.appendChild(opt);
      }
    }
    select.appendChild(localGroup);

    if (prevValue && [...select.options].some(o => o.value === prevValue)) {
      select.value = prevValue;
    }
  } catch {
    // Keep existing static options if local model scan fails.
  }
}

function bindClusterControls() {
  const bind = (id, fn) => { const b = el(id); if (b) b.addEventListener('click', fn); };
  const handle = (promise) => promise.then(renderCluster).catch(err => {
    const msg = el('cluster-status-msg');
    if (msg) msg.textContent = err.message;
  });
  bind('cluster-refresh', () => Promise.all([
    handle(clusterApi('/api/cluster/refresh', 'POST', {})),
    refreshClusterModels(),
  ]));
  bind('cluster-select-all', () => handle(clusterApi('/api/cluster/select', 'POST', { action: 'all' })));
  bind('cluster-deselect-all', () => handle(clusterApi('/api/cluster/select', 'POST', { action: 'deselect_all' })));
  bind('cluster-select-none', () => handle(clusterApi('/api/cluster/select', 'POST', { action: 'none' })));
  bind('cluster-auto-select', () => handle(clusterApi('/api/cluster/select', 'POST', {
    action: 'auto',
    model: el('cluster-model')?.value,
    context: Number(el('cluster-context')?.value || 1024),
  })));
  bind('cluster-add-mock', () => handle(clusterApi('/api/cluster/mock', 'POST', { action: 'add', count: 1 })));
  bind('cluster-form-btn', () => {
    let stopInf = false;
    if (window.__clusterInferenceActive) {
      if (!window.confirm('Inference is currently active. Stop active inference and reconfigure the cluster?')) return;
      stopInf = true;
    }
    return handle(clusterApi('/api/cluster/form', 'POST', {
      model: el('cluster-model')?.value,
      model_path: el('cluster-model-path')?.value?.trim() || null,
      context: Number(el('cluster-context')?.value || 1024),
      stop_inference: stopInf,
    }));
  });
  bind('cluster-open-chat', () => { location.hash = '#home'; });
  bind('cluster-open-browser', () => {
    const chatUrl = `${window.location.origin}/?view=chat`;
    clusterApi('/api/desktop/open-chat', 'POST', { chat_url: chatUrl }).catch(() => {
      window.open(chatUrl, '_blank', 'noopener');
    });
  });
  bind('cluster-recalc-btn', () => handle(clusterApi('/api/cluster/worker', 'POST', {
    action: 'recalculate',
    model: el('cluster-model')?.value,
    model_path: el('cluster-model-path')?.value?.trim() || '',
    context: Number(el('cluster-context')?.value || 1024),
  })));
  bind('cluster-browse-gguf', () => {
    clusterApi('/api/desktop/pick-gguf', 'POST', {}).then(res => {
      const pathInput = el('cluster-model-path');
      if (res.path && pathInput) {
        pathInput.value = res.path;
        return handle(clusterApi('/api/cluster/worker', 'POST', {
          action: 'recalculate',
          model: el('cluster-model')?.value,
          model_path: res.path,
          context: Number(el('cluster-context')?.value || 1024),
        }));
      }
      const msg = el('cluster-status-msg');
      if (msg && !res.cancelled) msg.textContent = 'File picker unavailable in this environment; enter the GGUF path manually.';
    }).catch(err => {
      const msg = el('cluster-status-msg');
      if (msg) msg.textContent = err.message;
    });
  });
  const addPanel = el('cluster-add-model-panel');
  const addErr = el('cluster-add-model-error');
  const addInput = el('cluster-add-model-path');
  bind('cluster-toggle-add-model', () => {
    if (!addPanel) return;
    addPanel.hidden = !addPanel.hidden;
    if (!addPanel.hidden && addInput) addInput.focus();
  });
  bind('cluster-add-model-browse', () => {
    clusterApi('/api/desktop/pick-gguf', 'POST', {}).then(res => {
      if (res.path && addInput) {
        addInput.value = res.path;
        if (addErr) addErr.hidden = true;
      } else if (addErr && !res.cancelled) {
        addErr.textContent = 'File picker unavailable; paste the full .gguf path above.';
        addErr.hidden = false;
      }
    }).catch(err => {
      if (addErr) {
        addErr.textContent = err.message;
        addErr.hidden = false;
      }
    });
  });
  bind('cluster-add-model-submit', async () => {
    if (!addInput) return;
    if (addErr) addErr.hidden = true;
    try {
      const res = await clusterApi('/api/models/local', 'POST', { path: addInput.value });
      await refreshClusterModels();
      const select = el('cluster-model');
      const pathInput = el('cluster-model-path');
      if (res.model && select) {
        select.value = res.model.id;
      }
      if (res.model && pathInput) {
        pathInput.value = res.model.path;
      }
      if (addPanel) addPanel.hidden = true;
      await handle(clusterApi('/api/cluster/worker', 'POST', {
        action: 'recalculate',
        model: res.model?.id || select?.value,
        model_path: res.model?.path || '',
        context: Number(el('cluster-context')?.value || 1024),
      }));
    } catch (err) {
      if (addErr) {
        addErr.textContent = err.message;
        addErr.hidden = false;
      }
    }
  });
  const modelSelect = el('cluster-model');
  if (modelSelect) {
    modelSelect.addEventListener('change', () => {
      const selectedOpt = modelSelect.selectedOptions[0];
      const pathInput = el('cluster-model-path');
      if (pathInput) {
        pathInput.value = selectedOpt?.dataset?.path || '';
      }
      handle(clusterApi('/api/cluster/worker', 'POST', {
        action: 'recalculate',
        model: modelSelect.value,
        model_path: pathInput?.value?.trim() || '',
        context: Number(el('cluster-context')?.value || 1024),
      }));
    });
  }
  bind('cluster-rebalance-btn', () => {
    let stopInf = false;
    if (window.__clusterInferenceActive) {
      if (!window.confirm('Inference is currently active. Stop active inference and rebalance the cluster?')) return;
      stopInf = true;
    }
    return handle(clusterApi('/api/cluster/worker', 'POST', { action: 'rebalance', stop_inference: stopInf }));
  });
}
bindClusterControls();
refreshClusterModels();

const IN_PROGRESS_STAGES = new Set([
  'PENDING', 'VERIFYING_LOCAL', 'PACKAGING', 'PUSHING_ARCHIVE',
  'PUSHING_MODEL', 'STARTING_WORKER', 'FORWARDING_PORT',
  'AWAITING_BOOTSTRAP', 'HEALTH_CHECKING',
]);
let clusterFastPoll = null;
function syncClusterPolling(snap) {
  const active = Object.values(snap?.provisions || {}).some(p => IN_PROGRESS_STAGES.has(p.stage));
  if (active && !clusterFastPoll) {
    clusterFastPoll = setInterval(() => {
      if (location.hash === '#cluster') refreshCluster();
    }, 1500);
  } else if (!active && clusterFastPoll) {
    clearInterval(clusterFastPoll);
    clusterFastPoll = null;
  }
}
const _origRenderCluster = renderCluster;
renderCluster = function (snap) {
  _origRenderCluster(snap);
  syncClusterPolling(snap);
};
setInterval(() => {
  if (location.hash === '#cluster' && !clusterFastPoll) refreshCluster();
}, 4000);

/* ─── Multi-Phone RPC Cluster UI ─── */
let rpcBearerToken = null;
let rpcDevicesCache = [];
let rpcMacMemory = { safe_mib: 0, avail_mib: 0, total_mib: 0 };
let rpcModelsCache = [];
let rpcPollTimer = null;

async function getRpcBearerToken() {
  if (rpcBearerToken) return rpcBearerToken;
  const res = await fetch('/api/session-token', { cache: 'no-store' });
  if (!res.ok) throw new Error('Unable to obtain local session token');
  const data = await res.json();
  rpcBearerToken = data.token;
  return rpcBearerToken;
}

async function rpcApi(path, method = 'GET', body = null) {
  const token = await getRpcBearerToken();
  const opts = {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
    },
  };
  if (body !== null) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function updateRpcRamMeter() {
  const fill = el('rpc-ram-meter-fill');
  const label = el('rpc-ram-meter-text');
  if (!fill || !label) return;

  const checkedSerials = new Set(
    [...document.querySelectorAll('.rpc-dev-check:checked')].map(cb => cb.value)
  );
  const includeMac = Boolean(el('rpc-include-mac-gpu')?.checked);
  let safeMib = includeMac ? (rpcMacMemory.safe_mib || 0) : 0;
  for (const dev of rpcDevicesCache) {
    if (checkedSerials.has(dev.serial) && !dev.insufficient_ram) {
      safeMib += dev.safe_ram_mib || 0;
    }
  }

  const selOpt = el('rpc-model-select')?.selectedOptions[0];
  const modelMib = Number(selOpt?.dataset?.sizeMib || 0);
  const reqMib = modelMib > 0 ? modelMib + 600 + 450 : 0;
  const pct = safeMib > 0 ? Math.min(100, Math.round((reqMib / safeMib) * 100)) : 0;
  fill.style.width = `${pct}%`;
  fill.classList.toggle('over', reqMib > safeMib && safeMib > 0);
  label.textContent = `${reqMib} MiB req / ${safeMib} MiB safe`;
}

function renderRpcDevices() {
  const list = el('rpc-device-list');
  if (!list) return;
  list.replaceChildren();

  const includeMac = Boolean(el('rpc-include-mac-gpu')?.checked);
  const checked = rpcDevicesCache.filter(d => !d.insufficient_ram);
  let totalSafe = includeMac ? (rpcMacMemory.safe_mib || 0) : 0;
  for (const d of checked) totalSafe += d.safe_ram_mib || 0;

  if (includeMac) {
    const macRow = document.createElement('div');
    macRow.className = 'cluster-device-card';
    const pct = totalSafe > 0 ? Math.round(((rpcMacMemory.safe_mib || 0) / totalSafe) * 100) : 0;
    macRow.textContent = `MTL0 · Mac GPU · Safe ${rpcMacMemory.safe_mib || 0} MiB · Split ${pct}%`;
    list.appendChild(macRow);
  }

  rpcDevicesCache.forEach((dev, idx) => {
    const card = document.createElement('div');
    card.className = 'cluster-device-card';
    card.setAttribute('role', 'listitem');

    const header = document.createElement('div');
    header.className = 'cluster-device-header';

    const label = document.createElement('label');
    label.className = 'cluster-checkbox-label';
    const cb = document.createElement('input');
    cb.type = 'checkbox';
    cb.className = 'rpc-dev-check';
    cb.value = dev.serial;
    cb.disabled = Boolean(dev.insufficient_ram);
    cb.checked = !dev.insufficient_ram;
    if (dev.insufficient_ram) {
      cb.title = dev.reason || 'Insufficient safe RAM (< 512 MiB)';
    }
    cb.addEventListener('change', updateRpcRamMeter);

    const name = document.createElement('strong');
    name.textContent = `${dev.model} (${dev.serial})`;
    label.append(cb, name);

    const badges = document.createElement('div');
    badges.className = 'cluster-badges';

    const rpcBadge = document.createElement('span');
    rpcBadge.className = 'mode-badge';
    rpcBadge.textContent = `RPC${idx}`;
    badges.appendChild(rpcBadge);

    const dot = document.createElement('span');
    dot.className = 'rpc-ready-dot' + (dev.remote_port ? ' online' : '');
    dot.title = dev.remote_port ? `Worker listening on ${dev.remote_port}` : 'Worker not started';
    badges.appendChild(dot);

    header.append(label, badges);

    const meta = document.createElement('div');
    meta.className = 'muted';
    const pct = !dev.insufficient_ram && totalSafe > 0
      ? Math.round(((dev.safe_ram_mib || 0) / totalSafe) * 100)
      : 0;
    const storageWarn = dev.free_storage_mib !== null && dev.free_storage_mib < 4096
      ? ` · Low storage (${dev.free_storage_mib} MiB < 4096 MiB)`
      : (dev.free_storage_mib !== null ? ` · Storage ${dev.free_storage_mib} MiB` : '');
    meta.textContent = `Avail ${dev.mem_available_mib} MiB · Safe ${dev.safe_ram_mib} MiB · Split ${pct}%${storageWarn}`;

    card.append(header, meta);
    list.appendChild(card);
  });
  updateRpcRamMeter();
}

function renderRpcModels() {
  const select = el('rpc-model-select');
  const kvBadge = el('rpc-kv-badge');
  if (!select) return;
  select.replaceChildren();
  for (const m of rpcModelsCache) {
    const opt = document.createElement('option');
    opt.value = m.path;
    opt.textContent = `${m.name} (${m.size_mib} MiB, ${m.kind})`;
    opt.disabled = !m.launchable;
    if (!m.launchable && m.reason) opt.title = m.reason;
    opt.dataset.sizeMib = String(m.size_mib || 0);
    opt.dataset.kvMode = m.kv_estimate_mode || 'exact';
    select.appendChild(opt);
  }
  const sel = select.selectedOptions[0];
  if (kvBadge) {
    const mode = sel?.dataset?.kvMode;
    kvBadge.hidden = !(mode === 'conservative' || mode === 'flat_fallback');
    kvBadge.textContent = mode === 'conservative' ? 'conservative KV' : 'approximate KV';
  }
  updateRpcRamMeter();
}

async function refreshRpcClusterData() {
  try {
    const [devData, modData, stData] = await Promise.all([
      rpcApi('/api/cluster/devices'),
      rpcApi('/api/cluster/models'),
      rpcApi('/api/cluster/status'),
    ]);
    rpcDevicesCache = devData.devices || [];
    rpcMacMemory = devData.mac_memory || { safe_mib: 0 };
    rpcModelsCache = modData.models || [];
    renderRpcDevices();
    renderRpcModels();
    renderRpcStatus(stData);
  } catch (err) {
    const errBox = el('rpc-error-box');
    if (errBox) {
      errBox.textContent = err.message;
      errBox.hidden = false;
    }
  }
}

let prevRpcState = null;

function renderRpcStatus(st) {
  const statusEl = el('rpc-status-text');
  const errBox = el('rpc-error-box');
  const banner = el('rpc-commit-banner');
  const badge = el('rpc-active-badge');
  if (banner) {
    if (st.commit_override) {
      banner.textContent = `Commit override active (${st.commit_override}): Mac and phones must run matching commit.`;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }
  if (badge) badge.hidden = !st.rpc_active;
  if (statusEl) {
    const nPhones = (st.topology || []).length;
    if (st.state === 'loading_tensors') {
      statusEl.textContent = `Uploading tensors across ${nPhones} phone(s)… (${st.elapsed_s}s, attempt ${st.attempt})`;
    } else if (st.state === 'ready') {
      statusEl.textContent = `Ready (${st.elapsed_s}s, attempt ${st.attempt})`;
    } else {
      statusEl.textContent = `${st.state || 'idle'}`;
    }
  }
  if (errBox) {
    if (st.state === 'error' && st.error) {
      errBox.textContent = st.error;
      errBox.hidden = false;
    } else {
      errBox.hidden = true;
    }
  }

  const transitioned = st.state !== prevRpcState;
  prevRpcState = st.state;
  if (transitioned && (st.state === 'ready' || st.state === 'idle')) {
    refresh();
  }

  if (st.state === 'ready' && rpcPollTimer) {
    clearInterval(rpcPollTimer);
    rpcPollTimer = null;
    location.hash = '#home';
  }
}

function bindRpcClusterControls() {
  const modeSingle = el('mode-single-btn');
  const modeRpc = el('mode-rpc-btn');
  const rpcPanel = el('rpc-cluster-panel');
  const singlePanel = el('single-phone-panel');
  if (!modeSingle || !modeRpc || !rpcPanel || !singlePanel) return;

  modeSingle.addEventListener('click', () => {
    modeSingle.classList.add('active');
    modeSingle.setAttribute('aria-selected', 'true');
    modeRpc.classList.remove('active');
    modeRpc.setAttribute('aria-selected', 'false');
    rpcPanel.hidden = true;
    singlePanel.hidden = false;
  });

  modeRpc.addEventListener('click', () => {
    modeRpc.classList.add('active');
    modeRpc.setAttribute('aria-selected', 'true');
    modeSingle.classList.remove('active');
    modeSingle.setAttribute('aria-selected', 'false');
    rpcPanel.hidden = false;
    singlePanel.hidden = true;
    refreshRpcClusterData();
  });

  el('rpc-refresh-btn')?.addEventListener('click', refreshRpcClusterData);
  el('rpc-include-mac-gpu')?.addEventListener('change', renderRpcDevices);
  el('rpc-model-select')?.addEventListener('change', () => {
    const kvBadge = el('rpc-kv-badge');
    const sel = el('rpc-model-select')?.selectedOptions[0];
    if (kvBadge) {
      const mode = sel?.dataset?.kvMode;
      kvBadge.hidden = !(mode === 'conservative' || mode === 'flat_fallback');
    }
    updateRpcRamMeter();
  });

  el('rpc-push-btn')?.addEventListener('click', async () => {
    const first = [...document.querySelectorAll('.rpc-dev-check:checked')][0]?.value || rpcDevicesCache[0]?.serial;
    if (!first) return;
    try {
      const res = await rpcApi('/api/cluster/push-worker', 'POST', { serial: first });
      const box = el('rpc-push-box');
      if (el('rpc-usb-cmd')) el('rpc-usb-cmd').textContent = res.usb_command || '';
      if (el('rpc-net-cmd')) el('rpc-net-cmd').textContent = res.network_command || '';
      if (box) box.hidden = false;
    } catch (err) {
      const errBox = el('rpc-error-box');
      if (errBox) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      }
    }
  });

  el('rpc-copy-usb')?.addEventListener('click', () => {
    navigator.clipboard?.writeText(el('rpc-usb-cmd')?.textContent || '');
  });
  el('rpc-copy-net')?.addEventListener('click', () => {
    navigator.clipboard?.writeText(el('rpc-net-cmd')?.textContent || '');
  });

  el('rpc-start-btn')?.addEventListener('click', async () => {
    const serials = [...document.querySelectorAll('.rpc-dev-check:checked')].map(c => c.value);
    const modelPath = el('rpc-model-select')?.value || '';
    const ctxSize = Number(el('rpc-ctx-select')?.value || 2048);
    const includeMac = Boolean(el('rpc-include-mac-gpu')?.checked);
    try {
      const st = await rpcApi('/api/cluster/start', 'POST', {
        model_path: modelPath,
        serials,
        ctx_size: ctxSize,
        include_mac_gpu: includeMac,
      });
      renderRpcStatus(st);
      if (!rpcPollTimer) {
        rpcPollTimer = setInterval(async () => {
          try {
            const cur = await rpcApi('/api/cluster/status');
            renderRpcStatus(cur);
            if (cur.state === 'error' || cur.state === 'idle') {
              clearInterval(rpcPollTimer);
              rpcPollTimer = null;
            }
          } catch (_) {}
        }, 1200);
      }
    } catch (err) {
      const errBox = el('rpc-error-box');
      if (errBox) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      }
    }
  });

  el('rpc-stop-btn')?.addEventListener('click', async () => {
    if (rpcPollTimer) {
      clearInterval(rpcPollTimer);
      rpcPollTimer = null;
    }
    try {
      const st = await rpcApi('/api/cluster/stop', 'POST', {});
      renderRpcStatus(st);
    } catch (_) {}
  });
}
bindRpcClusterControls();
