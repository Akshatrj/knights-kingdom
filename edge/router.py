"""Thread-safe inference router connecting localhost Chat UI/API to READY cluster workers."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from . import recorder
from .client import Client
from .config import Config, EdgeError, read_key
from .provisioner import ProvisioningStage
from .streaming import post_stream


class WorkerUnavailableError(EdgeError):
    """Raised when a selected active worker cannot serve an inference request."""


class NoReadyWorkerError(WorkerUnavailableError):
    """Raised when no READY active workers are available to handle inference."""


class InferenceRouter:
    """Routes chat completions to READY active workers with locking, failover, and receipts."""

    def __init__(
        self,
        cluster_manager,
        flight_recorder: Callable[[dict], None] | None = None,
        key_loader: Callable[[], str] | None = None,
        mock_responder: Callable[[dict, list[dict], int, float], dict] | None = None,
    ):
        self.cluster_manager = cluster_manager
        self.flight_recorder = flight_recorder or recorder.record
        self.key_loader = key_loader or read_key
        self.mock_responder = mock_responder
        self._lock = threading.Lock()
        self._active_requests = 0
        self._in_flight: dict[str, int] = {}

    @property
    def active_request_count(self) -> int:
        with self._lock:
            return self._active_requests

    def stop_active_inference(self) -> None:
        """Force-clear active inference state when the user requests safe reconfiguration."""
        with self._lock:
            self._active_requests = 0
            self._in_flight.clear()
            self.cluster_manager.inference_active = False

    def get_ready_workers(self) -> list[dict]:
        """Return only active_workers whose provision.stage == READY and have a valid endpoint."""
        snap = self.cluster_manager.snapshot()
        provisions = snap.get("provisions") or {}
        ready: list[dict] = []
        for worker in snap.get("active_workers") or []:
            if worker.get("status") != "running":
                continue
            did = worker["device_id"]
            prov = worker.get("provision") or provisions.get(did) or {}
            if prov.get("stage") != ProvisioningStage.READY.value:
                continue
            if not worker.get("simulated") and not prov.get("base_url"):
                continue
            entry = dict(worker)
            entry["provision"] = prov
            ready.append(entry)
        return ready

    def select_worker(
        self,
        preferred_serial: str | None = None,
        exclude_serials: set[str] | None = None,
    ) -> dict:
        """Select best READY worker by least in-flight load weighted by partition_ratio."""
        excluded = exclude_serials or set()
        candidates = [w for w in self.get_ready_workers() if w["device_id"] not in excluded]
        if not candidates:
            raise NoReadyWorkerError(
                "No READY active workers in cluster. Form a cluster or wait for provisioning."
            )
        if preferred_serial:
            for w in candidates:
                if w["device_id"] == preferred_serial:
                    return w

        with self._lock:
            def _score(w: dict) -> tuple[float, float, str]:
                did = w["device_id"]
                in_flight = self._in_flight.get(did, 0)
                ratio = max(0.05, float(w.get("partition_ratio") or 0.1))
                return ((in_flight + 1) / ratio, -ratio, did)

            return min(candidates, key=_score)

    @staticmethod
    def _normalize_messages(messages_or_prompt) -> list[dict]:
        if isinstance(messages_or_prompt, str):
            text = messages_or_prompt.strip()
            if not text:
                raise EdgeError("Prompt cannot be empty")
            return [{"role": "user", "content": text}]
        if isinstance(messages_or_prompt, list) and messages_or_prompt:
            return messages_or_prompt
        raise EdgeError("Expected a non-empty prompt string or messages list")

    def _record_event(
        self,
        *,
        worker: dict,
        model_id: str,
        model_sha256: str | None,
        latency_ms: float,
        tokens_generated: int | None,
        success: bool,
        error_type: str | None = None,
        http_status: int | None = None,
    ) -> dict:
        simulated = bool(worker.get("simulated"))
        event = {
            "schema_version": 1,
            "timestamp": datetime.now(UTC).isoformat(),
            "request_id": str(uuid.uuid4()),
            "execution_mode": "SIMULATED" if simulated else "REAL_DEVICE",
            "mode_source": "mock_response" if simulated else "managed_server",
            "source": "client",
            "device_name": None if simulated else worker.get("device_id"),
            "model_name": model_id,
            "model_sha256": None if simulated else model_sha256,
            "cpu_threads": worker.get("provision", {}).get("threads"),
            "gpu_layers": 0,
            "context_size": worker.get("provision", {}).get("context_size"),
            "generated_tokens": tokens_generated,
            "latency_s": round(latency_ms / 1000.0, 4),
            "generation_tokens_per_second": (
                round(tokens_generated / max(0.001, latency_ms / 1000.0), 2)
                if tokens_generated is not None
                else None
            ),
            "success": success,
            "error_type": error_type,
            "http_status": http_status,
        }
        try:
            self.flight_recorder(event)
        except Exception:
            pass
        return event

    def _dispatch_one(
        self,
        worker: dict,
        messages: list[dict],
        *,
        model: str | None,
        max_tokens: int,
        temperature: float,
        stream: bool,
        timeout: float,
    ) -> dict:
        serial = worker["device_id"]
        prov = worker.get("provision") or {}
        model_id = model or prov.get("model_id") or self.cluster_manager.model_name
        started = time.perf_counter()

        if worker.get("simulated"):
            if self.mock_responder:
                raw = self.mock_responder(worker, messages, max_tokens, temperature)
                content = raw.get("content", "")
                tokens = raw.get("tokens_generated", max(1, len(content.split())))
            else:
                last_user = next(
                    (m["content"] for m in reversed(messages) if m.get("role") == "user"),
                    "",
                )
                content = (
                    f"[SIMULATED reply from {worker.get('label', serial)} ({serial})]: "
                    f"Processed {len(last_user)} prompt chars."
                )
                tokens = max(1, len(content.split()))
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            # Track simulated task count on the active worker only.
            with self.cluster_manager._lock:
                self.cluster_manager.executed_tasks[serial] = (
                    self.cluster_manager.executed_tasks.get(serial, 0) + 1
                )
            receipt = self._record_event(
                worker=worker,
                model_id=f"SIMULATED-{model_id}",
                model_sha256=None,
                latency_ms=latency_ms,
                tokens_generated=tokens,
                success=True,
                http_status=200,
            )
            return {
                "worker_serial": serial,
                "model": f"SIMULATED-{model_id}",
                "content": content,
                "latency_ms": latency_ms,
                "latency_s": round(latency_ms / 1000.0, 4),
                "tokens_generated": tokens,
                "timings": {
                    "predicted_n": tokens,
                    "predicted_per_second": round(tokens / max(0.001, latency_ms / 1000.0), 2),
                },
                "simulated": True,
                "receipt": receipt,
            }

        base_url = prov.get("base_url")
        if not base_url:
            raise WorkerUnavailableError(f"Worker {serial} has no forwarded base_url")
        key = self.key_loader()
        client = Client(Config(base_url, key, timeout=timeout))
        body = {
            "model": model_id,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        try:
            resp = client.request("/v1/chat/completions", body)
            choices = resp.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                raise EdgeError("Malformed response: missing choices")
            msg = choices[0].get("message") or {}
            content = msg.get("content", "")
            usage = resp.get("usage") or {}
            timings = resp.get("timings") or {}
            tokens = usage.get("completion_tokens", timings.get("predicted_n"))
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            receipt = self._record_event(
                worker=worker,
                model_id=resp.get("model") or model_id,
                model_sha256=prov.get("model_sha256"),
                latency_ms=latency_ms,
                tokens_generated=tokens,
                success=True,
                http_status=200,
            )
            return {
                "worker_serial": serial,
                "model": resp.get("model") or model_id,
                "content": content,
                "latency_ms": latency_ms,
                "latency_s": round(latency_ms / 1000.0, 4),
                "tokens_generated": tokens,
                "timings": timings,
                "simulated": False,
                "receipt": receipt,
            }
        except EdgeError as err:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self._record_event(
                worker=worker,
                model_id=model_id,
                model_sha256=prov.get("model_sha256"),
                latency_ms=latency_ms,
                tokens_generated=None,
                success=False,
                error_type="network" if "Cannot reach" in str(err) else "http_error",
            )
            raise WorkerUnavailableError(str(err)) from err

    def chat(
        self,
        messages_or_prompt,
        *,
        model: str | None = None,
        max_tokens: int = 256,
        temperature: float = 0.0,
        stream: bool = False,
        preferred_serial: str | None = None,
        timeout: float = 120.0,
    ) -> dict:
        """Dispatch a chat completion to a READY active worker with failover."""
        messages = self._normalize_messages(messages_or_prompt)
        worker = self.select_worker(preferred_serial=preferred_serial)
        serial = worker["device_id"]

        with self._lock:
            self._active_requests += 1
            self.cluster_manager.inference_active = True
            self._in_flight[serial] = self._in_flight.get(serial, 0) + 1

        current_serial = serial
        try:
            try:
                return self._dispatch_one(
                    worker,
                    messages,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stream=stream,
                    timeout=timeout,
                )
            except WorkerUnavailableError:
                # Prune disconnected worker and retry once on another READY worker if available.
                self.cluster_manager.refresh()
                fallback = self.select_worker(exclude_serials={current_serial})
                fb_serial = fallback["device_id"]
                with self._lock:
                    self._in_flight[current_serial] = max(
                        0, self._in_flight.get(current_serial, 1) - 1
                    )
                    self._in_flight[fb_serial] = self._in_flight.get(fb_serial, 0) + 1
                current_serial = fb_serial
                return self._dispatch_one(
                    fallback,
                    messages,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    stream=stream,
                    timeout=timeout,
                )
        finally:
            with self._lock:
                self._in_flight[current_serial] = max(
                    0, self._in_flight.get(current_serial, 1) - 1
                )
                self._active_requests = max(0, self._active_requests - 1)
                if self._active_requests == 0:
                    self.cluster_manager.inference_active = False

    def _stream_one(
        self,
        worker: dict,
        messages: list[dict],
        *,
        downstream,
        emit: Callable[..., None],
        model: str | None,
        max_tokens: int,
        temperature: float,
        timeout: float,
    ) -> dict:
        serial = worker["device_id"]
        prov = worker.get("provision") or {}
        model_id = model or prov.get("model_id") or self.cluster_manager.model_name
        started = time.perf_counter()

        if worker.get("simulated"):
            if self.mock_responder:
                raw = self.mock_responder(worker, messages, max_tokens, temperature)
                content = raw.get("content", "")
                tokens = raw.get("tokens_generated", max(1, len(content.split())))
            else:
                last_user = next(
                    (m["content"] for m in reversed(messages) if m.get("role") == "user"),
                    "",
                )
                content = (
                    f"[SIMULATED reply from {worker.get('label', serial)} ({serial})]: "
                    f"Processed {len(last_user)} prompt chars."
                )
                tokens = max(1, len(content.split()))

            words = content.split(" ")
            for idx, word in enumerate(words):
                piece = word if idx == len(words) - 1 else word + " "
                emit("delta", text=piece)

            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            with self.cluster_manager._lock:
                self.cluster_manager.executed_tasks[serial] = (
                    self.cluster_manager.executed_tasks.get(serial, 0) + 1
                )
            receipt = self._record_event(
                worker=worker,
                model_id=f"SIMULATED-{model_id}",
                model_sha256=None,
                latency_ms=latency_ms,
                tokens_generated=tokens,
                success=True,
                http_status=200,
            )
            return {
                "worker_serial": serial,
                "model": f"SIMULATED-{model_id}",
                "content": content,
                "latency_ms": latency_ms,
                "latency_s": round(latency_ms / 1000.0, 4),
                "tokens_generated": tokens,
                "timings": {
                    "predicted_n": tokens,
                    "predicted_per_second": round(tokens / max(0.001, latency_ms / 1000.0), 2),
                },
                "simulated": True,
                "receipt": receipt,
            }

        base_url = prov.get("base_url")
        if not base_url:
            raise WorkerUnavailableError(f"Worker {serial} has no forwarded base_url")
        key = self.key_loader()
        body = json.dumps(
            {
                "model": model_id,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "stream": True,
                "stream_options": {"include_usage": True},
                "chat_template_kwargs": {"enable_thinking": False},
            }
        ).encode()
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }
        interrupted = threading.Event()
        pieces: list[str] = []
        usage: dict = {}
        timings: dict = {}
        resp_model = model_id
        try:
            with post_stream(
                base_url.rstrip("/") + "/v1/chat/completions",
                body,
                headers,
                downstream,
                timeout,
                interrupted,
            ) as response:
                if response.status >= 400:
                    raise EdgeError(f"HTTP {response.status}: upstream worker error")
                while True:
                    raw_line = response.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode(errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    chunk = json.loads(payload)
                    resp_model = chunk.get("model") or resp_model
                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
                    if isinstance(chunk.get("timings"), dict):
                        timings = chunk["timings"]
                    choices = chunk.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if text:
                            pieces.append(text)
                            emit("delta", text=text)
        except Exception as err:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self._record_event(
                worker=worker,
                model_id=resp_model,
                model_sha256=prov.get("model_sha256"),
                latency_ms=latency_ms,
                tokens_generated=None,
                success=False,
                error_type="interrupted" if interrupted.is_set() else "network",
            )
            if interrupted.is_set():
                raise EdgeError("interrupted") from err
            raise WorkerUnavailableError(str(err)) from err

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        tokens = usage.get("completion_tokens", timings.get("predicted_n"))
        receipt = self._record_event(
            worker=worker,
            model_id=resp_model,
            model_sha256=prov.get("model_sha256"),
            latency_ms=latency_ms,
            tokens_generated=tokens,
            success=True,
            http_status=200,
        )
        return {
            "worker_serial": serial,
            "model": resp_model,
            "content": "".join(pieces),
            "latency_ms": latency_ms,
            "latency_s": round(latency_ms / 1000.0, 4),
            "tokens_generated": tokens,
            "timings": timings,
            "simulated": False,
            "receipt": receipt,
        }

    def stream_chat(
        self,
        messages_or_prompt,
        *,
        downstream,
        emit: Callable[..., None],
        model: str | None = None,
        max_tokens: int = 256,
        temperature: float = 0.0,
        preferred_serial: str | None = None,
        timeout: float = 120.0,
    ) -> dict:
        """Stream chat completion tokens incrementally from a READY active worker."""
        messages = self._normalize_messages(messages_or_prompt)
        worker = self.select_worker(preferred_serial=preferred_serial)
        serial = worker["device_id"]

        with self._lock:
            self._active_requests += 1
            self.cluster_manager.inference_active = True
            self._in_flight[serial] = self._in_flight.get(serial, 0) + 1

        current_serial = serial
        try:
            try:
                return self._stream_one(
                    worker,
                    messages,
                    downstream=downstream,
                    emit=emit,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout,
                )
            except WorkerUnavailableError:
                self.cluster_manager.refresh()
                fallback = self.select_worker(exclude_serials={current_serial})
                fb_serial = fallback["device_id"]
                with self._lock:
                    self._in_flight[current_serial] = max(
                        0, self._in_flight.get(current_serial, 1) - 1
                    )
                    self._in_flight[fb_serial] = self._in_flight.get(fb_serial, 0) + 1
                current_serial = fb_serial
                return self._stream_one(
                    fallback,
                    messages,
                    downstream=downstream,
                    emit=emit,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout,
                )
        finally:
            with self._lock:
                self._in_flight[current_serial] = max(
                    0, self._in_flight.get(current_serial, 1) - 1
                )
                self._active_requests = max(0, self._active_requests - 1)
                if self._active_requests == 0:
                    self.cluster_manager.inference_active = False
