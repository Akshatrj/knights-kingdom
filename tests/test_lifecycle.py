import hashlib
import json
import os
import socket
import sys
from pathlib import Path

import pytest

from edge import server
from edge.config import ROOT, EdgeError


@pytest.fixture
def lifecycle(monkeypatch, tmp_path):
    for key in (
        "LLM_HOST",
        "LLM_ALLOW_NETWORK",
        "LLM_API_KEY",
        "LLM_MODEL_ID",
        "LLM_CTX",
        "LLM_THREADS",
    ):
        monkeypatch.delenv(key, raising=False)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    binary = tmp_path / "llama-server"
    binary.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT}/tests/fake_llama.py" "$@"\n')
    binary.chmod(0o755)
    model = tmp_path / "tiny.gguf"
    data = b"GGUFtiny fake not inference"
    model.write_bytes(data)
    monkeypatch.setenv("LLAMA_SERVER_BIN", str(binary))
    monkeypatch.setenv("LLM_MODEL", str(model))
    monkeypatch.setenv("LLM_KEYFILE", str(tmp_path / "config/api-key"))
    monkeypatch.setenv("EDGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("LLM_PORT", str(port))
    monkeypatch.setenv("LLM_START_TIMEOUT", "3")
    monkeypatch.setattr(
        server,
        "model_info",
        lambda _: {
            "filename": "tiny.gguf",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "min_available_mb": 0,
        },
    )
    yield tmp_path
    server.stop()


def test_lifecycle_start_status_duplicate_stop_restart(lifecycle):
    state = server.start()
    assert state["running"] and state["status"] == "ready"
    assert state["host"] == "127.0.0.1"
    assert state["threads"] == 4
    assert "token" not in state
    with pytest.raises(EdgeError, match="already running"):
        server.start()
    assert server.stop()["status"] == "stopped"
    assert not server.status()["running"]
    assert server.start()["running"]
    assert server.stop()["status"] == "stopped"


def test_lifecycle_rejects_unauthenticated_binary_before_network(monkeypatch, lifecycle):
    monkeypatch.setenv("EDGE_FAKE_NO_AUTH", "1")
    monkeypatch.setenv("LLM_HOST", "0.0.0.0")
    monkeypatch.setenv("LLM_ALLOW_NETWORK", "1")
    with pytest.raises(EdgeError, match="AUTH FAILURE"):
        server.start()
    assert not server.status()["running"]
    assert server.status()["status"] == "stopped"


def test_lifecycle_crash_reports_failure(monkeypatch, lifecycle):
    monkeypatch.setenv("EDGE_FAKE_EXIT", "1")
    with pytest.raises(EdgeError, match="exited"):
        server.start()
    assert not server.status()["running"]


def test_stale_pid_never_kills_other_process(lifecycle):
    state = lifecycle / "state"
    state.mkdir(exist_ok=True)
    (state / "server.json").write_text(json.dumps({"pid": os.getpid(), "token": "stale"}))
    assert "stale PID" in server.stop()["note"]
    assert Path(f"/dev/fd/{sys.stdout.fileno()}")  # Test process is still alive.
