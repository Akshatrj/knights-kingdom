import http.client
import json
import select
import socket
import threading
import urllib.request
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import pytest

from edge import gateway, recorder
from edge.config import Config
from edge.dashboard import build_server, chat_messages
from edge.mock import DEFAULT_MOCK_MODEL, Handler

KEY = "a" * 64


class StreamingModel(Handler):
    def send_stream(self, data):
        server = self.server
        server.received.set()
        if not server.pause_before_first:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            version = "alternative" if server.latest["temperature"] else "first"
            text = f"{version} ⚡"
            self.wfile.write(
                b"data: "
                + json.dumps({"choices": [{"delta": {"content": text}}]}).encode()
                + b"\n\n"
            )
            self.wfile.flush()
        if server.wait_for_disconnect:
            readable, _, _ = select.select([self.connection], [], [], 4)
            if readable and not self.connection.recv(1, socket.MSG_PEEK):
                server.disconnected.set()
            return
        final = {
            "model": data["model"],
            "simulated": True,
            "timings": {"predicted_per_second": 4},
            "usage": {"completion_tokens": 2},
        }
        self.wfile.write(b"data: " + json.dumps(final).encode() + b"\n\ndata: [DONE]\n\n")
        self.wfile.flush()

    def do_POST(self):
        # Capture the exact model request without changing the existing mock parser.
        body_reader = self.rfile

        class Capture:
            def read(_, size):
                raw = body_reader.read(size)
                self.server.latest = json.loads(raw)
                return raw

        self.rfile = Capture()
        try:
            super().do_POST()
        finally:
            self.rfile = body_reader


def run_server(stack, server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stack.callback(server.server_close)
    stack.callback(server.shutdown)
    return server


@pytest.fixture
def running_dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv("EDGE_FLIGHT_LOG", str(tmp_path / "private" / "stream.jsonl"))
    with ExitStack() as stack:
        model = run_server(stack, ThreadingHTTPServer(("127.0.0.1", 0), StreamingModel))
        model.key = KEY
        model.mode = "healthy"
        model.pause_before_first = False
        model.wait_for_disconnect = False
        model.received = threading.Event()
        model.disconnected = threading.Event()
        phone = gateway.build_server(f"http://127.0.0.1:{model.server_port}", timeout=5)
        run_server(stack, phone)
        config = Config(f"http://127.0.0.1:{phone.server_port}", KEY, timeout=5)
        dashboard = run_server(stack, build_server(config, port=0))
        yield model, dashboard


def chat(port, **payload):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/chat",
        data=json.dumps({"prompt": "Shorten that", "stream": True, **payload}).encode(),
        headers={"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=6) as response:
        assert response.headers.get_content_type() == "application/x-ndjson"
        return [json.loads(line) for line in response]


def test_dashboard_stream_context_retry_and_receipt(running_dashboard):
    model, server = running_dashboard
    history = [{"user": "What is the secret example?", "assistant": "Some sample text."}]
    initial = chat(server.server_port, history=history)
    assert [event["type"] for event in initial] == ["start", "delta", "final"]
    assert initial[1]["text"] == "first ⚡"
    assert model.latest["messages"] == [
        {"role": "user", "content": history[0]["user"]},
        {"role": "assistant", "content": history[0]["assistant"]},
        {"role": "user", "content": "Shorten that"},
    ]
    assert model.latest["max_tokens"] == 128
    assert model.latest["seed"] == 42

    alternate_seed = 1234
    with patch("edge.client.secrets.randbelow", return_value=alternate_seed):
        retry = chat(server.server_port, history=history, alternate=True)
    assert retry[1]["text"] == "alternative ⚡"
    assert model.latest["seed"] == alternate_seed
    receipt = retry[-1]["receipt"]
    assert receipt["model_name"] == DEFAULT_MOCK_MODEL
    assert receipt["request_id"] != initial[-1]["receipt"]["request_id"]
    assert receipt["generation_tokens_per_second"] == 4
    assert receipt["execution_mode"] == "SIMULATED"
    assert receipt["success"] is True
    recorder.get_recorder().flush()
    with urllib.request.urlopen(
        f"http://127.0.0.1:{server.server_port}/api/history?request_id={receipt['request_id']}"
    ) as response:
        data = json.load(response)
    assert data["selected"] == receipt
    assert all("sample text" not in json.dumps(event) for event in data["events"])


@pytest.mark.parametrize("before_first", [False, True])
def test_dashboard_stop_disconnects_inference(running_dashboard, before_first):
    model, server = running_dashboard
    model.wait_for_disconnect = True
    model.pause_before_first = before_first
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        conn.request(
            "POST",
            "/api/chat",
            body=json.dumps({"prompt": "private", "stream": True}),
            headers={"Origin": f"http://127.0.0.1:{server.server_port}"},
        )
        transport = conn.sock
        with conn.getresponse() as response:
            start = json.loads(response.readline())
            assert model.received.wait(2)
            if not before_first:
                assert json.loads(response.readline())["text"] == "first ⚡"
            transport.shutdown(socket.SHUT_RDWR)
    finally:
        conn.close()
    assert model.disconnected.wait(2)
    assert server.inference_lock.acquire(timeout=2)
    server.inference_lock.release()
    recorder.get_recorder().flush()
    receipt = next(
        event for event in recorder.read_events() if event["request_id"] == start["request_id"]
    )
    assert receipt["error_type"] == "interrupted"
    assert receipt["success"] is False


def test_context_budget_is_bounded_and_keeps_latest_turn():
    messages = chat_messages("Try again", [{"user": "Question", "assistant": "ä" * 500}])
    assert [msg["role"] for msg in messages] == ["user", "assistant", "user"]
    assert sum(len(msg["content"].encode()) for msg in messages[:-1]) <= 512
    assert chat_messages("a" * 640, [{"user": "Question", "assistant": "Answer"}]) == [
        {"role": "user", "content": "a" * 640},
    ]
    with pytest.raises(ValueError):
        chat_messages("Continue", [{"role": "system", "assistant": "Wrong shape"}])


def test_cluster_router_sse_streaming_chunks_and_done(tmp_path, monkeypatch):
    from edge.discovery import DeviceInfo, DeviceInventory, MockDiscoveryBackend
    from edge.provisioner import CompositeProvisioner, PortAllocator

    monkeypatch.setenv("EDGE_FLIGHT_LOG", str(tmp_path / "private" / "cluster-stream.jsonl"))
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    with ExitStack() as stack:
        dashboard = run_server(stack, build_server(Config("http://127.0.0.1:8081", KEY), port=0))
        mock_backend = MockDiscoveryBackend(
            [
                DeviceInfo(
                    device_id="mock-sse-1",
                    label="Mock SSE Phone",
                    transport="mock",
                    authorized=True,
                    status="online",
                    architecture="arm64-v8a",
                    total_ram_mb=6144,
                    available_ram_mb=3200,
                    cpu_cores=8,
                    cpu_score=80.0,
                    bandwidth_mbps=320.0,
                    backend_supported=True,
                    simulated=True,
                )
            ]
        )
        ports = PortAllocator(base_port=18081)
        dashboard.cluster.__init__(
            inventory=DeviceInventory([mock_backend]),
            mock_backend=mock_backend,
            provisioner=CompositeProvisioner(port_allocator=ports),
        )
        dashboard.cluster.refresh()
        dashboard.cluster.select_all()
        dashboard.cluster.form_cluster("qwen3-1.7b", 1024)

        req = urllib.request.Request(
            f"http://127.0.0.1:{dashboard.server_port}/api/chat",
            data=json.dumps({"prompt": "Hello streaming cluster", "stream": True}).encode(),
            headers={
                "Origin": f"http://127.0.0.1:{dashboard.server_port}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            assert resp.headers.get_content_type() == "text/event-stream"
            assert resp.headers.get("Cache-Control") == "no-cache"
            raw = resp.read().decode()

        frames = [f for f in raw.split("\n\n") if f.strip()]
        assert frames[-1].strip() == "data: [DONE]"
        deltas = []
        for frame in frames[:-1]:
            assert frame.startswith("data: ")
            obj = json.loads(frame[6:])
            choices = obj.get("choices") or []
            if choices:
                deltas.append(choices[0]["delta"]["content"])
        assert len(deltas) > 1
        assert "mock-sse-1" in "".join(deltas)
        assert dashboard.cluster.inference_active is False


def test_dashboard_serves_index_with_view_chat_query(running_dashboard):
    _, server = running_dashboard
    with urllib.request.urlopen(
        f"http://127.0.0.1:{server.server_port}/?view=chat", timeout=5
    ) as resp:
        assert resp.status == 200
        assert "text/html" in resp.headers.get("Content-Type", "")
