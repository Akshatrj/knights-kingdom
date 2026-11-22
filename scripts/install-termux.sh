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
pkg update -y || die "Package index refresh failed; check internet and trusted Termux mirror"
pkg install -y python git llama-cpp || die "Package install failed: run pkg search llama; check Termux package repository and rerun"
command -v llama-server >/dev/null || die "llama-server absent after llama-cpp install; save pkg show llama-cpp and pkg search llama output"
command -v llama-cli >/dev/null || die "llama-cli absent; save installed llama-cpp package details"
python3 -m edge.server keygen
printf '%s\n' 'Installed minimal CPU tools. No SSH, GPU, RAG or boot services were installed.' 'Next: bash scripts/preflight-termux.sh; bash scripts/download-model.sh'
