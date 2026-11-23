"""Best-effort, metadata-only inference receipts. No hardware-attestation claims."""

import argparse
import atexit
import csv
import fcntl
import io
import json
import math
import os
import platform
import queue
import re
import threading
import time
import uuid
from datetime import datetime, UTC
from pathlib import Path

from .config import private_dir
from .preflight import command, mem_available

FIELDS = (
    "schema_version",
    "timestamp",
    "request_id",
    "execution_mode",
    "mode_source",
    "source",
    "device_name",
    "model_name",
    "model_sha256",
    "configuration_source",
    "execution_backend",
    "cpu_threads",
    "gpu_layers",
    "context_size",
    "prompt_tokens",
    "generated_tokens",
    "latency_s",
    "generation_tokens_per_second",
    "ram_before_mb",
    "ram_after_mb",
    "battery_temperature_c",
    "battery_sampled_at",
    "success",
    "error_type",
    "http_status",
)
MODES = {"REAL_DEVICE", "MAC_LOCAL", "SIMULATED"}
SOURCES = {"managed_server", "client", "local_cli"}
ERRORS = {
    "timeout",
    "network",
    "http_error",
    "malformed_response",
    "model_unavailable",
    "process_exit",
    "interrupted",
    "unknown",
}


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value if value >= 0 else None
    return None


def label(value):
    # Never keep model filesystem paths, URLs, user-assigned hostnames or device identifiers.
    if not isinstance(value, str):
        return None
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._+()-]{0,95}", value) else None


def enum(value, allowed, default=None):
    return value if isinstance(value, str) and value in allowed else default


def sanitize(event):
    """Allowlist at every persistence/export boundary; never serialize an exception or payload."""
    if not isinstance(event, dict):
        return None
    try:
        request_id = str(uuid.UUID(event["request_id"]))
        timestamp = datetime.fromisoformat(event["timestamp"])
        if timestamp.tzinfo is None:
            return None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    clean = dict.fromkeys(FIELDS)
    clean.update(
        schema_version=1,
        timestamp=timestamp.astimezone(UTC).isoformat(),
        request_id=request_id,
        execution_mode=enum(event.get("execution_mode"), MODES),
        mode_source=enum(
            event.get("mode_source"),
            {"phone_runtime", "mac_runtime", "mock_response", "unavailable"},
            "unavailable",
        ),
        source=enum(event.get("source"), SOURCES, "client"),
        device_name=label(event.get("device_name")),
        model_name=label(event.get("model_name")),
        configuration_source="managed_server"
        if event.get("configuration_source") == "managed_server"
        else None,
        execution_backend="CPU" if event.get("execution_backend") == "CPU" else None,
        success=event.get("success") is True,
        error_type=enum(event.get("error_type"), ERRORS),
    )
    sha = event.get("model_sha256")
    clean["model_sha256"] = (
        sha if isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha) else None
    )
    for key in (
        "cpu_threads",
        "gpu_layers",
        "context_size",
        "prompt_tokens",
        "generated_tokens",
        "latency_s",
        "generation_tokens_per_second",
        "ram_before_mb",
        "ram_after_mb",
        "battery_temperature_c",
        "battery_sampled_at",
        "http_status",
    ):
        clean[key] = number(event.get(key))
    if clean["success"]:
        clean["error_type"] = None
    return clean


def log_path():
    return Path(
        os.environ.get(
            "EDGE_FLIGHT_LOG", Path.home() / ".local/state/junkyard-edge/flight-recorder.jsonl"
        )
    )


def read_events(path=None, mode=None):
    """A truncated last line or corrupt record cannot hide the other observations."""
    events, ids = [], set()
    try:
        with Path(path or log_path()).open() as f:
            for line in f:
                try:
                    event = sanitize(json.loads(line))
                except (ValueError, TypeError):
                    continue
                if event and event["request_id"] not in ids:
                    ids.add(event["request_id"])
                    if mode is None or event["execution_mode"] == mode:
                        events.append(event)
    except OSError:
        pass
    return events


def export(events, kind):
    events = [clean for event in events if (clean := sanitize(event))]
    if kind == "json":
        return json.dumps(events, indent=2, allow_nan=False).encode()
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(events)
    return buf.getvalue().encode()


class Recorder:
    """Bounded non-blocking producer; one background writer, private append-only JSONL."""

    def __init__(self, path):
        self.path = Path(path)
        self.queue = queue.Queue(maxsize=256)
        self.dropped = 0
        self.write_errors = 0
        self.thread = threading.Thread(target=self._work, daemon=True, name="edge-flight-recorder")
        self.thread.start()

    def record(self, event):
        try:
            clean = sanitize(event)
            if clean:
                self.queue.put_nowait(clean)
        except Exception:
            self.dropped += 1

    def _append(self, event):
        private_dir(self.path.parent)
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags, 0o600)
        with os.fdopen(fd, "r+") as f:
            os.fchmod(f.fileno(), 0o600)
            # Cross-process lock and recent-ID dedupe prevent a phone client's mirror from
            # duplicating the gateway's canonical event in the same timeline.
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            tail = f.read()
            if event["request_id"] in tail:
                return
            if tail and not tail.endswith("\n"):
                f.write("\n")  # Keep appends readable after an interrupted write.
            f.write(json.dumps(event, separators=(",", ":"), allow_nan=False) + "\n")

    def _work(self):
        while True:
            event = self.queue.get()
            try:
                if event is None:
                    return
                self._append(event)
            except Exception:
                self.write_errors += 1
            finally:
                self.queue.task_done()

    def flush(self, timeout=0.5):
        deadline = time.monotonic() + timeout
        while self.queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.005)

    def close(self):
        self.flush()
        try:
            self.queue.put_nowait(None)
        except queue.Full:
            pass


_recorders = {}
_registry_lock = threading.Lock()


def get_recorder():
    path = log_path()
    with _registry_lock:
        if str(path) not in _recorders:
            _recorders[str(path)] = Recorder(path)
        return _recorders[str(path)]


def record(event):
    try:
        get_recorder().record(event)
    except Exception:
        pass  # Observability can never change inference success/failure.


@atexit.register
def close_recorders():
    for recorder in list(_recorders.values()):
        recorder.close()


class Observation:
    def __init__(self, context=None, source="client"):
        self.started = time.perf_counter()
        self.event = dict(context or {})
        self.event.update(
            request_id=str(uuid.uuid4()),
            timestamp=datetime.now(UTC).isoformat(),
            source=source,
        )

    def finish(self, result=None, error=None, status=None, after=None):
        event = {
            **self.event,
            **(after or {}),
            "success": error is None,
            "http_status": status,
            "latency_s": time.perf_counter() - self.started,
        }
        result = result if isinstance(result, dict) else {}
        if result.get("simulated") is True:
            event.update(
                execution_mode="SIMULATED",
                mode_source="mock_response",
                device_name=None,
                model_sha256=None,
                execution_backend=None,
                cpu_threads=None,
                gpu_layers=None,
                context_size=None,
                configuration_source=None,
                ram_before_mb=None,
                ram_after_mb=None,
                battery_temperature_c=None,
                battery_sampled_at=None,
            )
        event["model_name"] = event.get("model_name") or result.get("model")
        usage, timings = result.get("usage"), result.get("timings")
        usage = usage if isinstance(usage, dict) else {}
        timings = timings if isinstance(timings, dict) else {}
        event.update(
            prompt_tokens=usage.get("prompt_tokens", timings.get("prompt_n")),
            generated_tokens=usage.get("completion_tokens", timings.get("predicted_n")),
            generation_tokens_per_second=timings.get("predicted_per_second"),
        )
        if error is not None:
            # Store only enumerated categories; never exception strings (which can contain secrets).
            text = str(error)
            match = re.match(r"HTTP ([0-9]{3}):", text)
            if match and status is None:
                event["http_status"] = int(match[1])
            event["error_type"] = (
                text
                if text in ERRORS
                else "timeout"
                if "timed out" in text
                else "malformed_response"
                if "Malformed" in text
                else "model_unavailable"
                if "Model unavailable" in text
                else "http_error"
                if status or text.startswith("HTTP ")
                else "network"
                if "reach server" in text or "Network" in text
                else "unknown"
            )
        return sanitize(event)


def observe(context=None, source="client"):
    try:
        return Observation(context, source)
    except Exception:
        return None


def finish(observation, **kwargs):
    try:
        event = observation.finish(**kwargs) if observation else None
        if event:
            record(event)
        return event
    except Exception:
        return None


def client_receipt(observation, result=None, error=None, context=None):
    try:
        receipt = (
            sanitize((result or {}).get("edge_receipt"))
            if error is None
            else sanitize(getattr(error, "edge_receipt", None))
        )
        if receipt:
            record(receipt)
            return receipt
        if observation:
            observation.event.update(context or {})
        return finish(observation, result=result, error=error)
    except Exception:
        return None


class DeviceTelemetry:
    """Fresh cheap RAM samples; optional battery subprocess runs only in the background."""

    def __init__(self, configuration=None):
        sdk = command(["getprop", "ro.build.version.sdk"])
        android = bool(sdk and sdk.isdigit())
        self.context = {
            "execution_mode": "REAL_DEVICE"
            if android
            else "MAC_LOCAL"
            if platform.system() == "Darwin"
            else None,
            "mode_source": "phone_runtime"
            if android
            else "mac_runtime"
            if platform.system() == "Darwin"
            else "unavailable",
            "device_name": command(["getprop", "ro.product.model"]) if android else None,
            **(configuration or {}),
        }
        self.android = android
        self.battery = None
        self.sampled_at = None
        self.stop = threading.Event()
        self.thread = None
        if android:
            self.thread = threading.Thread(target=self._battery_loop, daemon=True)
            self.thread.start()

    def _sample_battery(self):
        try:
            raw = command(["termux-battery-status"])
            value = number(json.loads(raw).get("temperature")) if raw else None
            self.battery = value
            self.sampled_at = time.time() if value is not None else None
        except Exception:
            self.battery, self.sampled_at = None, None

    def _battery_loop(self):
        while not self.stop.is_set():
            self._sample_battery()
            self.stop.wait(30)

    def sample(self, phase):
        ram = None
        if self.android:
            try:
                ram = mem_available(Path("/proc/meminfo").read_text())
            except OSError:
                pass
        return {
            f"ram_{phase}_mb": ram,
            "battery_temperature_c": self.battery,
            "battery_sampled_at": self.sampled_at,
        }

    def close(self):
        self.stop.set()


def device_telemetry(configuration=None):
    try:
        return DeviceTelemetry(configuration)
    except Exception:
        return None


def sample(telemetry, phase):
    try:
        return telemetry.sample(phase) if telemetry else {}
    except Exception:
        return {}


def main():
    p = argparse.ArgumentParser(
        description="Export metadata-only observations; not hardware attestation"
    )
    p.add_argument("--format", choices=("json", "csv"), default="json")
    p.add_argument("--mode", choices=sorted(MODES))
    args = p.parse_args()
    print(export(read_events(mode=args.mode), args.format).decode(), end="\n")


if __name__ == "__main__":
    main()
