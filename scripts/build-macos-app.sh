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
BUNDLE_BIN_DIR="${APP_PATH}/Contents/Resources/bin"
mkdir -p "${BUNDLE_BIN_DIR}"

# Bundle pinned llama-server + dylibs if built at ~/llama.cpp-rpc/build/bin/llama-server
LOCAL_LLAMA_DIR="${HOME}/llama.cpp-rpc/build/bin"
LOCAL_LLAMA_BIN="${LOCAL_LLAMA_DIR}/llama-server"
if [[ -x "${LOCAL_LLAMA_BIN}" ]]; then
  "${PYTHON_BIN}" - "${LOCAL_LLAMA_BIN}" <<'PY'
import subprocess, sys
from edge.rpc_constants import LLAMA_CPP_COMMIT_FULL, matches_pinned_commit

bin_path = sys.argv[1]
proc = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=5)
ver_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
if not matches_pinned_commit(ver_text, LLAMA_CPP_COMMIT_FULL):
    print(
        f"error: {bin_path} commit mismatch; expected {LLAMA_CPP_COMMIT_FULL[:9]}, "
        f"got: {ver_text.strip()}",
        file=sys.stderr,
    )
    sys.exit(1)
PY

  cp -a "${LOCAL_LLAMA_BIN}" "${BUNDLE_BIN_DIR}/llama-server"
  for lib in "${LOCAL_LLAMA_DIR}"/libggml*.dylib "${LOCAL_LLAMA_DIR}"/libllama*.dylib "${LOCAL_LLAMA_DIR}"/libmtmd*.dylib; do
    if [[ -e "${lib}" || -L "${lib}" ]]; then
      cp -a "${lib}" "${BUNDLE_BIN_DIR}/"
    fi
  done

  # Ensure @loader_path rpath is present on bundled llama-server
  if ! otool -l "${BUNDLE_BIN_DIR}/llama-server" | grep -q "@loader_path"; then
    install_name_tool -add_rpath "@loader_path" "${BUNDLE_BIN_DIR}/llama-server" 2>/dev/null || true
  fi

  # Bundle and rewrite any /opt/homebrew or /usr/local dylib dependencies
  rewrite_deps() {
    local target="$1"
    local deps dep base
    deps=$(otool -L "${target}" | awk 'NR>1 {print $1}' | grep -E '^(/opt/homebrew/|/usr/local/)' || true)
    for dep in ${deps}; do
      base="$(basename "${dep}")"
      if [[ ! -f "${BUNDLE_BIN_DIR}/${base}" ]]; then
        if [[ ! -f "${dep}" ]]; then
          echo "error: missing dependency ${dep}; rebuild Mac llama-server with -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF" >&2
          exit 1
        fi
        cp -L "${dep}" "${BUNDLE_BIN_DIR}/${base}"
        chmod 755 "${BUNDLE_BIN_DIR}/${base}"
        install_name_tool -id "@loader_path/${base}" "${BUNDLE_BIN_DIR}/${base}"
        rewrite_deps "${BUNDLE_BIN_DIR}/${base}"
      fi
      install_name_tool -change "${dep}" "@loader_path/${base}" "${target}"
    done
  }

  rewrite_deps "${BUNDLE_BIN_DIR}/llama-server"
  for bundled_lib in "${BUNDLE_BIN_DIR}"/*.dylib; do
    if [[ -f "${bundled_lib}" && ! -L "${bundled_lib}" ]]; then
      rewrite_deps "${bundled_lib}"
    fi
  done

  # Verify zero remaining /opt/homebrew or /usr/local paths
  for check_bin in "${BUNDLE_BIN_DIR}/llama-server" "${BUNDLE_BIN_DIR}"/*.dylib; do
    if [[ -f "${check_bin}" && ! -L "${check_bin}" ]]; then
      if otool -L "${check_bin}" | awk 'NR>1 {print $1}' | grep -qE '^(/opt/homebrew/|/usr/local/)'; then
        echo "error: ${check_bin} still references /opt/homebrew or /usr/local; rebuild Mac llama-server with -DLLAMA_CURL=OFF -DLLAMA_OPENSSL=OFF" >&2
        exit 1
      fi
    fi
  done
fi

codesign --force --deep --sign - "${APP_PATH}"
echo "Built and ad-hoc signed: ${APP_PATH}"

if [[ -x "${BUNDLE_BIN_DIR}/llama-server" ]]; then
  "${BUNDLE_BIN_DIR}/llama-server" --version
fi

if [[ "${1:-}" == "--dmg" ]]; then
  DMG_PATH="dist/Junkyard-Command-Center-arm64.dmg"
  rm -f "${DMG_PATH}"
  hdiutil create -volname "Junkyard Command Center" -srcfolder "${APP_PATH}" -ov -format UDZO "${DMG_PATH}"
  (cd dist && shasum -a 256 "Junkyard-Command-Center-arm64.dmg" > "Junkyard-Command-Center-arm64.dmg.sha256")
  echo "Created DMG: ${DMG_PATH}"
fi
