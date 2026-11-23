import hashlib
import json
import os
from pathlib import Path

import pytest

from edge import diagnostics, models, smoke
from edge.config import EdgeError


def test_import_transferred_verifies_bytes_and_preserves_source(tmp_path, monkeypatch):
    payload = b"GGUFverified fixture"
    info = {
        "filename": "example.gguf",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    staged = tmp_path / "Downloads"
    staged.mkdir()
    source = staged / info["filename"]
    dest = tmp_path / "private" / info["filename"]
    monkeypatch.setenv("EDGE_MODEL_DIR", str(dest.parent))
    monkeypatch.delenv("LLM_MODEL", raising=False)
    source.write_bytes(b"GGUF" + b"x" * (len(payload) - 4))
    with pytest.raises(EdgeError, match="SHA256"):
        models.import_transferred(info, staged)
    assert not dest.exists() and list(dest.parent.iterdir()) == []
    source.write_bytes(payload)
    assert models.import_transferred(info, staged) == "imported_verified"
    assert dest.read_bytes() == source.read_bytes() == payload
    assert dest.stat().st_mode & 0o777 == 0o600
    assert models.import_transferred(info, staged) == "already_verified"
    dest.write_bytes(b"wrong")
    with pytest.raises(EdgeError, match="Existing model"):
        models.import_transferred(info, staged)
    assert dest.read_bytes() == b"wrong"


def test_import_reports_denied_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGE_MODEL_DIR", str(tmp_path / "private"))
    monkeypatch.delenv("LLM_MODEL", raising=False)
    original = Path.stat

    def read(path, **kwargs):
        if path.parent.name == "Downloads":
            raise PermissionError
        return original(path, **kwargs)

    monkeypatch.setattr(Path, "stat", read)
    with pytest.raises(EdgeError, match="termux-setup-storage"):
        models.import_transferred(models.model_info(), tmp_path / "Downloads")


def test_memory_fallback_only_for_measured_supported_case(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert models.select_for_memory("qwen2.5-3b", 3000, 1024, True)[0] == "qwen3-1.7b"
    assert models.select_for_memory("qwen2.5-3b", 4000, 1024, True)[0] == "qwen2.5-3b"
    with pytest.raises(models.InsufficientRAM):
        models.select_for_memory("qwen2.5-3b", 2000, 1024, True)
    with pytest.raises(EdgeError, match="requires measured"):
        models.select_for_memory("qwen2.5-3b", None, 1024, True)
    monkeypatch.setenv("LLM_MODEL", "/tmp/explicit.gguf")
    with pytest.raises(models.InsufficientRAM):
        models.select_for_memory("qwen2.5-3b", 3000, 1024, True)


def test_diagnostics_ignores_sensitive_local_fields(tmp_path, monkeypatch):
    token = "sensitive-secret"
    smoke_file = tmp_path / "smoke.json"
    smoke_file.write_text(json.dumps({"Model": {"status": "FAIL", "diagnostic": token}}))
    monkeypatch.setattr(diagnostics, "REPORT", smoke_file)
    monkeypatch.setattr(
        diagnostics,
        "collect",
        lambda: {
            "architecture": "arm64",
            "android_sdk": "30",
            "total_ram_mb": 6000,
            "available_ram_mb": 3000,
            "storage_free_mb": 4000,
            "binaries": {"llama-server": "/Users/" + token},
            "models": {},
        },
    )
    monkeypatch.setattr(
        diagnostics.server,
        "status",
        lambda: {
            "running": False,
            "status": "failed",
            "error": token,
            "host": "192.168.1.1",
        },
    )
    monkeypatch.setattr(diagnostics, "command", lambda _: "version: 1.0\n" + token)
    report = diagnostics.report()
    assert report["last_smoke_stages"] == {"Model": "FAIL"}
    assert report["tools_available"] == {"llama-server": True}
    assert token not in json.dumps(report) and "192.168.1.1" not in json.dumps(report)


def test_smoke_rejects_simulated_receipt_and_stops(monkeypatch):
    monkeypatch.setattr(
        smoke,
        "collect",
        lambda: {
            "android_release": "11",
            "android_sdk": "30",
            "architecture": "aarch64",
            "total_ram_mb": 6000,
            "available_ram_mb": 3000,
            "storage_free_mb": 4000,
        },
    )
    monkeypatch.setattr(smoke.shutil, "which", lambda _: "fixture")
    monkeypatch.setattr(smoke, "import_transferred", lambda *_: "imported_verified")
    monkeypatch.setattr(smoke, "read_key", lambda: "a" * 64)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("LLM_MODEL_ID", "qwen2.5-3b")
    monkeypatch.setattr(smoke.server, "start", lambda: {"host": "127.0.0.1", "port": 8081})
    stops = []
    monkeypatch.setattr(smoke.server, "stop", lambda: stops.append(True))
    monkeypatch.setattr(smoke.Client, "auth_check", lambda _: {"auth": "verified"})
    monkeypatch.setattr(
        smoke.Client,
        "chat",
        lambda *args, **kwargs: {
            "answer": "This is a fixture",
            "usage": {"completion_tokens": 4},
            "receipt": {"execution_mode": "SIMULATED", "success": True},
        },
    )
    outcome = smoke.run(keep_running=True)
    assert outcome["Model"]["selected"] == "qwen3-1.7b" and outcome["Model"]["fallback"]
    assert outcome["Local inference"]["status"] == "FAIL"
    assert stops == [True] and os.environ["LLM_MODEL_ID"] == "qwen2.5-3b"
