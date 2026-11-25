import argparse
import json
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import autotune, recorder
from .benchmark import telemetry
from .client import Client
from .config import ROOT, Config, EdgeError
from .models import manifest


MAX_HISTORY_TURNS = 3
MAX_HISTORY_BYTES = 512


def chat_messages(prompt, history):
    if not isinstance(history, list) or len(history) > MAX_HISTORY_TURNS:
        raise ValueError
    for turn in history:
        if not isinstance(turn, dict) or any(
            not isinstance(turn.get(role), str) or not turn[role].strip()
            for role in ("user", "assistant")
        ):
            raise ValueError

    # Leave most of the default 1024-token phone context for the new prompt,
    # template overhead and generation. Use bytes as a conservative history cap.
    budget = min(MAX_HISTORY_BYTES, 640 - len(prompt.encode()))
    messages = [{"role": "user", "content": prompt}]
    for turn in reversed(history):
        if budget < 32:
            break
        user, assistant = turn["user"].encode(), turn["assistant"].encode()
        if len(user) + len(assistant) > budget:
            if len(messages) > 1:
                break
            user = user[: budget // 2]
            assistant = assistant[: budget - len(user)]
        user = user.decode(errors="ignore")
        assistant = assistant.decode(errors="ignore")
        budget -= len(user.encode()) + len(assistant.encode())
        if not user.strip() or not assistant.strip():
            break
        messages[0:0] = [
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ]
    return messages


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, data, kind="application/json", filename=None):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def local_request(self):
        host = self.headers.get("Host")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in allowed:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in allowed}

    def do_GET(self):
        if not self.local_request():
            self.send(403, {"error": "Local origin required"})
            return
        if self.path in ("/", "/app.js", "/style.css", "/logo.png"):
            name, kind = {
                "/": ("index.html", "text/html"),
                "/app.js": ("app.js", "text/javascript"),
                "/style.css": ("style.css", "text/css"),
                "/logo.png": ("logo.png", "image/png"),
            }[self.path]
            try:
                asset = (ROOT / "dashboard" / name).read_bytes()
            except FileNotFoundError:
                self.send(404, {"error": "Not found"})
            else:
                self.send(200, asset, kind)
        elif self.path == "/api/model-profiles":
            self.send(200, manifest())
        elif self.path == "/api/auto-tune":
            try:
                data = json.loads(autotune.result_path().read_text())
            except (OSError, ValueError):
                data = None
            self.send(200, {"result": data})
        elif urlsplit(self.path).path == "/api/history":
            request_id = parse_qs(urlsplit(self.path).query).get("request_id", [""])[0]
            events = recorder.read_events()
            selected = next(
                (row for row in reversed(events) if row["request_id"] == request_id), None
            )
            self.send(200, {"events": events[-30:][::-1], "selected": selected})
        elif self.path in ("/api/evidence.json", "/api/evidence.csv"):
            kind = self.path.rsplit(".", 1)[-1]
            # Unknown and synthetic rows cannot be mistaken for actual observations.
            events = [
                row
                for row in recorder.read_events()
                if row["execution_mode"] in {"REAL_DEVICE", "MAC_LOCAL"}
            ]
            self.send(
                200,
                recorder.export(events, kind),
                "application/json" if kind == "json" else "text/csv",
                f"edge-evidence.{kind}",
            )
        elif self.path == "/api/status":
            try:
                client = self.server.status_client
                health = client.health()
                models = client.models()
                try:
                    client.request("/metrics", text=True)
                    metrics = "available"
                except EdgeError:
                    metrics = "unavailable"
                simulated = health.get("simulated", False)
                with self.server.state_lock:
                    if (
                        self.server.stats["model"] != models[0]
                        or self.server.stats["simulated"] != simulated
                    ):
                        self.server.stats.update(
                            execution_mode=None, latency_s=None, tokens_per_second=None
                        )
                    self.server.stats.update(
                        connected=True,
                        model=models[0],
                        simulated=simulated,
                        metrics=metrics,
                    )
            except EdgeError as e:
                with self.server.state_lock:
                    self.server.stats.update(
                        connected=False,
                        error=str(e),
                        execution_mode=None,
                        latency_s=None,
                        tokens_per_second=None,
                    )
                    self.server.stats["error_count"] += 1
            with self.server.state_lock:
                output = dict(self.server.stats)
            try:
                output["device_snapshot"] = telemetry()
            except EdgeError as e:
                output["telemetry_error"] = str(e)
            output["dashboard_uptime_s"] = time.monotonic() - self.server.started
            output["server_uptime_s"] = None  # Never substitute dashboard uptime for server uptime.
            self.send(200, output)
        else:
            self.send(404, {"error": "Not found"})

    def do_POST(self):
        # Require browser Origin; no CORS, no credentials sent to a browser.
        if not self.local_request() or not self.headers.get("Origin"):
            self.send(403, {"error": "Same-origin browser request required"})
            return
        if self.path != "/api/chat":
            self.send(404, {"error": "Not found"})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 16384:
                raise ValueError
            body = json.loads(self.rfile.read(size))
            prompt = body.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
                raise ValueError
            messages = chat_messages(prompt, body.get("history", []))
        except (ValueError, TypeError, AttributeError):
            self.send(400, {"error": "Enter 1–4000 prompt characters and valid chat history"})
            return
        max_tokens = body.get("max_tokens", 128)
        if type(max_tokens) is not int or not 1 <= max_tokens <= 512:
            self.send(400, {"error": "Max generated tokens must be an integer from 1 to 512"})
            return
        if not self.server.inference_lock.acquire(blocking=False):
            self.send(429, {"error": "One request at a time; wait for the current response"})
            return
        try:
            if body.get("stream") is True:
                self.stream_chat(messages, max_tokens, body.get("alternate") is True)
            else:
                result = self.server.client.chat(prompt, max_tokens=max_tokens)
                self.update_stats(result)
                self.send(200, result)
        except EdgeError as error:
            self.update_stats({"error": str(error)})
            self.send(502, {"error": str(error)})
        finally:
            self.server.inference_lock.release()

    def update_stats(self, result):
        with self.server.state_lock:
            if "error" in result:
                if result["error"] != "interrupted":
                    self.server.stats["error_count"] += 1
                    self.server.stats["error"] = result["error"]
                return
            receipt = result.get("receipt") or {}
            model = result["model"] or receipt.get("model_name") or self.server.stats["model"]
            self.server.stats.update(
                model=model,
                execution_mode=receipt.get("execution_mode"),
                latency_s=result["latency_s"],
                tokens_per_second=result["timings"].get("predicted_per_second"),
                simulated=result["simulated"],
                error=None,
            )

    def stream_chat(self, messages, max_tokens, alternate):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(kind, **fields):
            self.wfile.write(json.dumps({"type": kind, **fields}).encode() + b"\n")
            self.wfile.flush()

        result = self.server.client.stream_chat(
            messages, max_tokens, self.connection, emit, alternate
        )
        self.update_stats(result)
        try:
            emit("final", **result)
        except (BrokenPipeError, ConnectionResetError):
            pass


def build_server(config, port=8090):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    # Keep connection polling responsive; inference uses independently configured timeout.
    server.client = Client(config)
    server.status_client = Client(replace(config, timeout=min(config.timeout, 1)))
    server.started = time.monotonic()
    server.stats = dict(
        connected=False,
        model=None,
        simulated=None,
        execution_mode=None,
        latency_s=None,
        tokens_per_second=None,
        error_count=0,
        error=None,
        metrics="unknown",
    )
    server.state_lock = threading.Lock()
    server.inference_lock = threading.Lock()
    return server


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8090)
    args = p.parse_args()
    try:
        server = build_server(Config.env(), args.port)
        print(
            f"Dashboard: http://127.0.0.1:{server.server_port} (prompts stay in browser memory)",
            flush=True,
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    except (EdgeError, OSError) as e:
        p.exit(1, f"error: {e}\n")


if __name__ == "__main__":
    main()
