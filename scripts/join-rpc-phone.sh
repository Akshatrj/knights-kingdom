#!/usr/bin/env bash
# Universal non-interactive ggml-rpc worker installer & launcher for ARM64 Termux.
#
# Requirements:
#   - Recent ARM64 Termux from F-Droid or GitHub Releases (NOT Google Play Store).
#   - Disable aggressive Android battery optimization for Termux so background
#     inference does not get killed.
#
# Primary USB workflow:
#   Pushed automatically by Junkyard Command Center via `adb push` to
#   /sdcard/Download/junkyard/join-rpc-phone.sh.
#
# Secondary network workflow (when /sdcard storage permission is not granted yet):
#   Download the pinned script and its .sha256 checksum from the pinned release tag
#   (never unverified `curl | bash` from moving `main`):
#     curl -fsSLO https://raw.githubusercontent.com/Akshatrj/knights-kingdom/<PINNED_REF>/scripts/join-rpc-phone.sh
#     curl -fsSLO https://raw.githubusercontent.com/Akshatrj/knights-kingdom/<PINNED_REF>/scripts/join-rpc-phone.sh.sha256
#     sha256sum -c join-rpc-phone.sh.sha256
#     bash join-rpc-phone.sh

set -euo pipefail

DEFAULT_COMMIT="ee4671584cbb7da8a281e7ee846c61083fb63f58"
MIN_FREE_STORAGE_MIB=4096
CANDIDATE_PORTS=(50052 50054 50056 50058 50060)

TARGET_SHA="$DEFAULT_COMMIT"
REQ_THREADS=""
REQ_PORT=""
INSTALL_ONLY=0

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --threads)
      [[ $# -ge 2 ]] || die "--threads requires a positive integer"
      [[ "$2" =~ ^[1-9][0-9]*$ ]] || die "Invalid --threads value: $2"
      REQ_THREADS="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || die "--port requires a port number"
      [[ "$2" =~ ^[1-9][0-9]*$ ]] && (( $2 >= 1024 && $2 <= 65535 )) || die "Invalid --port value: $2"
      REQ_PORT="$2"
      shift 2
      ;;
    --commit)
      [[ $# -ge 2 ]] || die "--commit requires a 40-char hex SHA"
      [[ "$2" =~ ^[0-9a-f]{40}$ ]] || die "Invalid --commit SHA; expected 40 lowercase hex chars"
      TARGET_SHA="$2"
      shift 2
      ;;
    --install-only)
      INSTALL_ONLY=1
      shift
      ;;
    -h|--help)
      printf 'Usage: %s [--threads N] [--port N] [--commit <40-char-sha>] [--install-only]\n' "$0"
      exit 0
      ;;
    *)
      die "Unknown argument: $1"
      ;;
  esac
done

REPO_DIR="$HOME/llama.cpp-rpc"
BUILD_DIR="$REPO_DIR/build"
BIN_DIR="$BUILD_DIR/bin"
WORKER_BIN="$BIN_DIR/ggml-rpc-server"

needs_build=1
if [[ -x "$WORKER_BIN" && -d "$REPO_DIR/.git" ]]; then
  LOCAL_SHA=$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || true)
  if [[ ${#LOCAL_SHA} -ge 7 && "$TARGET_SHA" == "$LOCAL_SHA"* ]]; then
    needs_build=0
  fi
fi

if [[ "$needs_build" -eq 1 ]]; then
  free_mib=$(df -Pk "$HOME" | awk 'END { print int($4 / 1024) }')
  if [[ -z "$free_mib" || ! "$free_mib" =~ ^[0-9]+$ ]]; then
    die "Could not determine free storage on $HOME"
  fi
  if (( free_mib < MIN_FREE_STORAGE_MIB )); then
    die "Insufficient free storage on $HOME: ${free_mib} MiB free, ${MIN_FREE_STORAGE_MIB} MiB required to build ggml-rpc-server"
  fi

  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y \
    -o Dpkg::Options::=--force-confdef \
    -o Dpkg::Options::=--force-confold \
    git cmake clang make procps

  if [[ ! -d "$REPO_DIR/.git" ]]; then
    mkdir -p "$REPO_DIR"
    git init "$REPO_DIR"
    git -C "$REPO_DIR" remote add origin https://github.com/ggml-org/llama.cpp.git
  else
    git -C "$REPO_DIR" remote set-url origin https://github.com/ggml-org/llama.cpp.git
  fi

  if ! git -C "$REPO_DIR" fetch --depth 1 origin "$TARGET_SHA"; then
    git -C "$REPO_DIR" fetch origin "$TARGET_SHA"
  fi
  git -C "$REPO_DIR" checkout -f "$TARGET_SHA"

  if ! grep -rn "ggml-rpc-server" "$REPO_DIR/CMakeLists.txt" "$REPO_DIR/tools" "$REPO_DIR/examples" >/dev/null 2>&1; then
    die "Checked-out commit $TARGET_SHA does not define ggml-rpc-server (RPC v11.0.0 requires ggml-rpc-server, not legacy rpc-server)"
  fi

  cmake -S "$REPO_DIR" -B "$BUILD_DIR" \
    -DGGML_RPC=ON \
    -DLLAMA_CURL=OFF \
    -DLLAMA_OPENSSL=OFF \
    -DGGML_NATIVE=OFF \
    -DCMAKE_BUILD_TYPE=Release

  build_jobs=$(nproc 2>/dev/null || echo 4)
  cmake --build "$BUILD_DIR" --target ggml-rpc-server -j"$build_jobs"

  [[ -x "$WORKER_BIN" ]] || die "Build finished without producing $WORKER_BIN"

  # Remove CMake intermediates while preserving the entire build/bin/ directory.
  find "$BUILD_DIR" -path "$BIN_DIR" -prune -o -type d -name CMakeFiles -exec rm -rf {} + 2>/dev/null || true
  find "$BUILD_DIR" -path "$BIN_DIR" -prune -o -type f -name '*.o' -delete 2>/dev/null || true
fi

if [[ "$INSTALL_ONLY" -eq 1 ]]; then
  printf 'JUNKYARD_RPC_INSTALLED commit=%s bin=%s\n' "${TARGET_SHA:0:9}" "$WORKER_BIN"
  exit 0
fi

if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock >/dev/null 2>&1 || true
fi
pkill -f ggml-rpc-server 2>/dev/null || true

if [[ -n "$REQ_THREADS" ]]; then
  THREADS="$REQ_THREADS"
else
  cores=$(nproc 2>/dev/null || echo 4)
  if (( cores >= 8 )); then
    THREADS=6
  else
    THREADS=4
  fi
fi

AVAIL_MIB=$(awk '/MemAvailable:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)
TOTAL_MIB=$(awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)

ACTIVE_FULL_SHA=$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo "$TARGET_SHA")
ACTIVE_SHORT_SHA="${ACTIVE_FULL_SHA:0:9}"

write_worker_metadata() {
  local port="$1"
  local json_payload
  json_payload=$(printf '{"port":%s,"avail_mib":%s,"total_mib":%s,"threads":%s,"commit":"%s"}\n' \
    "$port" "$AVAIL_MIB" "$TOTAL_MIB" "$THREADS" "$ACTIVE_FULL_SHA")
  mkdir -p "$HOME/.cache"
  printf '%s' "$json_payload" > "$HOME/.cache/junkyard-rpc-worker.json"
  local shared_dir="${JUNKYARD_SHARED_DIR:-/sdcard/Download/junkyard}"
  if mkdir -p "$shared_dir" 2>/dev/null && [[ -w "$shared_dir" ]]; then
    printf '%s' "$json_payload" > "$shared_dir/rpc-worker.json" 2>/dev/null || true
  else
    printf 'note: run termux-setup-storage to enable shared metadata\n' >&2
  fi
}

export LD_LIBRARY_PATH="$BIN_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

PORTS_TO_TRY=()
if [[ -n "$REQ_PORT" ]]; then
  PORTS_TO_TRY+=("$REQ_PORT")
fi
for p in "${CANDIDATE_PORTS[@]}"; do
  if [[ "$p" != "$REQ_PORT" ]]; then
    PORTS_TO_TRY+=("$p")
  fi
done

mkdir -p "$HOME/.cache"
LOG_FILE="$HOME/.cache/junkyard-rpc-stderr.log"

is_pid_running() {
  local p="$1"
  kill -0 "$p" 2>/dev/null || return 1
  if command -v ps >/dev/null 2>&1; then
    local st
    st=$(ps -o stat= -p "$p" 2>/dev/null | tr -d '[:space:]' || true)
    [[ -n "$st" && "$st" != Z* ]] || return 1
  fi
  return 0
}

for port in "${PORTS_TO_TRY[@]}"; do
  : > "$LOG_FILE"
  "$WORKER_BIN" -H 127.0.0.1 -p "$port" -t "$THREADS" -c >"$LOG_FILE" 2>&1 &
  pid=$!

  sleep 1
  if ! is_pid_running "$pid" || grep -q "Failed to create server socket" "$LOG_FILE" 2>/dev/null; then
    set +e
    wait "$pid"
    rc=$?
    set -e
    printf 'note: port %s unavailable (rc=%s), trying next candidate\n' "$port" "$rc" >&2
    cat "$LOG_FILE" >&2 || true
    continue
  fi

  write_worker_metadata "$port"
  printf 'JUNKYARD_RPC_READY port=%s avail_mib=%s threads=%s commit=%s\n' \
    "$port" "$AVAIL_MIB" "$THREADS" "$ACTIVE_SHORT_SHA"

  trap 'kill -TERM "$pid" 2>/dev/null || true' INT TERM
  set +e
  wait "$pid"
  rc=$?
  set -e
  exit "$rc"
done

die "All candidate RPC ports (${PORTS_TO_TRY[*]}) are unavailable"
