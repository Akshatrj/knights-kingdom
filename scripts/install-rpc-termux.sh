#!/usr/bin/env bash
# Thin wrapper that installs/builds ggml-rpc-server without starting it.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$SCRIPT_DIR/join-rpc-phone.sh" --install-only "$@"
