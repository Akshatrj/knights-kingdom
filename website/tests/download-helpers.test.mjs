import test from 'node:test';
import assert from 'node:assert/strict';
import {
  detectOS,
  extractSha256,
  formatBytes,
  parseRelease,
  RELEASES_PAGE_URL,
  DMG_FILENAME,
} from '../src/scripts/download-helpers.ts';

test('detectOS broadly classifies Mac, Windows, Linux, and unknown UAs', () => {
  assert.equal(
    detectOS('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'),
    'mac',
  );
  assert.equal(
    detectOS('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'),
    'windows',
  );
  assert.equal(
    detectOS('Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/128.0'),
    'linux',
  );
  assert.equal(
    detectOS('Mozilla/5.0 (Linux; Android 13; RMX2061) AppleWebKit/537.36'),
    'unknown',
  );
  assert.equal(detectOS(''), 'unknown');
});

test('extractSha256 accepts a bare digest or shasum output', () => {
  const digest = 'A'.repeat(64);
  assert.equal(
    extractSha256(`${digest}  ${DMG_FILENAME}\n`),
    'a'.repeat(64),
  );
  assert.equal(extractSha256(digest), 'a'.repeat(64));
  assert.equal(extractSha256(digest + '0'), null);
  assert.equal(extractSha256('No checksum here'), null);
  assert.equal(extractSha256(null), null);
});

test('formatBytes formats MiB and KiB cleanly', () => {
  assert.equal(formatBytes(18525971), '17.7 MiB');
  assert.equal(formatBytes(512000), '500 KiB');
  assert.equal(formatBytes(0), null);
  assert.equal(formatBytes(null), null);
});

test('parseRelease handles valid release, pre-releases, and untrusted html_url', () => {
  const hash = 'b'.repeat(64);
  const valid = parseRelease({
    tag_name: 'v0.1.0',
    html_url: 'https://github.com/Akshatrj/knights-kingdom/releases/tag/v0.1.0',
    body: `SHA-256: ${hash}`,
    prerelease: false,
    draft: false,
    assets: [{ name: DMG_FILENAME, size: 18525971, digest: `sha256:${hash.toUpperCase()}` }],
  });

  assert.deepEqual(valid, {
    tagName: 'v0.1.0',
    htmlUrl: 'https://github.com/Akshatrj/knights-kingdom/releases/tag/v0.1.0',
    body: `SHA-256: ${hash}`,
    dmgSizeBytes: 18525971,
    sha256: hash,
  });

  // Pre-release and draft must be filtered out
  assert.equal(parseRelease({ tag_name: 'v0.2.0-rc1', prerelease: true }), null);
  assert.equal(parseRelease({ tag_name: 'v0.2.0', draft: true }), null);

  // Untrusted redirect URL must fall back to hardcoded GitHub releases URL
  const sanitizedUrl = parseRelease({
    tag_name: 'v0.1.0',
    html_url: 'https://evil.example.com/phish',
    body: `SHA-256: ${hash}`,
    assets: [{ name: DMG_FILENAME, size: 18525971, digest: 'sha256:invalid' }],
  });
  assert.equal(sanitizedUrl?.htmlUrl, RELEASES_PAGE_URL);
  assert.equal(sanitizedUrl?.sha256, null);
});
