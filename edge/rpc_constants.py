"""Shared constants and commit validation for multi-phone ggml-rpc clustering."""

from __future__ import annotations

import os
import re
from pathlib import Path

LLAMA_CPP_COMMIT_FULL = "ee4671584cbb7da8a281e7ee846c61083fb63f58"
COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_REPORTED_SHA_RE = re.compile(r"\b([0-9a-fA-F]{7,40})\b")

RPC_BASE_LOCAL_PORT = 50052
RPC_MAX_LOCAL_PORT = 50099
RPC_REMOTE_CANDIDATES = (50052, 50054, 50056, 50058, 50060)
COORDINATOR_PORT = 8083

MIN_FREE_STORAGE_MIB = 4096
MIN_SAFE_PHONE_RAM_MIB = 512
PHONE_RAM_RESERVE_MIB = 700
MAC_RAM_RESERVE_MIB = 2048

CLUSTER_FORWARDS_STATE_PATH = Path.home() / ".cache" / "junkyard" / "cluster-forwards.json"

JOIN_SCRIPT_REPO = "Akshatrj/knights-kingdom"
# TODO: verify pinned release tag or commit SHA before publishing release assets.
JOIN_SCRIPT_REF = os.environ.get("JUNKYARD_JOIN_SCRIPT_REF", "v0.2.0")


def resolve_llama_commit(override: str | None = None) -> str:
    """Return the pinned 40-char llama.cpp commit SHA, validating any override."""
    raw = override if override is not None else os.environ.get("JUNKYARD_LLAMA_COMMIT")
    if not raw:
        return LLAMA_CPP_COMMIT_FULL
    candidate = raw.strip()
    if not COMMIT_SHA_RE.fullmatch(candidate):
        raise ValueError(
            "JUNKYARD_LLAMA_COMMIT must be a 40-character lowercase hex SHA-1"
        )
    return candidate


def matches_pinned_commit(reported: str, expected_full: str = LLAMA_CPP_COMMIT_FULL) -> bool:
    """Check if git rev-parse HEAD or llama-server --version output matches expected_full."""
    if not reported or not COMMIT_SHA_RE.fullmatch(expected_full.lower()):
        return False
    expected = expected_full.lower()
    for match in _REPORTED_SHA_RE.finditer(reported):
        token = match.group(1).lower()
        if len(token) >= 7 and expected.startswith(token):
            return True
    return False


def join_script_url(ref: str | None = None) -> str:
    """Return the pinned raw download URL for scripts/join-rpc-phone.sh."""
    tag = (ref or JOIN_SCRIPT_REF).strip()
    return f"https://raw.githubusercontent.com/{JOIN_SCRIPT_REPO}/{tag}/scripts/join-rpc-phone.sh"


def join_script_sha256_url(ref: str | None = None) -> str:
    """Return the pinned raw download URL for scripts/join-rpc-phone.sh.sha256."""
    tag = (ref or JOIN_SCRIPT_REF).strip()
    return (
        f"https://raw.githubusercontent.com/{JOIN_SCRIPT_REPO}/{tag}/scripts/join-rpc-phone.sh.sha256"
    )
