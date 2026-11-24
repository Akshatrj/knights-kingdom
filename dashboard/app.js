const el = id => document.getElementById(id);
const show = (id, value) => { const node = el(id); if (node) node.textContent = value; };
const number = (value, unit) => typeof value === 'number' && !isNaN(value) ? value.toFixed(2) + ' ' + unit : 'Not measured';

/* ─── State & Storage ─── */
let currentSessionId = null;
let currentAbortController = null;
const STORAGE_KEY = 'junkyard_chats_v1';

function getStoredSessions() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch (_) {
    return [];
  }
}

function saveStoredSessions(sessions) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
  } catch (_) {}
}

/* ─── Theme Management (Uiverse.io Switch) ─── */
const themeCheckbox = el('theme-checkbox');
const themeStatusText = el('theme-status-text');

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  try {
    localStorage.setItem('theme', theme);
    localStorage.setItem('junkyard_theme', theme);
  } catch (_) {}
  if (themeCheckbox) {
    themeCheckbox.checked = theme === 'light';
  }
  if (themeStatusText) {
    themeStatusText.textContent = theme === 'light' ? 'Light mode' : 'Dark mode';
  }
}

function initTheme() {
  try {
    const saved = localStorage.getItem('theme') || localStorage.getItem('junkyard_theme');
    const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    const initial = saved || (prefersDark ? 'dark' : 'light');
    applyTheme(initial);
  } catch (_) {
    applyTheme('light');
  }

  if (themeCheckbox) {
    themeCheckbox.addEventListener('change', () => {
      applyTheme(themeCheckbox.checked ? 'light' : 'dark');
    });
  }
}
initTheme();

/* ─── Navigation & Hash Routing ─── */
const screens = [...document.querySelectorAll('.screen')];
const navItems = [...document.querySelectorAll('.tools-nav .nav-item')];

function updateRoute() {
  let hash = location.hash.slice(1);
  // Rule 5: #prompt-lab must NOT 404: redirect it to #home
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
    item.classList.toggle('active', targetHash === activeScreen.id);
  }

  const topTitle = el('top-bar-title');
  if (topTitle) {
    if (activeScreen.id === 'home') topTitle.textContent = 'Chat';
    else if (activeScreen.id === 'edge-server') topTitle.textContent = 'Edge Server';
    else if (activeScreen.id === 'flight-recorder') topTitle.textContent = 'Flight Recorder';
    else if (activeScreen.id === 'auto-tune') topTitle.textContent = 'Edge Auto-Tune';
    else if (activeScreen.id === 'models') topTitle.textContent = 'Models Catalog';
  }

  closeSidebar();
  window.scrollTo(0, 0);
}
window.addEventListener('hashchange', updateRoute);
updateRoute();

/* ─── Mobile Sidebar Drawer ─── */
const sidebar = el('sidebar');
const sidebarBackdrop = el('sidebar-backdrop');
const sidebarToggle = el('sidebar-toggle');
const sidebarClose = el('sidebar-close');

function toggleSidebar() {
  sidebar.classList.toggle('open');
  sidebarBackdrop.classList.toggle('active');
}
function closeSidebar() {
  sidebar.classList.remove('open');
  sidebarBackdrop.classList.remove('active');
}
if (sidebarToggle) sidebarToggle.addEventListener('click', toggleSidebar);
if (sidebarClose) sidebarClose.addEventListener('click', closeSidebar);
if (sidebarBackdrop) sidebarBackdrop.addEventListener('click', closeSidebar);

/* ─── Telemetry & Server Polling (/api/status) ─── */
let serverConnected = false;
let serverIsSimulated = false;

async function refresh() {
  try {
    const response = await fetch('/api/status');
    if (!response.ok) throw new Error('Dashboard status unavailable');
    const s = await response.json();
    serverConnected = !!s.connected;
    serverIsSimulated = !!s.simulated;

    const connectionStr = s.connected ? 'Connected' : 'Disconnected';
    const modelStr = s.connected ? s.model : 'Model unavailable';
    const modeStr = !s.connected ? 'Server disconnected'
      : s.simulated ? 'Simulated preview · No device measurements'
      : 'Live endpoint · Hardware unverified';

    show('connection', connectionStr);
    show('server-connection', connectionStr);
    show('mode', modeStr);
    show('server-mode', modeStr);
    show('model', modelStr);
    show('server-model', modelStr);

    const statusDot = el('sidebar-status-dot');
    const inputStatusDot = el('input-status-dot');
    if (statusDot) {
      statusDot.className = 'status-dot ' + (s.connected ? (s.simulated ? 'simulated' : 'online') : '');
    }
    if (inputStatusDot) {
      inputStatusDot.className = 'status-indicator-dot ' + (s.connected ? 'online' : '');
    }

    const modeBadge = el('mode-badge');
    const topModeBadge = el('top-mode-badge');
    const modeText = !s.connected ? 'OFFLINE' : (s.simulated ? 'SIMULATED' : 'REAL_DEVICE');
    const badgeClass = 'mode-badge ' + (!s.connected ? '' : (s.simulated ? 'simulated' : 'real'));
    if (modeBadge) {
      modeBadge.textContent = modeText;
      modeBadge.className = badgeClass;
    }
    if (topModeBadge) {
      topModeBadge.textContent = modeText;
      topModeBadge.className = badgeClass + ' top-badge';
    }

    const simWarn = el('simulated-warning');
    if (simWarn) simWarn.hidden = !s.simulated;

    const promptInput = el('prompt');
    const sendBtn = el('send');
    if (!s.connected) {
      if (promptInput) promptInput.placeholder = 'Server disconnected. Check connection in Edge Server…';
    } else {
      if (promptInput) promptInput.placeholder = 'Ask anything... (Enter to send, Shift+Enter for newline)';
    }

    show('latency', number(s.connected ? s.latency_s : null, 's'));
    show('speed', number(s.connected ? s.tokens_per_second : null, 'tok/s'));
    show('uptime', number(s.dashboard_uptime_s, 's'));
    show('errors', s.error_count);

    const t = s.device_snapshot || {};
    show('ram', number(t.available_ram_mb, 'MiB'));
    show('battery', number(t.battery_temperature_c, '°C'));
    show('snapshot', t.captured_at ? `Snapshot: ${t.source}; ${new Date(t.captured_at * 1000).toLocaleString()}. Metrics: ${s.metrics}.` : `No device telemetry snapshot supplied. Metrics: ${s.metrics}.`);
  } catch (e) {
    serverConnected = false;
    show('connection', 'Disconnected');
    show('server-connection', 'Disconnected');
    show('mode', e.message);
    show('server-mode', e.message);
  }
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
        event.execution_mode || 'UNVERIFIED',
        event.model_name || 'Unavailable',
        event.success ? 'Success' : (event.error_type || 'Failed'),
        number(event.latency_s, 's'),
        number(event.generation_tokens_per_second, 'tok/s'),
        number(event.ram_before_mb, 'MiB') + ' / ' + number(event.ram_after_mb, 'MiB'),
        number(event.battery_temperature_c, '°C')
      ];
      for (const value of cells) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      row.title = event.request_id || '';
      tbody.append(row);
    }
    show('history-status', events.length ? 'Latest ' + events.length + ' requests' : 'No recorded requests yet.');
  } catch (error) {
    show('history-status', error.message);
  }
}
el('export-evidence').addEventListener('click', () => {
  window.location.href = '/api/evidence.' + el('evidence-format').value;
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
        + result.best.threads + ' threads · ' + number(result.best.median_tokens_per_second, 'tok/s')
      : result.mode + ' · No measured winner.');

    if (result.best && typeof result.best.median_tokens_per_second === 'number') {
      const barWrap = document.createElement('div');
      barWrap.id = 'tune-bar-chart';
      barWrap.className = 'tune-bar-container';
      const speed = result.best.median_tokens_per_second || 0;
      barWrap.innerHTML = `
        <div class="tune-bar-row">
          <div class="tune-bar-meta">
            <span>Optimal Config: ${result.best.threads} Threads</span>
            <strong>${number(speed, 'tok/s')}</strong>
          </div>
          <div class="tune-bar-track">
            <div class="tune-bar-fill" style="width: ${Math.min(100, Math.max(15, speed * 3))}%;"></div>
          </div>
        </div>
      `;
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

  // Fenced Code blocks ```lang\ncode\n```
  let formatted = escaped.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (match, lang, code) => {
    return `<pre><div class="code-header"><span>${lang || 'text'}</span><button class="mini-btn copy-code-btn" type="button">Copy</button></div><code>${code.trim()}</code></pre>`;
  });

  // Inline code `code`
  formatted = formatted.replace(/`([^`]+)`/g, '<code>$1</code>');

  // Bold & Italics
  formatted = formatted.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  formatted = formatted.replace(/\*([^*]+)\*/g, '<em>$1</em>');

  // Lists (- item)
  formatted = formatted.replace(/^\s*-\s+(.*)$/gm, '<li>$1</li>');
  formatted = formatted.replace(/(<li>.*<\/li>)/s, '<ul>$1</ul>');

  // Paragraphs
  const paras = formatted.split(/\n\n+/).map(p => {
    if (p.startsWith('<pre>') || p.startsWith('<ul>')) return p;
    return `<p>${p.replace(/\n/g, '<br>')}</p>`;
  });

  return paras.join('');
}

/* ─── Chat Sessions & Exchanges ─── */
function renderSessionsList() {
  const container = el('recent-chats');
  if (!container) return;
  const sessions = getStoredSessions();
  container.replaceChildren();

  if (!sessions.length) {
    const emptyNotice = document.createElement('div');
    emptyNotice.className = 'chat-item';
    emptyNotice.style.color = 'var(--muted)';
    emptyNotice.textContent = 'No previous chats';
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

  for (const session of sessions) {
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
      
      const title = document.createElement('span');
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
          saveStoredSessions(sessions);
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
      item.addEventListener('click', () => loadSession(session.id));
      container.append(item);
    }
  }
}

function loadSession(id) {
  const sessions = getStoredSessions();
  const session = sessions.find(s => s.id === id);
  if (!session) return;
  currentSessionId = id;
  renderSessionsList();
  renderExchanges(session.exchanges);
}

function deleteSession(id) {
  let sessions = getStoredSessions();
  sessions = sessions.filter(s => s.id !== id);
  saveStoredSessions(sessions);
  if (currentSessionId === id) {
    currentSessionId = null;
    renderExchanges([]);
  }
  renderSessionsList();
}

function clearAllChats() {
  if (confirm('Clear all local chat history? This cannot be undone.')) {
    saveStoredSessions([]);
    currentSessionId = null;
    renderSessionsList();
    renderExchanges([]);
  }
}
const clearChatsBtn = el('clear-chats-btn');
if (clearChatsBtn) clearChatsBtn.addEventListener('click', clearAllChats);

const newChatBtn = el('new-chat-btn');
if (newChatBtn) {
  newChatBtn.addEventListener('click', () => {
    currentSessionId = null;
    renderSessionsList();
    renderExchanges([]);
    location.hash = '#home';
    el('prompt').focus();
  });
}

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
  markdown.innerHTML = renderMarkdown(ex.answer) + (ex.generating ? '<span class="typing-caret"></span>' : '');

  // Add copy listener on code blocks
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
  speedItem.textContent = number(ex.speed, 'tok/s');

  const latItem = document.createElement('span');
  latItem.className = 'turn-meta-item';
  latItem.textContent = number(ex.latency, 's');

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
    el('prompt').value = ex.prompt;
    handleSendPrompt(ex.prompt);
  });

  actions.append(copyBtn, retryBtn);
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
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      el('chat').requestSubmit();
    }
  });
}

const clearPromptBtn = el('clear-prompt');
if (clearPromptBtn) {
  clearPromptBtn.addEventListener('click', () => {
    if (promptInput) {
      promptInput.value = '';
      adjustTextareaHeight(promptInput);
      promptInput.focus();
    }
  });
}

/* ─── Prompt Submission & Smooth Token Streaming ─── */
async function handleSendPrompt(promptText) {
  if (!promptText || !promptText.trim()) return;
  const sendBtn = el('send');
  const sendIcon = el('send-icon');
  sendBtn.disabled = true;
  if (sendIcon) sendIcon.textContent = '⏳';

  const exchange = {
    id: 'ex_' + Date.now(),
    prompt: promptText,
    answer: '',
    generating: true,
    timestamp: Date.now(),
    model: el('model')?.textContent || 'Local Model',
    speed: null,
    latency: null,
    simulated: serverIsSimulated
  };

  let sessions = getStoredSessions();
  let session = sessions.find(s => s.id === currentSessionId);
  if (!session) {
    session = {
      id: 'sess_' + Date.now(),
      title: promptText.slice(0, 36) + (promptText.length > 36 ? '…' : ''),
      created_at: Date.now(),
      exchanges: []
    };
    currentSessionId = session.id;
    sessions.unshift(session);
  }
  session.exchanges.push(exchange);
  saveStoredSessions(sessions);
  renderSessionsList();
  renderExchanges(session.exchanges);

  promptInput.value = '';
  adjustTextareaHeight(promptInput);

  currentAbortController = new AbortController();

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({prompt: promptText, max_tokens: 256}),
      signal: currentAbortController.signal
    });

    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Server error occurred');

    const fullAnswer = data.answer || 'No response returned.';
    exchange.speed = data.timings ? data.timings.predicted_per_second : null;
    exchange.latency = data.latency_s;
    exchange.simulated = !!data.simulated;
    if (data.model) exchange.model = data.model;

    // Smooth typing stream
    await streamResponseText(fullAnswer, (partial) => {
      exchange.answer = partial;
      renderExchanges(session.exchanges);
    });

  } catch (err) {
    exchange.answer = 'Error: ' + err.message;
  } finally {
    exchange.generating = false;
    currentAbortController = null;
    sendBtn.disabled = false;
    if (sendIcon) sendIcon.textContent = '➤';
    saveStoredSessions(sessions);
    renderExchanges(session.exchanges);
    await Promise.all([refresh(), refreshHistory()]);
  }
}

function streamResponseText(text, onChunk) {
  return new Promise((resolve) => {
    let index = 0;
    const step = Math.max(1, Math.floor(text.length / 40));
    const interval = setInterval(() => {
      index += step;
      if (index >= text.length) {
        clearInterval(interval);
        onChunk(text);
        resolve();
      } else {
        onChunk(text.slice(0, index));
      }
    }, 18);
  });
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

function openCommandPalette() {
  if (cmdDialog) {
    cmdDialog.showModal();
    if (cmdInput) {
      cmdInput.value = '';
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

document.querySelectorAll('.cmd-item').forEach(btn => {
  btn.addEventListener('click', () => {
    const cmd = btn.dataset.cmd;
    closeCommandPalette();
    if (cmd === 'new-chat') {
      currentSessionId = null;
      renderExchanges([]);
      location.hash = '#home';
      promptInput?.focus();
    } else if (cmd === 'goto-server') {
      location.hash = '#edge-server';
    } else if (cmd === 'goto-recorder') {
      location.hash = '#flight-recorder';
    } else if (cmd === 'goto-autotune') {
      location.hash = '#auto-tune';
    } else if (cmd === 'goto-models') {
      location.hash = '#models';
    } else if (cmd === 'toggle-theme') {
      const current = document.documentElement.getAttribute('data-theme') || 'light';
      applyTheme(current === 'light' ? 'dark' : 'light');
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

/* ─── Initialize stored chats on load ─── */
renderSessionsList();
