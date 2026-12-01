#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "error: build-macos-app.sh must run on macOS (Darwin)" >&2
  exit 1
fi

if [[ "$(uname -m)" != "arm64" ]]; then
  echo "error: Apple Silicon (arm64) host required; detected $(uname -m)" >&2
  exit 1
fi

mkdir -p desktop/bin
if [[ ! -x desktop/bin/adb ]]; then
  if SYS_ADB="$(command -v adb || true)" && [[ -n "${SYS_ADB}" ]]; then
    cp "${SYS_ADB}" desktop/bin/adb
    chmod +x desktop/bin/adb
  else
    echo "error: adb not found. Install it first with: brew install android-platform-tools" >&2
    exit 1
  fi
fi

PYTHON_BIN="${PYTHON_BIN:-.venv/bin/python}"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="python3"
fi

"${PYTHON_BIN}" tools/package_phone.py
TARBALL="output/junkyard-edge-ai.tar.gz"
if [[ ! -f "${TARBALL}" ]] || (( $(wc -c < "${TARBALL}") <= 10240 )); then
  echo "error: ${TARBALL} missing or smaller than 10 KB" >&2
  exit 1
fi

"${PYTHON_BIN}" -m PyInstaller --noconfirm --clean desktop/junkyard_macos.spec

APP_PATH="dist/Junkyard Command Center.app"
codesign --force --deep --sign - "${APP_PATH}"
echo "Built and ad-hoc signed: ${APP_PATH}"

if [[ "${1:-}" == "--dmg" ]]; then
  DMG_PATH="dist/Junkyard-Command-Center-arm64.dmg"
  rm -f "${DMG_PATH}"
  hdiutil create -volname "Junkyard Command Center" -srcfolder "${APP_PATH}" -ov -format UDZO "${DMG_PATH}"
  echo "Created DMG: ${DMG_PATH}"
fi
