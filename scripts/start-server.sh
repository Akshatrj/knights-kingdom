#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "${1:-}" == "--model-path" && -n "${2:-}" ]]; then
  export LLM_MODEL_PATH="$2"
  export LLM_MODEL="$2"
  shift 2
fi
if [[ -z "${LLM_MIN_RAM_MIB:-}" && -n "${LLM_MODEL_PATH:-}" && -f "${LLM_MODEL_PATH}" ]]; then
  LLM_MIN_RAM_MIB="$(python3 -c 'import os, sys; mb = os.path.getsize(sys.argv[1]) // (1024 * 1024); print(max(512, int(mb * 1.25) + 256))' "${LLM_MODEL_PATH}")"
  export LLM_MIN_RAM_MIB
fi
exec python3 -m edge.server start "$@"
