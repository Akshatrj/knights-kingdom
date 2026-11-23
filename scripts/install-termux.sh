#!/usr/bin/env bash
# Manual, idempotent package setup. No Android settings, boot hooks or services.
set -euo pipefail
cd "$(dirname "$0")/.."
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
[[ "${PREFIX:-}" == /data/data/com.termux/files/usr ]] || die "Run inside standard Termux, not Mac/Linux or root"
command -v pkg >/dev/null || die "Termux pkg missing; verify a supported Termux installation"
[[ "$(id -u)" != 0 ]] || die "Do not run as root"
case "$(uname -m)" in aarch64|arm64) ;; *) die "Expected ARM64; check uname -m and Android ABI" ;; esac
sdk=$(getprop ro.build.version.sdk 2>/dev/null || true)
[[ "$sdk" =~ ^[0-9]+$ ]] && (( sdk >= 24 )) || die "Android 7+ (SDK 24+) required; check Android version"
if [[ "${1:-}" == --offline ]]; then
  [[ "$#" == 2 ]] || die "Usage: bash scripts/install-termux.sh --offline DIRECTORY"
  repo=$(cd -- "$2" && pwd -P) || die "Cannot read offline repository; run termux-setup-storage"
  [[ "$repo" != *[[:space:]]* ]] || die "Use an offline repository path without spaces"
  [[ -r "$repo/dists/stable/InRelease" ]] || die "Offline repository misses signed InRelease"
  [[ -r "$repo/dists/stable/main/binary-aarch64/Packages.gz" ]] || die "Offline index missing"
  work=$(mktemp -d)
  trap 'rm -rf -- "$work"' EXIT
  mkdir -p "$work/lists/partial"
  printf 'deb [arch=aarch64] file:%s stable main\n' "$repo" > "$work/offline.list"
  opts=(-o "Dir::Etc::sourcelist=$work/offline.list" -o "Dir::Etc::sourceparts=-"
        -o "Dir::State::lists=$work/lists")
  apt-get "${opts[@]}" update || die "Offline repository verification failed; do not bypass"
  apt-get "${opts[@]}" install -y --no-install-recommends python git llama-cpp ||
    die "Offline packages could not be installed for this Termux bootstrap; use trusted online setup"
else
  [[ "$#" == 0 ]] || die "Usage: bash scripts/install-termux.sh [--offline DIRECTORY]"
  pkg update -y || die "Package index refresh failed; check internet and trusted Termux mirror"
  pkg install -y python git llama-cpp ||
    die "Package install failed: run pkg search llama; check Termux package repository and rerun"
fi
command -v llama-server >/dev/null || die "llama-server absent after llama-cpp install; save pkg show llama-cpp and pkg search llama output"
command -v llama-cli >/dev/null || die "llama-cli absent; save installed llama-cpp package details"
python3 -m edge.server keygen
printf '%s\n' 'Installed minimal CPU tools. No SSH, GPU, RAG or boot services were installed.' 'Next: bash scripts/preflight-termux.sh; bash scripts/download-model.sh'
