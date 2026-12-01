import { marked } from 'marked';
import DOMPurify from 'dompurify';
import {
  detectOS,
  formatBytes,
  GITHUB_LATEST_API_URL,
  parseRelease,
  type DetectedOS,
  type ParsedRelease,
} from './download-helpers';

const CACHE_KEY = 'junkyard_latest_release_v1';
const CACHE_TTL_MS = 5 * 60 * 1000;

interface CachedRelease {
  fetchedAt: number;
  data: ParsedRelease;
}

function orderOsSections(os: DetectedOS): void {
  const container = document.getElementById('os-sections');
  const noteEl = document.getElementById('os-detection-note');
  if (!container) return;

  const macSection = document.getElementById('os-mac');
  const winSection = document.getElementById('os-windows');
  const linuxSection = document.getElementById('os-linux');

  const labels: Record<DetectedOS, string> = {
    mac: 'Detected OS: macOS (informational only — choose Apple Silicon or Intel below).',
    windows: 'Detected OS: Windows (no Windows build yet; macOS Apple Silicon is available).',
    linux: 'Detected OS: Linux (no Linux build yet; macOS Apple Silicon is available).',
    unknown: 'Showing all platforms. Choose your architecture carefully below.',
  };

  if (noteEl) {
    noteEl.textContent = labels[os];
  }

  const order: Array<HTMLElement | null> =
    os === 'windows'
      ? [winSection, macSection, linuxSection]
      : os === 'linux'
        ? [linuxSection, macSection, winSection]
        : [macSection, winSection, linuxSection];

  for (const section of order) {
    if (section) {
      container.appendChild(section);
    }
  }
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
  const checksumEl = document.getElementById('release-checksum');
  const notesBodyEl = document.getElementById('release-notes-body');
  const notesWrapEl = document.getElementById('release-notes-wrap');

  if (versionEl) {
    versionEl.textContent = release.tagName;
    versionEl.hidden = false;
  }

  const formattedSize = formatBytes(release.dmgSizeBytes);
  if (sizeEl && formattedSize) {
    sizeEl.textContent = formattedSize;
    sizeEl.hidden = false;
  }

  if (notesLinkEl) {
    notesLinkEl.href = release.htmlUrl;
    notesLinkEl.hidden = false;
  }

  if (checksumEl) {
    checksumEl.textContent = release.sha256 ? release.sha256 : 'Checksum not yet published';
  }

  if (notesBodyEl && notesWrapEl && release.body.trim()) {
    notesBodyEl.innerHTML = renderSanitizedReleaseNotes(release.body);
    notesWrapEl.hidden = false;
  }
}

const FALLBACK_RELEASE: ParsedRelease = {
  tagName: 'v0.1.3',
  htmlUrl: 'https://github.com/Akshatrj/knights-kingdom/releases/tag/v0.1.3',
  dmgUrl: 'https://github.com/Akshatrj/knights-kingdom/releases/latest/download/Junkyard-Command-Center-arm64.dmg',
  dmgSizeBytes: 18680580,
  sha256: 'e79c8588536449c968174efb04098af57e20ea69b9cc48d002dccd3bff4db24f',
  sha256Url: 'https://github.com/Akshatrj/knights-kingdom/releases/latest/download/Junkyard-Command-Center-arm64.dmg.sha256',
  body: '',
};

function applyFallbackToDom(): void {
  applyReleaseToDom(FALLBACK_RELEASE);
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
    if (!response.ok) {
      applyFallbackToDom();
      return;
    }
    const json: unknown = await response.json();
    const parsed = parseRelease(json);
    if (!parsed) {
      applyFallbackToDom();
      return;
    }
    writeCachedRelease(parsed);
    applyReleaseToDom(parsed);
  } catch {
    applyFallbackToDom();
  }
}

function init(): void {
  const os = detectOS(typeof navigator !== 'undefined' ? navigator.userAgent : '');
  orderOsSections(os);
  void loadLatestRelease();
}

init();
