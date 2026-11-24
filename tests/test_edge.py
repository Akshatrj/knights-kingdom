import hashlib
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from edge.benchmark import nonnegative, report, run, telemetry
from edge.client import Client
from edge.config import ROOT, Config, EdgeError, read_key
from edge.dashboard import build_server
from edge.mock import MockServer
from edge.models import download, manifest, model_info, url_for, validate
from edge.preflight import collect, mem_available
from edge.server import build_command, owned, settings

KEY = "a" * 64


@pytest.fixture
def mock():
    with MockServer(KEY) as server:
        yield server


def test_private_key_creation_and_reuse(tmp_path):
    path = tmp_path / "config/key"
    key = read_key(path, create=True)
    assert len(key) == 64
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert read_key(path, create=True) == key
    path.chmod(0o644)
    with pytest.raises(EdgeError, match="too open"):
        read_key(path)


def test_key_missing_short_and_symlink(tmp_path):
    path = tmp_path / "key"
    with pytest.raises(EdgeError, match="Cannot read"):
        read_key(path)
    path.write_text("short")
    path.chmod(0o600)
    with pytest.raises(EdgeError, match="32 characters"):
        read_key(path)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(EdgeError, match="symlink"):
        read_key(link)


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/key",
        "http://user:secret@localhost",
        "http://localhost/path",
        "http://localhost?key=secret",
        "http://localhost:abc",
    ],
)
def test_invalid_config(url):
    with pytest.raises(EdgeError):
        Config(url, KEY)


def test_config_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", KEY)
    monkeypatch.setenv("LLM_HOST", "100.100.100.100")
    assert Config.env().base == "http://100.100.100.100:8081"
    assert KEY not in repr(Config.env())
    monkeypatch.setenv("LLM_PORT", "broken")
    with pytest.raises(EdgeError):
        Config.env()


def test_manifest_pinned():
    data = manifest()
    assert data["default"] == "qwen3-1.7b"
    for m in data["models"].values():
        assert m["revision"] in url_for(m)
        assert len(m["sha256"]) == 64
        assert m["size"] > 400_000_000
        assert m["filename"].endswith("-Q4_K_M.gguf")
    with pytest.raises(EdgeError):
        model_info("nonexistent")


def test_model_integrity(tmp_path):
    data = b"GGUFtest model"
    info = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    path = tmp_path / "tiny.gguf"
    assert not validate(path, info)
    path.write_bytes(data)
    assert validate(path, info)
    assert "Already verified" in download(info, path, url="http://127.0.0.1:1")
    path.write_bytes(b"xxxx" + data[4:])
    assert not validate(path, info)
    with pytest.raises(EdgeError, match="Existing model"):
        download(info, path)


@pytest.mark.parametrize(
    "resume,ignore_range,corrupt",
    [(False, False, False), (True, False, False), (True, True, False), (False, False, True)],
)
def test_downloader_http_and_resume(tmp_path, resume, ignore_range, corrupt):
    data = b"GGUF" + b"test" * 100
    info = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    class DownloadHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            offset = int(self.headers.get("Range", "bytes=0-")[6:-1])
            use_range = offset > 0 and not ignore_range
            self.send_response(206 if use_range else 200)
            if use_range:
                self.send_header("Content-Range", f"bytes {offset}-{len(data) - 1}/{len(data)}")
            self.end_headers()
            body = data[offset:] if use_range else data
            self.wfile.write(b"BAD!" + body[4:] if corrupt else body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), DownloadHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    dest = tmp_path / "model.gguf"
    part = dest.with_suffix(".gguf.part")
    if resume:
        part.write_bytes(data[:32])
    try:
        if corrupt:
            with pytest.raises(EdgeError, match="mismatch"):
                download(info, dest, f"http://127.0.0.1:{server.server_port}")
            assert not dest.exists()
            assert not part.exists()
        else:
            download(info, dest, f"http://127.0.0.1:{server.server_port}")
            assert validate(dest, info)
            assert not part.exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_downloader_complete_partial_and_network_failure(tmp_path):
    data = b"GGUFtiny"
    info = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    dest = tmp_path / "tiny.gguf"
    part = dest.with_suffix(".gguf.part")
    part.write_bytes(data)
    assert "complete partial" in download(info, dest)
    dest.unlink()
    with pytest.raises(EdgeError, match="interrupted"):
        download(info, dest, "http://127.0.0.1:1")


def test_preflight_fixture_is_explicitly_simulated():
    data = collect(ROOT / "tests/fixtures/realme.json")
    assert data["available_ram_mb"] == 2560
    assert data["source"] == "SIMULATED fixture"
    assert data["battery_temperature_c"] == 32.5
    assert data["warnings"] == []
    assert mem_available("MemAvailable: broken kB") is None
    assert mem_available("MemTotal: 6000000 kB") is None


def test_low_resource_preflight(tmp_path):
    path = tmp_path / "low.json"
    path.write_text(
        json.dumps(
            dict(
                meminfo="MemAvailable: 1024 kB",
                storage_free_mb=1,
                android_sdk="23",
                architecture="arm",
            )
        )
    )
    assert len(collect(path)["warnings"]) == 4


def test_client_healthy_and_auth(mock):
    client = Client(Config(mock.url, KEY))
    assert client.health()["status"] == "ok"
    assert client.models() == ["SIMULATED-qwen3-1.7b"]
    assert client.auth_check()["missing_key"] == 401
    response = client.chat("Private prompt")
    assert response["simulated"]
    assert "SIMULATED" in response["answer"]
    assert response["latency_s"] > 0
    assert "requests_processing" in client.request("/metrics", text=True)


@pytest.mark.parametrize("key", ["", "wrong"])
def test_mock_missing_wrong_keys(mock, key):
    client = Client(Config(mock.url, key))
    # Health is public in llama.cpp; auth is verified against inference.
    assert client.health()["status"] == "ok"
    with pytest.raises(EdgeError, match="401"):
        client.chat("hello")


@pytest.mark.parametrize(
    "mode,error",
    [
        ("timeout", "timed out"),
        ("http-error", "HTTP 500"),
        ("malformed", "Malformed"),
        ("model-unavailable", "Model unavailable"),
    ],
)
def test_client_failures(mode, error):
    with MockServer(KEY, mode) as server:
        with pytest.raises(EdgeError, match=error):
            Client(Config(server.url, KEY, 0.05)).chat("hello")


def test_network_error():
    with pytest.raises(EdgeError, match="Cannot reach"):
        Client(Config("http://127.0.0.1:1", KEY, 0.1)).health()


def test_metrics_unavailable():
    with MockServer(KEY, "no-metrics") as server:
        with pytest.raises(EdgeError, match="404"):
            Client(Config(server.url, KEY)).request("/metrics", text=True)


def test_cli(mock):
    env = dict(os.environ, LLM_API_KEY=KEY, LLM_BASE_URL=mock.url)
    for args in (["--health"], ["--models"], ["--auth-check"], ["hello"]):
        proc = subprocess.run(
            [sys.executable, "-m", "edge.client", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr
        assert KEY not in proc.stdout + proc.stderr
    env["LLM_API_KEY"] = "wrong"
    proc = subprocess.run(
        [sys.executable, "-m", "edge.client", "secret prompt"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "401" in proc.stderr
    assert "secret prompt" not in proc.stderr


def test_benchmark_outputs_no_prompt_or_response(mock, tmp_path):
    rows = run(
        Client(Config(mock.url, KEY)), context=1024, threads=2, trials=2, device="SIMULATED-Mac"
    )
    assert len(rows) == 10
    assert all(r["success"] and r["simulated"] and r["ttft_s"] is None for r in rows)
    report(rows, tmp_path)
    assert (tmp_path / "results.csv").read_text().count("SIMULATED-Mac") == 10
    assert "SIMULATED / MOCKED" in (tmp_path / "SUMMARY.md").read_text()
    text = (tmp_path / "results.json").read_text()
    assert KEY not in text and "No LLM inference occurred" not in text
    assert "What is the capital" not in text


def test_benchmark_missing_timings_and_failure(tmp_path):
    with MockServer(KEY, "no-timings") as server:
        rows = run(Client(Config(server.url, KEY)), context=1024, threads=4)
        assert all(r["tokens_per_second"] is None and r["generation_s"] is None for r in rows)
    with MockServer(KEY, "http-error") as server:
        rows = run(Client(Config(server.url, KEY)), context=1024, threads=4)
        assert all(not r["success"] and "HTTP 500" in r["error"] for r in rows)
        report(rows, tmp_path)
        assert "0/5" in (tmp_path / "SUMMARY.md").read_text()
    assert nonnegative("20") is None
    assert nonnegative(-1) is None
    assert telemetry() == {}


def test_explicit_telemetry_snapshot(tmp_path):
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(collect(ROOT / "tests/fixtures/realme.json")))
    assert telemetry(path)["available_ram_mb"] == 2560
    with pytest.raises(EdgeError):
        telemetry(tmp_path / "absent")


def test_settings_network_opt_in(monkeypatch):
    assert settings()["threads"] == 4
    assert settings()["context"] == 1024
    monkeypatch.setenv("LLM_HOST", "0.0.0.0")
    with pytest.raises(EdgeError, match="LLM_ALLOW_NETWORK"):
        settings()
    monkeypatch.setenv("LLM_ALLOW_NETWORK", "1")
    assert settings()["host"] == "0.0.0.0"
    monkeypatch.setenv("LLM_THREADS", "2")
    assert settings()["threads"] == 2
    monkeypatch.setenv("LLM_CTX", "broken")
    with pytest.raises(EdgeError, match="Invalid"):
        settings()


def test_compatible_flags(monkeypatch):
    monkeypatch.delenv("LLM_HOST", raising=False)
    flags = (
        "--model --host --port --ctx-size --threads --n-gpu-layers "
        "--api-key-file --metrics --log-disable"
    )
    cmd = build_command("llama-server", flags, model_info(), settings(), "127.0.0.1")
    assert cmd[cmd.index("--n-gpu-layers") + 1] == "0"
    assert "--metrics" in cmd and "--cpu-mask" not in cmd
    with pytest.raises(EdgeError, match="Unsupported"):
        build_command("llama-server", "--model", model_info(), settings(), "127.0.0.1")
    assert not owned({"pid": os.getpid(), "token": "not-a-supervisor"})
    assert not owned({"pid": -1, "token": "bad"})


def test_dashboard_flow_and_origin_protection(mock):
    server = build_server(Config(mock.url, KEY), port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        with urllib.request.urlopen(url + "/api/status") as r:
            data = json.load(r)
        assert data["simulated"] and data["connected"]
        assert data["device_snapshot"] == {}
        assert data["server_uptime_s"] is None
        req = urllib.request.Request(
            url + "/api/chat",
            data=b'{"prompt":"private"}',
            headers={"Origin": url, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req) as r:
            assert json.load(r)["simulated"]
        with urllib.request.urlopen(url + "/api/status") as r:
            assert json.load(r)["execution_mode"] == "SIMULATED"
        with urllib.request.urlopen(url + "/logo.png") as r:
            assert r.headers.get_content_type() == "image/png"
            assert r.read().startswith(b"\x89PNG")
        req = urllib.request.Request(
            url + "/api/chat",
            data=b'{"prompt":"private"}',
            headers={"Origin": "http://attacker.example"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 403
        with urllib.request.urlopen(url) as r:
            assert KEY not in r.read().decode()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_installer_refuses_mac():
    proc = subprocess.run(
        ["bash", "scripts/install-termux.sh"],
        cwd=ROOT,
        env={**os.environ, "PREFIX": ""},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert "Termux" in proc.stderr


def test_nonfinite_measurements_and_timeout_are_rejected():
    assert nonnegative(float("nan")) is None
    assert nonnegative(float("inf")) is None
    with pytest.raises(EdgeError, match="Timeout"):
        Config("http://localhost:8081", KEY, float("nan"))


@pytest.mark.parametrize("kind", ["redirect", "truncated", "bad-shape", "bad-timings"])
def test_client_unexpected_http_responses(kind):
    class FaultHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            if kind == "redirect":
                self.send_response(302)
                self.send_header("Location", "http://example.invalid/collect")
                self.end_headers()
            elif kind == "truncated":
                self.send_response(200)
                self.send_header("Content-Length", "200")
                self.end_headers()
                self.wfile.write(b"{")
            else:
                data = (
                    {}
                    if kind == "bad-shape"
                    else {"choices": [{"message": {"content": "ok"}}], "timings": [42]}
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), FaultHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = Client(Config(f"http://127.0.0.1:{server.server_port}", KEY, 1))
        with pytest.raises(EdgeError):
            client.chat("private", model="fixture")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)


def test_downloader_storage_gate(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from edge import models

    monkeypatch.setattr(models.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(EdgeError, match="disk space"):
        download({"size": 8, "sha256": "0" * 64}, tmp_path / "model.gguf")


def test_preflight_shell_wrapper_is_read_only(tmp_path):
    import shutil

    shutil.copytree(ROOT / "edge", tmp_path / "edge", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    shutil.copytree(ROOT / "models", tmp_path / "models")
    shutil.copytree(ROOT / "tests/fixtures", tmp_path / "fixtures")
    before = {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")}
    proc = subprocess.run(
        ["bash", "scripts/preflight-termux.sh", "--fixture", "fixtures/realme.json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["source"] == "SIMULATED fixture"
    assert {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")} == before
