"""Fake inference only. Every successful response identifies itself as simulated."""

import argparse
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import read_key

from .models import manifest

DEFAULT_MOCK_MODEL = "SIMULATED-" + manifest()["default"]

MODES = (
    "healthy",
    "timeout",
    "http-error",
    "malformed",
    "model-unavailable",
    "no-metrics",
    "no-timings",
)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # No request or prompt logging.

    def send(self, code, body, content_type="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def authorized(self):
        return hmac.compare_digest(
            self.headers.get("Authorization", ""), "Bearer " + self.server.key
        )

    def do_GET(self):
        if self.path == "/health":
            self.send(200, {"status": "ok", "simulated": True})
        elif self.path == "/v1/models":
            self.send(
                200,
                {
                    "data": []
                    if self.server.mode == "model-unavailable"
                    else [{"id": DEFAULT_MOCK_MODEL}],
                    "simulated": True,
                },
            )
        elif self.path == "/metrics":
            if self.server.mode == "no-metrics":
                self.send(404, {"error": "metrics disabled"})
            elif not self.authorized():
                self.send(401, {"error": "unauthorized"})
            else:
                self.send(
                    200,
                    b"# SIMULATED metrics, not Realme measurements\n"
                    b"llamacpp:requests_processing 0\n",
                    "text/plain",
                )
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send(404, {"error": "not found"})
            return
        if not self.authorized():
            self.send(401, {"error": "unauthorized"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if not isinstance(body.get("messages"), list):
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            self.send(400, {"error": "invalid request"})
            return
        mode = self.server.mode
        if mode == "timeout":
            time.sleep(self.server.delay)
        if mode == "http-error":
            self.send(500, {"error": "simulated server failure"})
        elif mode == "malformed":
            self.send(200, b"{broken")
        elif mode == "model-unavailable":
            self.send(503, {"error": "model unavailable"})
        else:
            data = {
                "model": DEFAULT_MOCK_MODEL,
                "simulated": True,
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "SIMULATED: request flow works. No LLM inference occurred.",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 12},
            }
            if mode != "no-timings":
                data["timings"] = {
                    "prompt_n": 10,
                    "predicted_n": 12,
                    "predicted_ms": 600,
                    "predicted_per_second": 20,
                }
            if body.get("stream") is True:
                self.send_stream(data)
            else:
                self.send(200, data)

    def send_stream(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        answer = data["choices"][0]["message"]["content"]
        try:
            for index in range(0, len(answer), 12):
                chunk = {
                    "choices": [{"delta": {"content": answer[index : index + 12]}}],
                    "simulated": True,
                }
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                self.wfile.flush()
            final = {key: value for key, value in data.items() if key != "choices"}
            self.wfile.write(b"data: " + json.dumps(final).encode() + b"\n\ndata: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


def build_server(key, mode="healthy", port=0, host="127.0.0.1", delay=2):
    if mode not in MODES:
        raise ValueError("Unknown mock mode")
    if host != "127.0.0.1":
        raise ValueError("Mock server must stay on loopback")
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.key, server.mode, server.delay = key, mode, delay
    return server


class MockServer:
    def __init__(self, key="a" * 64, mode="healthy", delay=0.3):
        self.server = build_server(key, mode, delay=delay)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


def main():
    p = argparse.ArgumentParser(description="SIMULATED OpenAI-compatible server; no model required")
    p.add_argument("--port", type=int, default=8081)
    p.add_argument("--mode", choices=MODES, default="healthy")
    args = p.parse_args()
    server = build_server(read_key(create=True), args.mode, args.port)
    print(
        f"SIMULATED mock listening on http://127.0.0.1:{server.server_port}; no inference",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
