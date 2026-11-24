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

/* ─── Theme Switch Toggle (Uiverse Shaggy Owl Switch) ─── */
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
let currentThemePreference = 'dark';
try {
  const saved = localStorage.getItem('theme_preference') || localStorage.getItem('theme');
  if (['light', 'dark', 'system'].includes(saved)) currentThemePreference = saved;
} catch (_) {}

function renderTheme() {
  const theme = currentThemePreference === 'system'
    ? (systemTheme.matches ? 'dark' : 'light') : currentThemePreference;
  document.documentElement.dataset.theme = theme;
  el('theme-toggle-checkbox').checked = theme === 'light';
  show('theme-switch-label', theme === 'light' ? 'Light mode' : 'Dark mode');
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
renderTheme();

/* ─── Navigation & Breadcrumbs (Requirement 5) ─── */
const screens = [...document.querySelectorAll('.screen')];
const navItems = [...document.querySelectorAll('.tools-nav .nav-item')];

function updateRoute() {
  let hash = location.hash.slice(1);
  if (hash === 'prompt-lab') {
    location.hash = '#home';
    return;
  }
  const activeScreen = screens.find(s => s.id === hash) || el('home');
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

async function refresh() {
  if (statusPending) return;
  statusPending = true;
  const statusDot = el('sidebar-status-dot');
  const inputStatusDot = el('input-status-dot');
  const errorBanner = el('server-error-banner');

  if (statusDot) statusDot.className = 'status-dot checking';
  setSkeleton(true);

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

    setMetric('errors', s.error_count);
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
    show('connection', s.connected ? 'Connected' : 'Disconnected');

    if (statusDot) {
      statusDot.className = 'status-dot ' + (s.simulated ? 'simulated' : 'online');
    }
    if (inputStatusDot) {
      inputStatusDot.className = 'status-indicator-dot ' + (s.connected ? 'online' : '');
    }

    const modeText = el('mode');
    if (modeText) {
      modeText.textContent = s.simulated ? 'Simulated preview · No device measurements' : 'Live endpoint · ' + (executionMode === 'UNKNOWN' ? 'Mode unverified' : executionMode);
    }

    // AI Server Grouped Metrics (Requirement 3 & 4)
    setMetric('server-connection', s.connected ? 'Connected' : 'Disconnected', '', !s.connected);
    setMetric('server-model', s.connected ? s.model : null, '', !s.connected);
    setMetric('latency', s.connected ? s.latency_s : null, 's');
    setMetric('speed', s.connected ? s.tokens_per_second : null, 'tok/s');

    const snap = s.simulated ? {} : s.device_snapshot || {};
    setMetric('ram', snap.available_ram_mb, 'MiB');
    setMetric('battery', snap.battery_temperature_c, '°C');

    const snapNote = el('snapshot');
    if (snapNote) {
      snapNote.textContent = snap.captured_at
        ? `Snapshot: ${snap.source}; ${new Date(snap.captured_at * 1000).toLocaleString()}. Metrics: ${s.metrics}.`
        : `No device telemetry snapshot supplied. Metrics: ${s.metrics || 'unknown'}.`;
    }

  } catch (err) {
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
    if (statusDot) statusDot.className = 'status-dot offline';
    if (inputStatusDot) inputStatusDot.className = 'status-indicator-dot';

    show('model', 'Model unavailable');
    show('connection', 'Disconnected');
    const modeText = el('mode');
    if (modeText) modeText.textContent = 'Server unreachable';

    setMetric('server-connection', 'Offline', '', true);
    setMetric('server-model', null, '', true);
    setMetric('latency', null, 's');
    setMetric('speed', null, 'tok/s');
    setMetric('ram', null, 'MiB');
    setMetric('battery', null, '°C');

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
async function refreshHistory() {
  try {
    const response = await fetch('/api/history');
    if (!response.ok) throw new Error('History unavailable');
    const {events} = await response.json();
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
      tbody.append(row);
    }
    show('history-status', events.length
      ? 'Latest ' + events.length + (events.length === 1 ? ' request' : ' requests')
      : 'No recorded requests yet.');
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

function renderMarkdown(raw) {
  if (!raw) return '';
  const escaped = escapeHtml(raw);

  let formatted = escaped.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    return `<pre><div class="code-header"><span>${lang || 'text'}</span><button class="mini-btn copy-code-btn" type="button">Copy</button></div><code>${code.trim()}</code></pre>`;
  });

  formatted = formatted.replace(/`([^`]+)`/g, '<code>$1</code>');
  formatted = formatted.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  formatted = formatted.replace(/\*([^*]+)\*/g, '<em>$1</em>');
  formatted = formatted.replace(/^\s*-\s+(.*)$/gm, '<li>$1</li>');
  formatted = formatted.replace(/(<li>.*<\/li>)/s, '<ul>$1</ul>');

  const paras = formatted.split(/\n\n+/).map(p => {
    if (p.startsWith('<pre>') || p.startsWith('<ul>')) return p;
    return `<p>${p.replace(/\n/g, '<br>')}</p>`;
  });

  return paras.join('');
}

/* ─── Recent chats ─── */
const chatSearch = el('chat-search');

function renderSessionsList() {
  const container = el('recent-chats');
  const hasChats = chatSessions.length > 0;
  el('clear-chats-btn').hidden = !hasChats;
  el('chat-search-field').hidden = !hasChats;
  if (!hasChats) chatSearch.value = '';

  const query = chatSearch.value.trim().toLowerCase();
  const matches = chatSessions.filter(session => (session.title || 'Untitled conversation')
    .toLowerCase().includes(query));
  container.replaceChildren();

  const emptyNotice = el('chat-list-message');
  emptyNotice.hidden = matches.length > 0;
  if (!matches.length) {
    emptyNotice.textContent = hasChats ? 'No matching chats' : 'No chats yet';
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

  for (const session of matches) {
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

chatSearch.addEventListener('input', renderSessionsList);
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

function createExchangeElement(ex) {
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
  avatar.className = 'ai-avatar' + (ex.generating ? ' pulsing' : '');
  avatar.textContent = 'AI';

  const content = document.createElement('div');
  content.className = 'ai-content';

  const markdown = document.createElement('div');
  markdown.className = 'ai-markdown';
  if (ex.generating && !ex.answer) {
    markdown.innerHTML = `
      <div class="newtons-cradle" role="status" aria-label="Thinking…">
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
        <div class="newtons-cradle__dot"></div>
      </div>
    `;
  } else {
    markdown.innerHTML = renderMarkdown(ex.answer);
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

  // Meta row
  const meta = document.createElement('div');
  meta.className = 'turn-meta';

  const timeItem = document.createElement('span');
  timeItem.className = 'turn-meta-item';
  timeItem.textContent = ex.timestamp ? new Date(ex.timestamp).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'}) : '';

  const modelItem = document.createElement('span');
  modelItem.className = 'turn-meta-item';
  modelItem.textContent = ex.model || '';

  const speedItem = document.createElement('span');
  speedItem.className = 'turn-meta-item';
  speedItem.textContent = typeof ex.speed === 'number' ? ex.speed.toFixed(2) + ' tok/s' : 'Not measured';

  const latItem = document.createElement('span');
  latItem.className = 'turn-meta-item';
  latItem.textContent = typeof ex.latency === 'number' ? ex.latency.toFixed(2) + ' s' : 'Not measured';

  meta.append(timeItem, modelItem, speedItem, latItem);

  if (ex.simulated) {
    const simBadge = document.createElement('span');
    simBadge.className = 'mode-badge simulated';
    simBadge.textContent = 'SIMULATED';
    meta.append(simBadge);
  }

  const actions = document.createElement('div');
  actions.className = 'turn-actions';

  const copyBtn = document.createElement('button');
  copyBtn.className = 'mini-btn';
  copyBtn.textContent = 'Copy';
  copyBtn.addEventListener('click', () => {
    navigator.clipboard.writeText(ex.answer).then(() => {
      copyBtn.textContent = 'Copied!';
      setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1500);
    });
  });

  const retryBtn = document.createElement('button');
  retryBtn.className = 'mini-btn';
  retryBtn.textContent = 'Retry';
  retryBtn.addEventListener('click', () => {
    handleSendPrompt(ex.prompt);
  });

  if (!ex.generating) {
    if (!ex.failed) actions.append(copyBtn);
    actions.append(retryBtn);
  }
  meta.append(actions);

  content.append(markdown, meta);
  aiRow.append(threadLine, avatar, content);
  turn.append(userRow, aiRow);
  return turn;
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
async function handleSendPrompt(promptText) {
  if (!promptText?.trim() || currentAbortController) return;
  const sendBtn = el('send');
  sendBtn.disabled = true;
  sendBtn.setAttribute('aria-label', 'Sending prompt');

  const exchange = {
    prompt: promptText,
    answer: '',
    generating: true,
    timestamp: Date.now(),
    model: el('model')?.textContent || 'Local Model',
    speed: null,
    latency: null,
    simulated: serverIsSimulated
  };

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
    chatSearch.value = '';
  }
  session.exchanges.push(exchange);
  renderSessionsList();
  userScrolledUp = false;
  renderExchanges(session.exchanges);

  clearDraft();
  currentAbortController = new AbortController();
  const timeoutId = setTimeout(() => currentAbortController.abort(), CHAT_TIMEOUT_MS);

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({prompt: promptText, max_tokens: 256}),
      signal: currentAbortController.signal
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Server error occurred');

    exchange.answer = data.answer || 'No response returned.';
    exchange.speed = data.timings ? data.timings.predicted_per_second : null;
    exchange.latency = data.latency_s;
    exchange.simulated = !!data.simulated;
    if (data.model) exchange.model = data.model;

  } catch (err) {
    exchange.answer = err.name === 'AbortError'
      ? 'No response within 2 minutes. Try a shorter prompt or retry.'
      : 'Error: ' + err.message;
    exchange.failed = true;
  } finally {
    clearTimeout(timeoutId);
    exchange.generating = false;
    currentAbortController = null;
    sendBtn.disabled = false;
    sendBtn.setAttribute('aria-label', 'Send prompt');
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
