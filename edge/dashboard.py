import argparse
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import autotune, gateway, recorder
from .adb_util import get_resource_root
from .benchmark import telemetry
from .client import Client, NoRedirect
from .cluster import ClusterManager
from .config import Config, EdgeError
from .discovery import DeviceInfo
from .models import manifest
from .router import InferenceRouter, NoReadyWorkerError, WorkerUnavailableError
from .rpc_cluster import (
    RpcClusterManager,
    classify_gguf,
    detect_mac_memory,
    estimate_kv_cache_mib,
    scan_models,
    status_dict,
)
from .rpc_constants import (
    COORDINATOR_PORT,
    MIN_FREE_STORAGE_MIB,
    MIN_SAFE_PHONE_RAM_MIB,
    join_script_sha256_url,
    join_script_url,
    resolve_llama_commit,
)
from .scheduler import add_custom_model, merged_local_models, remove_custom_model

_RPC_SERIAL_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_RPC_CLUSTER_GET_ROUTES = frozenset(
    {"/api/cluster/devices", "/api/cluster/models", "/api/cluster/status"}
)
_RPC_CLUSTER_POST_ROUTES = frozenset(
    {"/api/cluster/push-worker", "/api/cluster/start", "/api/cluster/stop"}
)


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


def get_active_inference_base_url(server) -> str:
    """Return http://127.0.0.1:8083 when RPC cluster is ready/active, else default backend."""
    rpc_status = server.rpc_cluster.status() if hasattr(server, "rpc_cluster") else {}
    if rpc_status.get("state") == "ready" or getattr(server, "rpc_active", False):
        return server.rpc_backend
    return server.default_backend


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

    def _require_bearer(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            self.send(401, {"error": "Bearer token required"})
            return False
        token = auth[7:].strip()
        expected = self.server.client.config.key
        if not token or not hmac.compare_digest(token, expected):
            self.send(401, {"error": "Invalid bearer token"})
            return False
        return True

    def _validate_cluster_model_path(self, raw_path: object):
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise EdgeError("model_path is required")
        candidate = raw_path.strip()
        if ".." in Path(candidate).parts:
            raise EdgeError("model_path must not contain '..'")
        if not candidate.lower().endswith(".gguf"):
            raise EdgeError("model_path must end in .gguf")
        real_path = Path(os.path.realpath(os.path.expanduser(candidate)))
        allowed_roots = [
            Path(os.path.realpath(Path.home() / "models")),
            Path(os.path.realpath(Path.home() / "Models")),
        ]
        if not any(real_path.is_relative_to(root) for root in allowed_roots):
            raise EdgeError("model_path must resolve inside ~/models or ~/Models")
        if not real_path.is_file():
            raise EdgeError("model_path does not exist")
        classified = classify_gguf(real_path)
        if not classified.launchable:
            why = classified.reason or classified.kind
            raise EdgeError(f"Model {classified.name} is not launchable ({why})")
        return classified

    def _proxy_openai_request(self, method: str, path: str, body: bytes | None = None):
        target_base = get_active_inference_base_url(self.server)
        if not path.startswith("/") or path.startswith("//"):
            self.send(400, {"error": "Invalid request target"})
            return
        url = target_base.rstrip("/") + path
        headers = {}
        if "Content-Type" in self.headers:
            headers["Content-Type"] = self.headers["Content-Type"]
        is_rpc = target_base == self.server.rpc_backend
        if not is_rpc:
            headers["Authorization"] = f"Bearer {self.server.client.config.key}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        proxy_timeout = max(self.server.client.config.timeout, 120.0)
        try:
            with opener.open(req, timeout=proxy_timeout) as resp:
                ctype = resp.headers.get("Content-Type", "application/json")
                if "text/event-stream" in ctype.lower():
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    for line in resp:
                        self.wfile.write(line)
                        self.wfile.flush()
                    return
                raw = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(raw)
        except urllib.error.HTTPError as err:
            raw = err.read()
            self.send_response(err.code)
            self.send_header("Content-Type", err.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (OSError, urllib.error.URLError) as err:
            self.send(502, {"error": f"Upstream proxy error: {err}"})

    def do_GET(self):
        if not self.local_request():
            self.send(403, {"error": "Local origin required"})
            return
        path = urlsplit(self.path).path
        if path in ("/", "/app.js", "/style.css", "/logo.png"):
            name, kind = {
                "/": ("index.html", "text/html"),
                "/app.js": ("app.js", "text/javascript"),
                "/style.css": ("style.css", "text/css"),
                "/logo.png": ("logo.png", "image/png"),
            }[path]
            try:
                asset = (get_resource_root() / "dashboard" / name).read_bytes()
            except FileNotFoundError:
                self.send(404, {"error": "Not found"})
            else:
                self.send(200, asset, kind)
        elif self.path == "/api/model-profiles":
            self.send(200, manifest())
        elif self.path == "/api/models/local":
            data = manifest()
            self.send(
                200,
                {
                    "default": data["default"],
                    "presets": data["models"],
                    "local_models": merged_local_models(),
                },
            )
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
            active_url = get_active_inference_base_url(self.server)
            is_rpc = active_url == self.server.rpc_backend
            rpc_status = self.server.rpc_cluster.status() if is_rpc else {}
            try:
                if is_rpc:
                    client = Client(
                        replace(self.server.status_client.config, base=active_url, timeout=3.0)
                    )
                else:
                    client = self.server.status_client
                health = client.health()
                models = client.models()
                try:
                    client.request("/metrics", text=True)
                    metrics = "available"
                except EdgeError:
                    metrics = "unavailable"
                simulated = bool(health.get("simulated", False))
                active_model = (
                    rpc_status.get("model") or Path(models[0]).name if is_rpc else models[0]
                )
                worker_label = None
                rpc_devs = []
                if is_rpc:
                    rpc_devs = rpc_status.get("devices") or [
                        f"RPC{i}" for i in range(len(rpc_status.get("forwards", [])))
                    ]
                    phone_count = rpc_status.get("phone_count") or sum(
                        1 for d in rpc_devs if d.startswith("RPC")
                    )
                    dev_str = ", ".join(rpc_devs) if rpc_devs else "RPC0"
                    plural = "phone" if phone_count == 1 else "phones"
                    worker_label = f"RPC Cluster ({phone_count} {plural}: {dev_str})"
                with self.server.state_lock:
                    if (
                        self.server.stats["model"] != active_model
                        or self.server.stats["simulated"] != simulated
                    ):
                        self.server.stats.update(
                            execution_mode=None, latency_s=None, tokens_per_second=None
                        )
                    self.server.stats.update(
                        connected=True,
                        model=active_model,
                        simulated=simulated,
                        metrics=metrics,
                        worker_label=worker_label,
                        rpc_active=is_rpc,
                        rpc_topology=rpc_devs,
                    )
                    if is_rpc:
                        self.server.stats["execution_mode"] = (
                            "SIMULATED" if simulated else "REAL_DEVICE"
                        )
            except EdgeError as e:
                with self.server.state_lock:
                    self.server.stats.update(
                        connected=False,
                        error=str(e),
                        execution_mode=None,
                        latency_s=None,
                        tokens_per_second=None,
                        worker_label=None,
                        rpc_active=is_rpc,
                        rpc_topology=[],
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
        elif path == "/api/session-token":
            self.send(200, {"token": self.server.client.config.key})
        elif path in _RPC_CLUSTER_GET_ROUTES:
            if not self._require_bearer():
                return
            self._handle_rpc_cluster_get(path)
        elif path == "/v1/models":
            if not self._require_bearer():
                return
            self._proxy_openai_request("GET", path)
        elif self.path == "/api/cluster":
            self.server.cluster.refresh()
            snap = self.server.cluster.snapshot()
            snap["active_request_count"] = self.server.router.active_request_count
            snap["chat_url"] = f"http://127.0.0.1:{self.server.server_port}/?view=chat"
            self.send(200, snap)
        else:
            self.send(404, {"error": "Not found"})

    def _handle_rpc_cluster_get(self, path: str):
        rpc = self.server.rpc_cluster
        if path == "/api/cluster/devices":
            phones = rpc.discover_phones()
            mac_mem = detect_mac_memory()
            self.send(
                200,
                {
                    "devices": [status_dict(p) for p in phones],
                    "mac_memory": mac_mem,
                    "min_free_storage_mib": MIN_FREE_STORAGE_MIB,
                    "min_safe_phone_ram_mib": MIN_SAFE_PHONE_RAM_MIB,
                },
            )
        elif path == "/api/cluster/models":
            models = scan_models()
            items = []
            for m in models:
                _, kv_mode = estimate_kv_cache_mib(m.metadata, 2048)
                items.append(
                    {
                        "path": m.path,
                        "name": m.name,
                        "size_bytes": m.size_bytes,
                        "size_mib": m.size_mib,
                        "architecture": m.architecture,
                        "quant": m.metadata.file_type if m.metadata else None,
                        "kind": m.kind,
                        "launchable": m.launchable,
                        "kv_estimate_mode": kv_mode,
                        "mmproj_path": m.mmproj_path,
                        "reason": m.reason,
                    }
                )
            self.send(200, {"models": items})
        elif path == "/api/cluster/status":
            st = rpc.status()
            raw_override = os.environ.get("JUNKYARD_LLAMA_COMMIT")
            commit_override = None
            if raw_override:
                try:
                    commit_override = resolve_llama_commit(raw_override)
                except ValueError:
                    commit_override = None
            st["rpc_active"] = self.server.rpc_active
            st["commit_override"] = commit_override
            st["topology"] = [
                {
                    "device_id": f"RPC{idx}",
                    "serial": fwd["serial"],
                    "local_port": fwd["local_port"],
                }
                for idx, fwd in enumerate(st.get("forwards", []))
            ]
            st["pooled_ram"] = getattr(self.server, "rpc_pooled_ram", None)
            st["kv_estimate_mode"] = getattr(self.server, "rpc_kv_mode", None)
            self.send(200, st)

    def _handle_rpc_cluster_post(self, path: str):
        try:
            body = self._read_json_body()
        except (ValueError, TypeError):
            self.send(400, {"error": "Invalid JSON request body"})
            return

        rpc = self.server.rpc_cluster
        try:
            if path == "/api/cluster/push-worker":
                serial = body.get("serial")
                if not isinstance(serial, str) or not _RPC_SERIAL_RE.fullmatch(serial):
                    raise EdgeError("Invalid device serial")
                remote_path = rpc.push_join_script(serial)
                raw_override = os.environ.get("JUNKYARD_LLAMA_COMMIT")
                commit_arg = ""
                if raw_override:
                    validated = resolve_llama_commit(raw_override)
                    commit_arg = f" --commit {validated}"
                usb_cmd = f"bash {remote_path}{commit_arg}"
                net_cmd = (
                    f"curl -fsSLO {join_script_url()} && "
                    f"curl -fsSLO {join_script_sha256_url()} && "
                    f"sha256sum -c join-rpc-phone.sh.sha256 && "
                    f"bash join-rpc-phone.sh{commit_arg}"
                )
                self.send(
                    200,
                    {
                        "pushed": True,
                        "serial": serial,
                        "remote_path": remote_path,
                        "usb_command": usb_cmd,
                        "network_command": net_cmd,
                    },
                )
                return

            if path == "/api/cluster/start":
                classified = self._validate_cluster_model_path(body.get("model_path"))
                serials = body.get("serials")
                if not isinstance(serials, list) or not serials:
                    raise EdgeError("serials must be a non-empty list")
                for s in serials:
                    if not isinstance(s, str) or not _RPC_SERIAL_RE.fullmatch(s):
                        raise EdgeError(f"Invalid device serial: {s!r}")

                ctx_size = body.get("ctx_size", 2048)
                if type(ctx_size) is not int or ctx_size not in (1024, 2048):
                    raise EdgeError("ctx_size must be 1024 or 2048")

                include_mac_gpu = body.get("include_mac_gpu", False)
                if not isinstance(include_mac_gpu, bool):
                    raise EdgeError("include_mac_gpu must be a boolean")

                tensor_split = body.get("tensor_split")
                expected_len = len(serials) + (1 if include_mac_gpu else 0)
                if tensor_split is not None:
                    if (
                        not isinstance(tensor_split, list)
                        or len(tensor_split) != expected_len
                        or any(type(x) is not int or x <= 0 for x in tensor_split)
                    ):
                        raise EdgeError(
                            f"tensor_split must be {expected_len} positive integers"
                        )

                discovered = {p.serial: p for p in rpc.discover_phones()}
                selected_workers = []
                for s in serials:
                    phone = discovered.get(s)
                    if phone is None:
                        raise EdgeError(f"Device {s} is not connected")
                    if phone.insufficient_ram or phone.safe_ram_mib < MIN_SAFE_PHONE_RAM_MIB:
                        raise EdgeError(
                            f"Device {s} has insufficient safe RAM ({phone.safe_ram_mib} MiB)"
                        )
                    selected_workers.append(phone)

                # Mutual exclusion: stop Single-Phone / legacy cluster before starting RPC cluster
                self.server.router.stop_active_inference()
                self.server.cluster.teardown_all()

                _, kv_mode = estimate_kv_cache_mib(classified.metadata, ctx_size)
                mac_safe = detect_mac_memory()["safe_mib"] if include_mac_gpu else 0
                self.server.rpc_pooled_ram = {
                    "safe_mib": sum(w.safe_ram_mib for w in selected_workers) + mac_safe,
                    "model_mib": classified.size_mib,
                }
                self.server.rpc_kv_mode = kv_mode

                st = rpc.start_cluster(
                    classified,
                    selected_workers,
                    include_mac_gpu=include_mac_gpu,
                    manual_tensor_split=tensor_split,
                )
                self.server.rpc_active = True
                if self.server.gateway_server is not None:
                    gateway.set_backend(self.server.gateway_server, self.server.rpc_backend)
                self.send(202, st)
                return

            if path == "/api/cluster/stop":
                st = rpc.stop()
                self.server.rpc_active = False
                if self.server.gateway_server is not None:
                    gateway.set_backend(self.server.gateway_server, self.server.default_backend)
                self.send(200, st)
                return
        except (EdgeError, ValueError, TypeError) as err:
            self.send(400, {"error": str(err)})

    def _pick_gguf_path(self):
        if os.environ.get("JUNKYARD_HEADLESS") == "1":
            return None
        picker = getattr(self.server, "pick_gguf_callback", None)
        if callable(picker):
            try:
                return picker()
            except Exception:
                return None
        if sys.platform == "darwin":
            try:
                proc = subprocess.run(
                    [
                        "osascript",
                        "-e",
                        'POSIX path of (choose file of type {"gguf"} '
                        'with prompt "Select a local GGUF model")',
                    ],
                    shell=False,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
        return None

    def _read_json_body(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 <= size < 32768:
            raise ValueError
        if size == 0:
            return {}
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError
        return data

    def _handle_cluster_post(self):
        try:
            body = self._read_json_body()
        except (ValueError, TypeError):
            self.send(400, {"error": "Invalid JSON request body"})
            return
        cluster = self.server.cluster
        try:
            if self.path == "/api/cluster/refresh":
                cluster.refresh()
                self.send(200, cluster.snapshot())
            elif self.path == "/api/cluster/select":
                action = body.get("action")
                device_id = body.get("device_id")
                if action == "all":
                    cluster.select_all()
                elif action in ("none", "deselect_all"):
                    cluster.deselect_all()
                elif action == "auto":
                    cluster.auto_select(body.get("model"), body.get("context"))
                elif action == "set":
                    ids = body.get("device_ids")
                    if not isinstance(ids, list):
                        raise EdgeError("device_ids must be a list")
                    cluster.set_selection(ids)
                elif action == "select" and isinstance(device_id, str):
                    cluster.select(device_id)
                elif action == "deselect" and isinstance(device_id, str):
                    cluster.deselect(device_id)
                elif action == "exclude" and isinstance(device_id, str):
                    cluster.exclude(device_id)
                elif action == "include" and isinstance(device_id, str):
                    cluster.include(device_id)
                else:
                    self.send(400, {"error": "Unsupported selection action"})
                    return
                cluster.recalculate_plan()
                self.send(200, cluster.snapshot())
            elif self.path == "/api/cluster/form":
                if self.server.rpc_active:
                    self.server.rpc_cluster.stop()
                    self.server.rpc_active = False
                    if self.server.gateway_server is not None:
                        gateway.set_backend(
                            self.server.gateway_server, self.server.default_backend
                        )
                selected = cluster.selected_devices()
                has_real = any(not d.simulated for d in selected)
                async_default = has_real
                async_prov = bool(body.get("async", async_default))
                ctx = body.get("context_size", body.get("context"))
                snap = cluster.form_cluster(
                    model_name=body.get("model"),
                    model_id=body.get("model_id"),
                    model_path=body.get("model_path"),
                    context=int(ctx) if ctx is not None else None,
                    stop_inference=bool(body.get("stop_inference", False)),
                    async_provision=async_prov,
                )
                self.send(202 if async_prov and has_real else 200, snap)
            elif self.path == "/api/cluster/worker":
                action = body.get("action")
                device_id = body.get("device_id", "")
                stop_inf = bool(body.get("stop_inference", False))
                if action == "add":
                    snap = cluster.add_worker(device_id, stop_inference=stop_inf)
                elif action == "remove":
                    snap = cluster.remove_worker(device_id, stop_inference=stop_inf)
                elif action == "stop":
                    snap = cluster.stop_worker(device_id)
                elif action == "restart":
                    snap = cluster.restart_worker(device_id)
                elif action == "recalculate":
                    ctx = body.get("context_size", body.get("context"))
                    snap = cluster.recalculate_plan(
                        model_name=body.get("model"),
                        context=int(ctx) if ctx is not None else None,
                        model_path=body.get("model_path"),
                    )
                elif action == "rebalance":
                    snap = cluster.rebalance(stop_inference=stop_inf)
                else:
                    self.send(400, {"error": "Unsupported worker action"})
                    return
                self.send(200, snap)
            elif self.path == "/api/cluster/mock":
                action = body.get("action", "add")
                if action == "add":
                    count = int(body.get("count", 1))
                    if not 1 <= count <= 32:
                        raise EdgeError("Batch mock add count must be 1..32")
                    existing = len(cluster.available_devices())
                    for offset in range(1, count + 1):
                        idx = existing + offset
                        did = (
                            body.get("device_id")
                            if count == 1 and body.get("device_id")
                            else f"mock-phone-{idx}"
                        )
                        label = (
                            body.get("label")
                            if count == 1 and body.get("label")
                            else f"Mock Phone {idx}"
                        )
                        default_avail = 2800 + (idx % 3) * 400
                        cluster.mock_backend.upsert(
                            DeviceInfo(
                                device_id=did,
                                label=label,
                                transport="mock",
                                authorized=bool(body.get("authorized", True)),
                                status=str(body.get("status", "online")),
                                architecture=str(body.get("architecture", "arm64-v8a")),
                                total_ram_mb=int(body.get("total_ram_mb", 6144)),
                                available_ram_mb=int(body.get("available_ram_mb", default_avail)),
                                cpu_cores=int(body.get("cpu_cores", 8)),
                                cpu_score=float(body.get("cpu_score", 60.0 + (idx % 4) * 12.0)),
                                bandwidth_mbps=float(body.get("bandwidth_mbps", 320.0)),
                                simulated=True,
                            )
                        )
                elif action == "remove":
                    cluster.mock_backend.remove(str(body.get("device_id", "")))
                elif action == "disconnect":
                    cluster.mock_backend.set_status(str(body.get("device_id", "")), "disconnected")
                else:
                    self.send(400, {"error": "Unsupported mock action"})
                    return
                cluster.refresh()
                self.send(200, cluster.snapshot())
        except (EdgeError, ValueError, TypeError) as err:
            self.send(400, {"error": str(err)})

    def do_POST(self):
        if self.path in _RPC_CLUSTER_POST_ROUTES:
            if not self.local_request():
                self.send(403, {"error": "Local origin required"})
                return
            if not self._require_bearer():
                return
            self._handle_rpc_cluster_post(self.path)
            return
        if self.path == "/v1/chat/completions":
            if not self.local_request():
                self.send(403, {"error": "Local origin required"})
                return
            if not self._require_bearer():
                return
            size = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(size) if size > 0 else b""
            self._proxy_openai_request("POST", self.path, body)
            return
        # Require browser Origin; no CORS, no credentials sent to a browser.
        if not self.local_request() or not self.headers.get("Origin"):
            self.send(403, {"error": "Same-origin browser request required"})
            return
        if self.path == "/api/desktop/open-chat":
            chat_url = f"http://127.0.0.1:{self.server.server_port}/?view=chat"
            if os.environ.get("JUNKYARD_HEADLESS") != "1":
                try:
                    webbrowser.open(chat_url)
                except Exception:
                    pass
            self.send(200, {"opened": True, "chat_url": chat_url})
            return
        if self.path == "/api/desktop/pick-gguf":
            selected_path = self._pick_gguf_path()
            self.send(200, {"path": selected_path, "cancelled": selected_path is None})
            return
        if self.path == "/api/models/local":
            try:
                body = self._read_json_body()
                entry = add_custom_model(body.get("path", ""), body.get("name"))
                self.send(200, {"model": entry, "models": merged_local_models()})
            except (EdgeError, ValueError, TypeError) as err:
                self.send(400, {"error": str(err)})
            return
        if self.path.startswith("/api/cluster/"):
            self._handle_cluster_post()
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
        active_url = get_active_inference_base_url(self.server)
        is_rpc = active_url == self.server.rpc_backend
        cluster_snap = self.server.cluster.snapshot()
        use_cluster_router = (not is_rpc) and bool(
            cluster_snap.get("active_workers") or cluster_snap.get("provisions")
        )
        if use_cluster_router and not self.server.router.get_ready_workers():
            self.send(503, {"error": "No READY active workers in cluster"})
            return

        if not self.server.inference_lock.acquire(blocking=False):
            self.send(429, {"error": "One request at a time; wait for the current response"})
            return
        try:
            if is_rpc:
                rpc_timeout = max(self.server.client.config.timeout, 120.0)
                rpc_client = Client(
                    Config(active_url, self.server.client.config.key, rpc_timeout)
                )
                rpc_client.observation_context = {
                    "execution_mode": "REAL_DEVICE",
                    "mode_source": "rpc_cluster",
                }
                if body.get("stream") is True:
                    self.stream_chat(
                        messages,
                        max_tokens,
                        body.get("alternate") is True,
                        client_override=rpc_client,
                    )
                else:
                    result = rpc_client.chat(prompt, max_tokens=max_tokens)
                    self.update_stats(result)
                    self.send(200, result)
            elif use_cluster_router:
                if body.get("stream") is True:
                    self._stream_router_sse(
                        messages, max_tokens, body.get("alternate") is True
                    )
                else:
                    result = self.server.router.chat(
                        messages,
                        max_tokens=max_tokens,
                        temperature=0.7 if body.get("alternate") is True else 0.0,
                    )
                    self.update_stats(result)
                    self.send(200, result)
            elif body.get("stream") is True:
                self.stream_chat(messages, max_tokens, body.get("alternate") is True)
            else:
                result = self.server.client.chat(prompt, max_tokens=max_tokens)
                self.update_stats(result)
                self.send(200, result)
        except (NoReadyWorkerError, WorkerUnavailableError) as error:
            self.update_stats({"error": str(error)})
            self.send(503, {"error": str(error)})
        except EdgeError as error:
            self.update_stats({"error": str(error)})
            self.send(502, {"error": str(error)})
        finally:
            self.server.inference_lock.release()

    def _stream_router_sse(self, messages, max_tokens, alternate):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()

        def write_sse(payload):
            raw = payload if isinstance(payload, str) else json.dumps(payload)
            self.wfile.write(f"data: {raw}\n\n".encode())
            self.wfile.flush()

        def emit(kind, **fields):
            if kind == "delta":
                write_sse({"choices": [{"delta": {"content": fields.get("text", "")}}]})

        try:
            result = self.server.router.stream_chat(
                messages,
                downstream=self.connection,
                emit=emit,
                max_tokens=max_tokens,
                temperature=0.7 if alternate else 0.0,
            )
            self.update_stats(result)
            write_sse(
                {
                    "worker_serial": result.get("worker_serial"),
                    "model": result.get("model"),
                    "simulated": result.get("simulated"),
                    "latency_s": result.get("latency_s"),
                    "latency_ms": result.get("latency_ms"),
                    "timings": result.get("timings"),
                    "receipt": result.get("receipt"),
                }
            )
            write_sse("[DONE]")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except EdgeError as err:
            self.update_stats({"error": str(err)})
            try:
                write_sse({"error": str(err)})
                write_sse("[DONE]")
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_DELETE(self):
        if not self.local_request() or not self.headers.get("Origin"):
            self.send(403, {"error": "Same-origin browser request required"})
            return
        if self.path != "/api/models/local":
            self.send(404, {"error": "Not found"})
            return
        try:
            body = self._read_json_body()
            target = body.get("path") or body.get("id") or ""
            removed = remove_custom_model(target)
            self.send(200, {"removed": removed, "models": merged_local_models()})
        except (EdgeError, ValueError, TypeError) as err:
            self.send(400, {"error": str(err)})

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

    def stream_chat(self, messages, max_tokens, alternate, client_override=None):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(kind, **fields):
            self.wfile.write(json.dumps({"type": kind, **fields}).encode() + b"\n")
            self.wfile.flush()

        target_client = client_override or self.server.client
        result = target_client.stream_chat(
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
        worker_label=None,
        rpc_active=False,
        rpc_topology=[],
    )
    server.state_lock = threading.Lock()
    server.inference_lock = threading.Lock()
    server.cluster = ClusterManager()
    server.router = InferenceRouter(server.cluster)
    server.rpc_cluster = RpcClusterManager()
    server.rpc_active = False
    server.rpc_backend = f"http://127.0.0.1:{COORDINATOR_PORT}"
    server.default_backend = config.base
    server.gateway_server = None
    server.get_active_inference_base_url = lambda: get_active_inference_base_url(server)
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
