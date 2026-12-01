import { marked } from 'marked';
import DOMPurify from 'dompurify';
import {
  detectOS,
  extractSha256,
  formatBytes,
  GITHUB_LATEST_API_URL,
  parseRelease,
  type ParsedRelease,
} from './download-helpers';

const CACHE_KEY = 'junkyard_latest_release_v2';
const CACHE_TTL_MS = 5 * 60 * 1000;

interface CachedRelease {
  fetchedAt: number;
  data: ParsedRelease;
}

function setupPlatforms(): void {
  const tablist = document.querySelector<HTMLElement>('[data-platform-tabs]');
  if (!tablist) return;
  const tabs = Array.from(tablist.querySelectorAll<HTMLButtonElement>('[data-platform]'));
  if (!tabs.length) return;

  const activate = (selected: HTMLButtonElement, focus = false) => {
    for (const tab of tabs) {
      const active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      const panel = document.getElementById(tab.getAttribute('aria-controls') ?? '');
      if (panel) panel.hidden = !active;
    }
    if (focus) selected.focus();
  };

  tabs.forEach((tab, index) => {
    const panel = document.getElementById(tab.getAttribute('aria-controls') ?? '');
    if (panel) {
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tab.id);
      panel.tabIndex = 0;
    }
    tab.addEventListener('click', () => activate(tab));
    tab.addEventListener('keydown', event => {
      const destinations: Record<string, number> = {
        ArrowLeft: (index + tabs.length - 1) % tabs.length,
        ArrowRight: (index + 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      };
      const next = destinations[event.key];
      if (next === undefined) return;
      event.preventDefault();
      activate(tabs[next], true);
    });
  });
  const os = detectOS(navigator.userAgent);
  activate(tabs.find(tab => tab.dataset.platform === os) ?? tabs[0]);
  tablist.hidden = false;
}

function setupInstallerCheck(): void {
  const check = document.querySelector<HTMLElement>('[data-installer-check]');
  const file = document.querySelector<HTMLInputElement>('#installer-file');
  const checksum = document.querySelector<HTMLInputElement>('#installer-checksum');
  const button = document.querySelector<HTMLButtonElement>('#installer-verify');
  const status = document.querySelector<HTMLElement>('#installer-status');
  if (!crypto.subtle || !check || !file || !checksum || !button || !status) return;

  const prompt = 'Your browser checks the file locally.';
  const update = (message: string, state = '') => {
    status.textContent = message;
    status.dataset.state = state;
  };
  let generation = 0;
  const reset = () => {
    generation += 1;
    button.disabled = false;
    update(prompt);
  };
  file.addEventListener('change', reset);
  checksum.addEventListener('input', reset);
  button.addEventListener('click', async () => {
    const installer = file.files?.[0];
    const expected = extractSha256(checksum.value);
    if (!installer || !expected) {
      update(installer ? 'Paste a valid 64-character SHA-256 checksum.' : 'Choose the downloaded DMG file.', 'error');
      (installer ? checksum : file).focus();
      return;
    }

    const request = ++generation;
    button.disabled = true;
    update('Checking SHA-256…');
    try {
      const digest = await crypto.subtle.digest('SHA-256', await installer.arrayBuffer());
      if (generation !== request) return;
      const actual = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
      if (actual === expected) update('Match. The installer checksum is correct.', 'match');
      else update('Checksum mismatch. Compare the file and checksum with the same GitHub release.', 'error');
    } catch {
      if (generation === request) update('Could not read the file. Select it again and retry.', 'error');
    } finally {
      if (generation === request) button.disabled = false;
    }
  });
  check.hidden = false;
}

function renderSanitizedReleaseNotes(markdownText: string): string {
  const rendered = marked.parse(markdownText, { async: false, breaks: true, gfm: true });
  return DOMPurify.sanitize(typeof rendered === 'string' ? rendered : '', {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'style'],
  });
}

function applyReleaseToDom(release: ParsedRelease): void {
  const versionEl = document.getElementById('release-version');
  const sizeEl = document.getElementById('release-size');
  const notesLinkEl = document.getElementById('release-notes-link') as HTMLAnchorElement | null;
  const checksum = document.querySelector<HTMLInputElement>('#installer-checksum');
  const notesBodyEl = document.getElementById('release-notes-body');

  if (versionEl) {
    versionEl.textContent = ` · ${release.tagName}`;
    versionEl.hidden = false;
  }
  const formattedSize = formatBytes(release.dmgSizeBytes);
  if (sizeEl && formattedSize) {
    sizeEl.textContent = ` · ${formattedSize}`;
    sizeEl.hidden = false;
  }
  if (notesLinkEl) notesLinkEl.href = release.htmlUrl;
  if (checksum && !checksum.value && release.sha256) checksum.value = release.sha256;
  if (notesBodyEl && release.body.trim()) {
    notesBodyEl.innerHTML = renderSanitizedReleaseNotes(release.body);
  }
}

function readCachedRelease(): ParsedRelease | null {
  try {
    const raw = sessionStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedRelease;
    if (!parsed || typeof parsed.fetchedAt !== 'number' || !parsed.data) return null;
    if (Date.now() - parsed.fetchedAt > CACHE_TTL_MS) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

function writeCachedRelease(data: ParsedRelease): void {
  try {
    const payload: CachedRelease = { fetchedAt: Date.now(), data };
    sessionStorage.setItem(CACHE_KEY, JSON.stringify(payload));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
}

async function loadLatestRelease(): Promise<void> {
  const cached = readCachedRelease();
  if (cached) {
    applyReleaseToDom(cached);
    return;
  }

  try {
    const response = await fetch(GITHUB_LATEST_API_URL, {
      headers: { Accept: 'application/vnd.github+json' },
    });
    if (!response.ok) return;
    const json: unknown = await response.json();
    const parsed = parseRelease(json);
    if (!parsed) return;
    writeCachedRelease(parsed);
    applyReleaseToDom(parsed);
  } catch {
    // The download and verification links remain available without release metadata.
  }
}

function init(): void {
  setupPlatforms();
  setupInstallerCheck();
  void loadLatestRelease();
}

init();
