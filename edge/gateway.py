"""Transparent managed llama.cpp HTTP boundary with passive inference receipts."""

import http.client
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import recorder
from .client import NoRedirect
from .config import EdgeError
from .rpc_constants import COORDINATOR_PORT
from .streaming import post_stream

INFERENCE_PATHS = {
    "/v1/chat/completions",
    "/chat/completions",
    "/completion",
    "/completions",
    "/v1/completions",
    "/embedding",
    "/embeddings",
    "/v1/embeddings",
    "/rerank",
    "/v1/rerank",
}


def requests_stream(body):
    try:
        return json.loads(body).get("stream") is True
    except (ValueError, AttributeError, TypeError):
        return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        self.request.settimeout(15)
        super().setup()

    def do_GET(self):
        self.relay()

    def do_POST(self):
        self.relay()

    def relay(self):
        inference = self.command == "POST" and self.path.split("?", 1)[0] in INFERENCE_PATHS
        observation = None
        if inference:
            context = dict(self.server.context)
            context.update(recorder.sample(self.server.telemetry, "before"))
            observation = recorder.observe(context, "managed_server")
        response_started = False
        interrupted = threading.Event()
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 16 * 1024 * 1024:
                self.send_error(413)
                return
            body = self.rfile.read(length) if self.command == "POST" else None
            headers = {
                k: self.headers[k] for k in ("Authorization", "Content-Type") if k in self.headers
            }
            if not self.path.startswith("/") or self.path.startswith("//"):
                self.send_error(400)
                return
            backend = get_active_inference_base_url(self.server)
            url = backend + self.path
            streaming = inference and requests_stream(body)
            if streaming:
                response_context = post_stream(
                    url, body, headers, self.connection, self.server.timeout, interrupted
                )
            else:
                request = urllib.request.Request(
                    url, data=body, method=self.command, headers=headers
                )
                try:
                    response_context = self.server.opener.open(request, timeout=self.server.timeout)
                except urllib.error.HTTPError as error:
                    response_context = error  # Preserve native status, auth and errors.
            with response_context as response:
                status = response.status
                kind = response.headers.get("Content-Type", "application/json")
                if "text/event-stream" in kind:
                    response_started = True
                    self.send_response(status)
                    self.send_header("Content-Type", kind)
                    if observation:
                        self.send_header("X-Edge-Request-ID", observation.event["request_id"])
                    self.end_headers()
                    metrics = {}
                    stream_error = None
                    stream_done = False
                    for line in response:
                        self.wfile.write(line)
                        self.wfile.flush()
                        # Parse only optional final timing/usage metadata. Never retain tokens.
                        if line.startswith(b"data:"):
                            if line[5:].strip() == b"[DONE]":
                                stream_done = True
                                continue
                            try:
                                item = json.loads(line[5:])
                                if isinstance(item, dict) and (
                                    item.get("error") or item.get("type") == "error"
                                ):
                                    stream_error = "http_error"
                                if not isinstance(item, dict):
                                    continue
                                stream_done |= bool(item.get("stop"))
                                for key in ("usage", "timings", "model", "simulated"):
                                    if key in item:
                                        metrics[key] = item[key]
                            except (ValueError, TypeError):
                                pass
                    if not stream_done and stream_error is None:
                        stream_error = "interrupted"
                    event = recorder.finish(
                        observation,
                        result=metrics,
                        status=status,
                        after=recorder.sample(self.server.telemetry, "after"),
                        error=stream_error if status < 400 else "http_error",
                    )
                    observation = None
                    if event and status < 400 and streaming:
                        # SSE comments are ignored by standard clients.
                        self.wfile.write(
                            b"\n: edge_receipt " + json.dumps(event).encode() + b"\n\n"
                        )
                        self.wfile.flush()
                    return
                raw = response.read()
                result = None
                try:
                    parsed = json.loads(raw) if inference else None
                    if isinstance(parsed, dict):
                        result = parsed
                except (ValueError, UnicodeError):
                    pass
                if inference:
                    if status in (401, 403) and observation:
                        observation.event = {
                            k: v
                            for k, v in observation.event.items()
                            if k
                            in (
                                "request_id",
                                "timestamp",
                                "source",
                                "execution_mode",
                                "mode_source",
                            )
                        }
                    event = recorder.finish(
                        observation,
                        result=result,
                        status=status,
                        error="HTTP error"
                        if status >= 400
                        else "Malformed response"
                        if result is None
                        else None,
                        after=recorder.sample(self.server.telemetry, "after"),
                    )
                    if result is not None and event is not None and status not in (401, 403):
                        # Preserve original inference bytes if receipt encoding fails.
                        try:
                            raw = json.dumps({**result, "edge_receipt": event}).encode()
                        except Exception:
                            pass
                response_started = True
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(raw)))
                observation = None
                self.end_headers()
                self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            recorder.finish(
                observation,
                error="interrupted",
                after=recorder.sample(self.server.telemetry, "after"),
            )
        except (OSError, ValueError, EdgeError, http.client.HTTPException) as error:
            if inference:
                recorder.finish(
                    observation,
                    error="interrupted" if interrupted.is_set() else error,
                    after=recorder.sample(self.server.telemetry, "after"),
                )
            if response_started:
                return
            try:
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"Backend connection interrupted"}')
            except OSError:
                pass


def build_server(backend, context=None, host="127.0.0.1", port=0, timeout=180):
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.backend_lock = threading.Lock()
    server.default_backend = backend
    server.backend = backend
    server.timeout = timeout
    server.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    server.telemetry = recorder.device_telemetry(context)
    server.context = server.telemetry.context if server.telemetry else (context or {})
    return server


def get_active_inference_base_url(server):
    """Return http://127.0.0.1:8083 when RPC cluster is active/ready, else single-phone backend."""
    rpc = getattr(server, "rpc_cluster", None)
    if rpc is not None and rpc.status().get("state") == "ready":
        return f"http://127.0.0.1:{COORDINATOR_PORT}"
    lock = getattr(server, "backend_lock", None)
    if lock is not None:
        with lock:
            return server.backend
    return server.backend


def set_backend(server, backend):
    """Thread-safely switch the gateway upstream backend URL."""
    lock = getattr(server, "backend_lock", None)
    if lock is not None:
        with lock:
            server.backend = backend
    else:
        server.backend = backend


def start(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="edge-http")
    thread.start()
    return thread


def close(server):
    server.shutdown()
    server.server_close()
    if server.telemetry:
        server.telemetry.close()
