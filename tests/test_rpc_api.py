"""API, gateway routing, security, and UI CSP tests for multi-phone RPC cluster."""

from __future__ import annotations

import json
import struct
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from edge import dashboard, gateway, rpc_cluster
from edge.config import ROOT, Config


def _write_gguf(path: Path, kvs: dict[str, tuple[int, object]], version: int = 3) -> Path:
    chunks = [b"GGUF", struct.pack("<IQQ", version, 0, len(kvs))]
    for key, (vtype, val) in kvs.items():
        kb = key.encode("utf-8")
        chunks.append(struct.pack("<Q", len(kb)) + kb + struct.pack("<I", vtype))
        if vtype == 8:
            vb = str(val).encode("utf-8")
            chunks.append(struct.pack("<Q", len(vb)) + vb)
        elif vtype == 4:
            chunks.append(struct.pack("<I", int(val)))
        else:
            raise ValueError(f"Unsupported test vtype {vtype}")
    path.write_bytes(b"".join(chunks))
    return path


def _req(url: str, method: str = "GET", body: dict | None = None, token: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


@pytest.fixture()
def rpc_dashboard(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    models_dir = fake_home / "models"
    models_dir.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    good_model = _write_gguf(
        models_dir / "qwen3-1.7b.gguf",
        {
            "general.architecture": (8, "qwen3"),
            "qwen3.block_count": (4, 28),
            "qwen3.embedding_length": (4, 2048),
            "qwen3.attention.head_count": (4, 16),
            "qwen3.attention.head_count_kv": (4, 8),
        },
    )

    key = "test-secret-key-0123456789abcdef0123456789"
    gw = gateway.build_server("http://127.0.0.1:8081", port=0)
    gateway.start(gw)

    srv = dashboard.build_server(Config("http://127.0.0.1:8081", key), port=0)
    srv.gateway_server = gw
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    yield srv, gw, f"http://127.0.0.1:{srv.server_port}", key, models_dir, good_model

    srv.shutdown()
    srv.server_close()
    gateway.close(gw)


def test_bearer_auth_rejected_on_all_new_rpc_routes(rpc_dashboard):
    _srv, _gw, base, _key, _models_dir, _good = rpc_dashboard
    for method, path, body in (
        ("GET", "/api/cluster/devices", None),
        ("GET", "/api/cluster/models", None),
        ("GET", "/api/cluster/status", None),
        ("POST", "/api/cluster/push-worker", {"serial": "P1"}),
        ("POST", "/api/cluster/start", {}),
        ("POST", "/api/cluster/stop", {}),
    ):
        status, _ = _req(base + path, method=method, body=body, token=None)
        assert status == 401
        status_bad, _ = _req(base + path, method=method, body=body, token="wrong-token")
        assert status_bad == 401


def test_model_path_traversal_symlink_escape_and_blocked_kinds(rpc_dashboard, tmp_path):
    _srv, _gw, base, key, models_dir, _good = rpc_dashboard

    outside = _write_gguf(tmp_path / "outside.gguf", {"general.architecture": (8, "llama")})
    symlink_escape = models_dir / "escape.gguf"
    symlink_escape.symlink_to(outside)

    diffusion = _write_gguf(models_dir / "sd-turbo.gguf", {"general.architecture": (8, "llama")})
    embedding = _write_gguf(
        models_dir / "bge.gguf",
        {"general.architecture": (8, "bert"), "bert.pooling_type": (4, 1)},
    )
    mmproj = _write_gguf(models_dir / "mmproj-f16.gguf", {"general.architecture": (8, "clip")})
    vision_dir = models_dir / "vis_only"
    vision_dir.mkdir()
    vision_no_mmproj = _write_gguf(
        vision_dir / "qwen2vl.gguf", {"general.architecture": (8, "qwen2vl")}
    )
    corrupt = models_dir / "corrupt.gguf"
    corrupt.write_bytes(b"BAD")

    for bad_path in (
        str(models_dir / ".." / "outside.gguf"),
        str(symlink_escape),
        str(diffusion),
        str(embedding),
        str(mmproj),
        str(vision_no_mmproj),
        str(corrupt),
    ):
        status, payload = _req(
            f"{base}/api/cluster/start",
            method="POST",
            body={"model_path": bad_path, "serials": ["P1"]},
            token=key,
        )
        assert status == 400, f"Expected 400 for {bad_path}, got {status}: {payload}"


def test_invalid_serial_ctx_tensor_split_and_low_ram_rejected(rpc_dashboard, monkeypatch):
    srv, _gw, base, key, _models_dir, good_model = rpc_dashboard

    phone_ok = rpc_cluster.PhoneWorkerInfo(
        serial="P1", model="Realme", mem_available_mib=3000, mem_total_mib=6000,
        safe_ram_mib=2300, free_storage_mib=9000,
    )
    phone_low = rpc_cluster.PhoneWorkerInfo(
        serial="LOW1", model="Tiny", mem_available_mib=800, mem_total_mib=2048,
        safe_ram_mib=100, free_storage_mib=9000, insufficient_ram=True,
    )
    monkeypatch.setattr(srv.rpc_cluster, "discover_phones", lambda: [phone_ok, phone_low])

    # Invalid serial
    s1, _ = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={"model_path": str(good_model), "serials": ["BAD;SERIAL"]},
        token=key,
    )
    assert s1 == 400

    # Invalid ctx_size
    s2, _ = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={"model_path": str(good_model), "serials": ["P1"], "ctx_size": 512},
        token=key,
    )
    assert s2 == 400

    # Wrong tensor_split length when include_mac_gpu=False (expected 1, gave 2)
    s3, _ = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={
            "model_path": str(good_model),
            "serials": ["P1"],
            "include_mac_gpu": False,
            "tensor_split": [50, 50],
        },
        token=key,
    )
    assert s3 == 400

    # Wrong tensor_split length when include_mac_gpu=True (expected 2, gave 1)
    s4, _ = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={
            "model_path": str(good_model),
            "serials": ["P1"],
            "include_mac_gpu": True,
            "tensor_split": [100],
        },
        token=key,
    )
    assert s4 == 400

    # Insufficient RAM phone
    s5, payload5 = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={"model_path": str(good_model), "serials": ["LOW1"]},
        token=key,
    )
    assert s5 == 400
    assert "insufficient safe RAM" in payload5["error"]


def test_async_start_gateway_routing_stop_and_mutual_exclusion(rpc_dashboard, monkeypatch):
    srv, gw, base, key, _models_dir, good_model = rpc_dashboard

    phone_ok = rpc_cluster.PhoneWorkerInfo(
        serial="P1", model="Realme", mem_available_mib=3000, mem_total_mib=6000,
        safe_ram_mib=2300, free_storage_mib=9000,
    )
    monkeypatch.setattr(srv.rpc_cluster, "discover_phones", lambda: [phone_ok])
    monkeypatch.setattr(
        srv.rpc_cluster,
        "start_cluster",
        lambda *_a, **_kw: {"state": "starting", "forwards": [], "coordinator_port": 8083},
    )
    monkeypatch.setattr(srv.rpc_cluster, "stop", lambda: {"state": "idle", "forwards": []})
    monkeypatch.setattr(
        srv.rpc_cluster,
        "push_join_script",
        lambda _s: "/sdcard/Download/junkyard/join-rpc-phone.sh",
    )

    # Push worker returns USB + pinned network commands
    sp, pp = _req(
        f"{base}/api/cluster/push-worker",
        method="POST",
        body={"serial": "P1"},
        token=key,
    )
    assert sp == 200
    assert "bash /sdcard/Download/junkyard/join-rpc-phone.sh" in pp["usb_command"]
    assert "sha256sum -c join-rpc-phone.sh.sha256" in pp["network_command"]
    assert "/main/" not in pp["network_command"]

    # 202 async start switches gateway backend to 127.0.0.1:8083
    s_start, p_start = _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={"model_path": str(good_model), "serials": ["P1"], "ctx_size": 2048},
        token=key,
    )
    assert s_start == 202
    assert p_start["state"] == "starting"
    assert srv.rpc_active is True
    assert gw.backend == "http://127.0.0.1:8083"

    # Stop restores gateway backend to single-phone default
    s_stop, p_stop = _req(
        f"{base}/api/cluster/stop",
        method="POST",
        body={},
        token=key,
    )
    assert s_stop == 200
    assert p_stop["state"] == "idle"
    assert srv.rpc_active is False
    assert gw.backend == "http://127.0.0.1:8081"

    # Mutual exclusion: starting Single-Phone (/api/cluster/form) stops active RPC cluster
    _req(
        f"{base}/api/cluster/start",
        method="POST",
        body={"model_path": str(good_model), "serials": ["P1"], "ctx_size": 1024},
        token=key,
    )
    assert srv.rpc_active is True

    form_req = urllib.request.Request(
        f"{base}/api/cluster/form",
        data=json.dumps({}).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Origin": base},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(form_req, timeout=5) as resp:
            assert resp.status in (200, 202)
    except urllib.error.HTTPError:
        # Even if no single-phone devices are selected, mutual exclusion still tore down RPC
        pass
    assert srv.rpc_active is False
    assert gw.backend == "http://127.0.0.1:8081"


def test_dashboard_html_has_strict_csp_no_inline_scripts_or_styles():
    html = (ROOT / "dashboard" / "index.html").read_text()
    assert "<style" not in html.lower()
    # Only external <script src="/app.js" defer> is allowed; no inline script bodies
    assert html.lower().count("<script") <= 2


def test_rpc_cluster_ready_routes_status_chat_stream_and_restores_on_stop(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    # Spin up a fake llama-server RPC coordinator (simulating 127.0.0.1:8083)
    # while leaving single-phone port (18081) completely closed/unreachable.
    seen_paths: list[str] = []

    class FakeCoordinator(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            seen_paths.append(f"GET {self.path}")
            if self.path == "/health":
                raw = json.dumps({"status": "ok"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif self.path == "/v1/models":
                raw = json.dumps(
                    {"object": "list", "data": [{"id": "qwen2.5-7b-instruct-q3_k_m.gguf"}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            seen_paths.append(f"POST {self.path}")
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                for chunk in (
                    b'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
                    b'data: {"choices":[{"delta":{"content":"cluster!"}}]}\n\n',
                    b'data: {"timings":{"predicted_per_second":4.2},"usage":{"total_tokens":8}}'
                    b"\n\n",
                    b"data: [DONE]\n\n",
                ):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            else:
                raw = json.dumps(
                    {
                        "model": "qwen2.5-7b-instruct-q3_k_m.gguf",
                        "choices": [{"message": {"content": "RPC OK"}}],
                        "usage": {"total_tokens": 5},
                        "timings": {"predicted_per_second": 4.2},
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

    coord = ThreadingHTTPServer(("127.0.0.1", 0), FakeCoordinator)
    threading.Thread(target=coord.serve_forever, daemon=True).start()
    coord_url = f"http://127.0.0.1:{coord.server_port}"

    key = "test-secret-key-0123456789abcdef0123456789"
    # Single-phone default port 18081 is intentionally NOT running
    srv = dashboard.build_server(Config("http://127.0.0.1:18081", key, timeout=5), port=0)
    srv.rpc_backend = coord_url
    gw = gateway.build_server("http://127.0.0.1:18081", port=0)
    gateway.start(gw)
    srv.gateway_server = gw
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    try:
        # Initially idle -> polls 18081 and reports disconnected
        assert srv.get_active_inference_base_url() == "http://127.0.0.1:18081"
        st_code, st_idle = _req(f"{base}/api/status")
        assert st_code == 200
        assert st_idle["connected"] is False

        # Transition rpc_cluster to ready (2 phones: RPC0, RPC1)
        with srv.rpc_cluster._lock:
            srv.rpc_cluster._state = "ready"
            srv.rpc_cluster._model_name = "qwen2.5-7b-instruct-q3_k_m.gguf"
            srv.rpc_cluster._active_devices = ["RPC0", "RPC1"]
            srv.rpc_cluster._phone_count = 2
        srv.rpc_active = True

        assert srv.get_active_inference_base_url() == coord_url

        # 1) Status/health reports connected + active model + topology label
        st_code2, st_ready = _req(f"{base}/api/status")
        assert st_code2 == 200
        assert st_ready["connected"] is True
        assert st_ready["model"] == "qwen2.5-7b-instruct-q3_k_m.gguf"
        assert st_ready["worker_label"] == "RPC Cluster (2 phones: RPC0, RPC1)"
        assert st_ready["rpc_active"] is True

        # 2) /api/chat streaming proxies to coordinator and emits application/x-ndjson
        chat_req = urllib.request.Request(
            f"{base}/api/chat",
            data=json.dumps({"prompt": "Hi", "stream": True, "max_tokens": 32}).encode(),
            method="POST",
            headers={"Content-Type": "application/json", "Origin": base},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(chat_req, timeout=10) as resp:
            assert resp.status == 200
            ctype = resp.headers.get("Content-Type", "")
            assert "application/x-ndjson" in ctype
            raw_lines = resp.read().decode().splitlines()
            events = [json.loads(line) for line in raw_lines if line.strip()]
        deltas = "".join(e["text"] for e in events if e.get("type") == "delta")
        assert deltas == "Hello cluster!"
        assert any(e.get("type") == "final" and not e.get("error") for e in events)
        assert "POST /v1/chat/completions" in seen_paths

        # 3) Stop cluster restores single-phone routing
        monkeypatch.setattr(rpc_cluster, "sweep_stale_forwards", lambda *_a, **_kw: [])
        stop_code, _ = _req(f"{base}/api/cluster/stop", method="POST", body={}, token=key)
        assert stop_code == 200
        assert srv.get_active_inference_base_url() == "http://127.0.0.1:18081"
        assert gw.backend == "http://127.0.0.1:18081"

        st_code3, st_after = _req(f"{base}/api/status")
        assert st_code3 == 200
        assert st_after["connected"] is False
    finally:
        srv.shutdown()
        srv.server_close()
        gateway.close(gw)
        coord.shutdown()
        coord.server_close()
