export type DetectedOS = 'mac' | 'windows' | 'linux' | 'unknown';

export const REPO_OWNER = 'Akshatrj';
export const REPO_NAME = 'knights-kingdom';
export const DMG_FILENAME = 'Junkyard-Command-Center-arm64.dmg';
export const SHA256_FILENAME = 'Junkyard-Command-Center-arm64.dmg.sha256';

export const STATIC_DMG_URL = `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases/latest/download/${DMG_FILENAME}`;
export const STATIC_SHA256_URL = `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases/latest/download/${SHA256_FILENAME}`;
export const RELEASES_PAGE_URL = `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases`;
export const GITHUB_LATEST_API_URL = `https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/releases/latest`;

export interface ReleaseAsset {
  name: string;
  size: number;
  browser_download_url?: string;
}

export interface GitHubReleaseResponse {
  tag_name?: string;
  html_url?: string;
  body?: string;
  prerelease?: boolean;
  draft?: boolean;
  assets?: ReleaseAsset[];
}

export interface ParsedRelease {
  tagName: string;
  htmlUrl: string;
  body: string;
  dmgSizeBytes: number | null;
  sha256: string | null;
}

/**
 * Broadly detects the visitor's OS family from userAgent purely to decide
 * which OS section to present first. Never attempts to distinguish Apple Silicon
 * from Intel Macs (since macOS UAs report Intel Mac OS X on all Macs).
 */
export function detectOS(userAgent: string): DetectedOS {
  const ua = (userAgent || '').toLowerCase();
  if (ua.includes('macintosh') || ua.includes('mac os x') || ua.includes('mac_powerpc')) {
    return 'mac';
  }
  if (ua.includes('windows') || ua.includes('win32') || ua.includes('win64')) {
    return 'windows';
  }
  if (ua.includes('linux') && !ua.includes('android')) {
    return 'linux';
  }
  return 'unknown';
}

/**
 * Extracts a 64-character hex SHA-256 digest from plain-text release notes.
 */
export function extractSha256(releaseBody: string | null | undefined): string | null {
  if (!releaseBody) return null;
  const match = releaseBody.match(/\b([a-fA-F0-9]{64})\b/);
  return match ? match[1].toLowerCase() : null;
}

export function formatBytes(bytes: number | null | undefined): string | null {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes <= 0) {
    return null;
  }
  const mib = bytes / (1024 * 1024);
  if (mib >= 1) {
    return `${mib.toFixed(1)} MiB`;
  }
  const kib = bytes / 1024;
  return `${kib.toFixed(0)} KiB`;
}

/**
 * Validates and normalizes a GitHub Releases API payload.
 * Returns null for drafts, pre-releases, or invalid payloads so callers fall back safely.
 */
export function parseRelease(data: unknown): ParsedRelease | null {
  if (!data || typeof data !== 'object') return null;
  const rel = data as GitHubReleaseResponse;
  if (rel.draft || rel.prerelease) return null;
  if (typeof rel.tag_name !== 'string' || !rel.tag_name.trim()) return null;

  const expectedPrefix = `https://github.com/${REPO_OWNER}/${REPO_NAME}/`;
  const htmlUrl =
    typeof rel.html_url === 'string' && rel.html_url.startsWith(expectedPrefix)
      ? rel.html_url
      : RELEASES_PAGE_URL;

  const assets = Array.isArray(rel.assets) ? rel.assets : [];
  const dmgAsset = assets.find((a) => a && a.name === DMG_FILENAME);
  const dmgSizeBytes =
    dmgAsset && typeof dmgAsset.size === 'number' && dmgAsset.size > 0 ? dmgAsset.size : null;

  const body = typeof rel.body === 'string' ? rel.body : '';
  const sha256 = extractSha256(body);

  return {
    tagName: rel.tag_name.trim(),
    htmlUrl,
    body,
    dmgSizeBytes,
    sha256,
  };
}
