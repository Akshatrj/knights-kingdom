"""USB/ADB and simulated worker provisioning for dynamic N-device clusters."""

from __future__ import annotations

import hashlib
import logging
import re
import shlex
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from tools import package_phone

from .adb_util import get_resource_root, resolve_adb_binary
from .client import Client
from .config import Config, EdgeError, get_output_dir, key_path, read_key
from .discovery import DeviceInfo
from .scheduler import resolve_model_profile


SERIAL_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
DEFAULT_REMOTE_PORT = 8081
BOOTSTRAP_MAX_ATTEMPTS = 3
BOOTSTRAP_BACKOFF_SECONDS = (2.0, 5.0)
BOOTSTRAP_INJECTION_COOLDOWN_S = 15.0
BOOTSTRAP_HEALTH_POLL_INTERVAL_S = 1.5
KEYCODE_ENTER = "66"

logger = logging.getLogger(__name__)


class ProvisioningStage(StrEnum):
    PENDING = "PENDING"
    VERIFYING_LOCAL = "VERIFYING_LOCAL"
    PACKAGING = "PACKAGING"
    PUSHING_ARCHIVE = "PUSHING_ARCHIVE"
    PUSHING_MODEL = "PUSHING_MODEL"
    STARTING_WORKER = "STARTING_WORKER"
    FORWARDING_PORT = "FORWARDING_PORT"
    AWAITING_BOOTSTRAP = "AWAITING_BOOTSTRAP"
    BOOTSTRAP_FAILED = "BOOTSTRAP_FAILED"
    HEALTH_CHECKING = "HEALTH_CHECKING"
    READY = "READY"
    FAILED = "FAILED"
    STOPPED = "STOPPED"


def encode_adb_input_text(command: str) -> str:
    """Encode literal spaces as %s for `adb shell input text` without double-encoding."""
    return "%s".join(segment.replace(" ", "%s") for segment in command.split("%s"))


@dataclass
class WorkerProvisionState:
    """Live provisioning status and endpoint mapping for a single worker."""

    serial: str
    simulated: bool
    stage: ProvisioningStage = ProvisioningStage.PENDING
    execution_mode: str = "simulated"  # "debug_termux_run_as" | "fdroid_bootstrap" | "simulated"
    local_port: int | None = None
    remote_port: int = DEFAULT_REMOTE_PORT
    base_url: str | None = None
    model_id: str | None = None
    model_sha256: str | None = None
    threads: int = 4
    context_size: int = 1024
    bootstrap_command: str | None = None
    message: str = "Pending provisioning"
    error: str | None = None
    updated_at: float = 0.0

    def __post_init__(self):
        if not self.updated_at:
            self.updated_at = time.time()

    def to_dict(self) -> dict:
        data = asdict(self)
        data["stage"] = self.stage.value
        return data


class PortAllocator:
    """Thread-safe dynamic localhost port allocator with no fixed device cap."""

    def __init__(self, base_port: int = DEFAULT_REMOTE_PORT):
        self.base_port = base_port
        self._lock = threading.Lock()
        self._ports: dict[str, int] = {}

    @staticmethod
    def _is_available(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return True
            except OSError:
                return False

    def allocate(self, serial: str) -> int:
        with self._lock:
            if serial in self._ports:
                return self._ports[serial]
            used = set(self._ports.values())
            port = self.base_port
            while port <= 65535:
                if port not in used and self._is_available(port):
                    self._ports[serial] = port
                    return port
                port += 1
            raise EdgeError("No available local TCP ports on 127.0.0.1")

    def get(self, serial: str) -> int | None:
        with self._lock:
            return self._ports.get(serial)

    def release(self, serial: str) -> int | None:
        with self._lock:
            return self._ports.pop(serial, None)


StageCallback = Callable[[WorkerProvisionState], None]


class ProvisionerBackend(Protocol):
    """Protocol for real ADB and simulated provisioning backends."""

    def provision_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState: ...

    def health_check(self, serial: str, local_port: int) -> tuple[bool, str]: ...

    def stop_worker(self, serial: str) -> WorkerProvisionState: ...

    def restart_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState: ...

    def teardown_worker(self, serial: str) -> None: ...


def validate_serial(serial: str) -> str:
    if not serial or not SERIAL_RE.fullmatch(serial):
        raise EdgeError(f"Invalid ADB device serial: {serial!r}")
    return serial


def _default_health_probe(local_port: int, timeout: float = 3.0) -> tuple[bool, str]:
    """Verify both /health and authenticated inference via edge.client.Client."""
    try:
        key = read_key()
        client = Client(Config(f"http://127.0.0.1:{local_port}", key, timeout=timeout))
        client.health()
        client.auth_check()
        return True, "Health and auth checks passed"
    except EdgeError as err:
        return False, str(err)


class AdbProvisioner:
    """Provisions real Android phones over USB/ADB without root or SSH."""

    def __init__(
        self,
        adb_bin: str | None = None,
        port_allocator: PortAllocator | None = None,
        health_probe: Callable[[int, float], tuple[bool, str]] | None = None,
        cmd_timeout: float = 30.0,
        push_timeout: float = 300.0,
        health_timeout: float = 30.0,
        poll_interval: float = 0.5,
    ):
        self.adb_bin = adb_bin or resolve_adb_binary() or "adb"
        self.port_allocator = port_allocator or PortAllocator()
        self.health_probe = health_probe or _default_health_probe
        self.cmd_timeout = cmd_timeout
        self.push_timeout = push_timeout
        self.health_timeout = health_timeout
        self.poll_interval = poll_interval

        self._lock = threading.Lock()
        self._states: dict[str, WorkerProvisionState] = {}
        self._sha256_cache: dict[str, tuple[int, int, str]] = {}
        self._archive_built = False
        self._archive_lock = threading.Lock()

    def _emit(
        self,
        state: WorkerProvisionState,
        stage: ProvisioningStage,
        message: str,
        on_stage_change: StageCallback | None = None,
        **updates,
    ) -> WorkerProvisionState:
        state.stage = stage
        state.message = message
        state.updated_at = time.time()
        for k, v in updates.items():
            setattr(state, k, v)
        with self._lock:
            self._states[state.serial] = state
        if on_stage_change:
            on_stage_change(state)
        return state

    def _adb(
        self, serial: str, args: list[str], timeout: float | None = None
    ) -> subprocess.CompletedProcess:
        validate_serial(serial)
        return subprocess.run(
            [self.adb_bin, "-s", serial, *args],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout or self.cmd_timeout,
            check=False,
        )

    def _verify_local_artifacts(self, model_spec: dict) -> tuple[Path, str, Path]:
        model_file = Path(model_spec.get("path") or "").expanduser()
        if not model_file.is_file():
            raise EdgeError(f"Local GGUF model not found: {model_file}")
        stat_res = model_file.stat()
        cache_key = str(model_file)
        cached = self._sha256_cache.get(cache_key)
        if cached and cached[0] == stat_res.st_size and cached[1] == stat_res.st_mtime_ns:
            sha256 = cached[2]
        else:
            digest = hashlib.sha256()
            with model_file.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
            sha256 = digest.hexdigest()
            self._sha256_cache[cache_key] = (stat_res.st_size, stat_res.st_mtime_ns, sha256)

        expected_sha = model_spec.get("sha256")
        if expected_sha and sha256 != expected_sha:
            raise EdgeError(
                f"Local model SHA256 mismatch for {model_file.name}: "
                f"expected {expected_sha[:12]}..., got {sha256[:12]}..."
            )
        api_key_file = key_path()
        read_key(api_key_file, create=True)
        return model_file, sha256, api_key_file

    @staticmethod
    def _validate_archive(archive_path: Path) -> None:
        if not archive_path.is_file() or archive_path.stat().st_size < 1024:
            raise RuntimeError(
                f"Phone transfer archive is missing or empty (< 1024 bytes): {archive_path}"
            )
        try:
            with tarfile.open(archive_path, "r:gz") as tar:
                names = {m.lstrip("./") for m in tar.getnames()}
        except (OSError, tarfile.TarError) as err:
            raise RuntimeError(f"Phone transfer archive is unreadable: {err}") from err
        if "scripts/start-server.sh" not in names:
            raise RuntimeError(
                "Phone transfer archive is incomplete (missing scripts/start-server.sh)"
            )

    def _ensure_archive(self) -> Path:
        if getattr(sys, "frozen", False):
            resource_root = get_resource_root()
            for candidate in (
                resource_root / "resources" / "junkyard-edge-ai.tar.gz",
                resource_root / "junkyard-edge-ai.tar.gz",
            ):
                if candidate.is_file():
                    self._validate_archive(candidate)
                    return candidate
            raise RuntimeError(
                "Pre-bundled phone transfer archive not found in application resources"
            )

        archive_path = get_output_dir() / "junkyard-edge-ai.tar.gz"
        with self._archive_lock:
            needs_build = not self._archive_built
            if not needs_build:
                try:
                    self._validate_archive(archive_path)
                except RuntimeError:
                    needs_build = True
            if needs_build:
                package_phone.main()
                self._validate_archive(archive_path)
                self._archive_built = True
        return archive_path

    def _detect_mode(self, serial: str) -> str:
        proc = self._adb(serial, ["shell", "run-as", "com.termux", "true"])
        return "debug_termux_run_as" if proc.returncode == 0 else "fdroid_bootstrap"

    def _remote_model_matches(
        self, serial: str, remote_path: str, local_size: int, local_sha: str, mode: str
    ) -> bool:
        if mode == "debug_termux_run_as":
            cmd = [
                "shell",
                "run-as",
                "com.termux",
                "sh",
                "-c",
                f"wc -c < {shlex.quote(remote_path)} 2>/dev/null",
            ]
        else:
            cmd = ["shell", "sh", "-c", f"wc -c < {shlex.quote(remote_path)} 2>/dev/null"]
        proc = self._adb(serial, cmd)
        if proc.returncode != 0:
            return False
        try:
            remote_size = int(proc.stdout.strip())
        except ValueError:
            return False
        if remote_size != local_size:
            return False

        # Verify remote sha256 if sha256sum is available on device.
        quoted = shlex.quote(remote_path)
        sha_cmd = (
            ["shell", "run-as", "com.termux", "sh", "-c", f"sha256sum {quoted}"]
            if mode == "debug_termux_run_as"
            else ["shell", "sh", "-c", f"sha256sum {quoted}"]
        )
        sha_proc = self._adb(serial, sha_cmd, timeout=60.0)
        if sha_proc.returncode == 0 and sha_proc.stdout.strip():
            remote_sha = sha_proc.stdout.strip().split()[0]
            return remote_sha == local_sha
        return True

    def _build_bootstrap_script(
        self,
        stage_dir: str,
        model_name: str,
        threads: int,
        context_size: int,
        model_sha: str,
        model_id: str | None = None,
        min_ram_mib: int = 2560,
    ) -> str:
        fallback_threads = 2 if threads > 2 else threads
        is_preset = model_id in {"qwen3-1.7b", "qwen2.5-3b", "qwen3-4b"}
        return "\n".join(
            [
                "#!/usr/bin/env bash",
                "set -euo pipefail",
                f"STAGE={shlex.quote(stage_dir)}",
                f"MODEL_NAME={shlex.quote(model_name)}",
                'APP_DIR="$HOME/junkyard-edge-ai"',
                'KEY_DIR="$HOME/.config/junkyard-edge"',
                'MODEL_DIR="$HOME/models"',
                "if ! command -v llama-server >/dev/null 2>&1; then",
                '  echo "error: llama-server not found; run: bash scripts/install-termux.sh" >&2',
                "  exit 1",
                "fi",
                'if [ ! -s "$STAGE/$MODEL_NAME" ]; then',
                '  echo "error: Staged model missing or empty at $STAGE/$MODEL_NAME" >&2',
                "  exit 1",
                "fi",
                'if [ ! -s "$STAGE/$MODEL_NAME.sha256" ]; then',
                '  echo "error: Staged checksum sidecar missing at $STAGE/$MODEL_NAME.sha256" >&2',
                "  exit 1",
                "fi",
                'if command -v sha256sum >/dev/null 2>&1; then',
                f'  echo "{model_sha}  $STAGE/$MODEL_NAME" | sha256sum -c -',
                "fi",
                'mkdir -p "$APP_DIR" "$KEY_DIR" "$MODEL_DIR"',
                'chmod 700 "$KEY_DIR"',
                'tar -xzf "$STAGE/junkyard-edge-ai.tar.gz" -C "$APP_DIR"',
                'cp "$STAGE/api-key" "$KEY_DIR/api-key"',
                'chmod 600 "$KEY_DIR/api-key"',
                'ln -sf "$STAGE/$MODEL_NAME" "$MODEL_DIR/$MODEL_NAME"',
                'cp "$STAGE/$MODEL_NAME.sha256" "$MODEL_DIR/$MODEL_NAME.sha256"',
                'cd "$APP_DIR"',
                'export LLM_MODEL="$MODEL_DIR/$MODEL_NAME"',
                'export LLM_MODEL_PATH="$MODEL_DIR/$MODEL_NAME"',
                *(
                    [f"export LLM_MODEL_ID={shlex.quote(model_id)}"]
                    if is_preset and model_id
                    else []
                ),
                f"export LLM_CTX={context_size}",
                f"export LLM_MIN_RAM_MIB={max(512, int(min_ram_mib))}",
                f"export LLM_PORT={DEFAULT_REMOTE_PORT}",
                'export LLM_HOST="127.0.0.1"',
                'export LLM_KEYFILE="$KEY_DIR/api-key"',
                f'LLM_THREADS={threads} bash scripts/start-server.sh '
                '--model-path "$MODEL_DIR/$MODEL_NAME" || '
                f'LLM_THREADS={fallback_threads} bash scripts/start-server.sh '
                '--model-path "$MODEL_DIR/$MODEL_NAME"',
                "",
            ]
        )

    def health_check(self, serial: str, local_port: int) -> tuple[bool, str]:
        return self.health_probe(local_port, 3.0)

    def inject_bootstrap_command(self, serial: str, command: str) -> tuple[bool, str]:
        """Foreground Termux (best-effort) and inject `%s`-escaped command + KEYCODE_ENTER."""
        serial = validate_serial(serial)
        self._adb(
            serial,
            [
                "shell",
                "monkey",
                "-p",
                "com.termux",
                "-c",
                "android.intent.category.LAUNCHER",
                "1",
            ],
        )
        encoded = encode_adb_input_text(command)
        text_proc = self._adb(serial, ["shell", "input", "text", encoded])
        if text_proc.returncode != 0:
            err = text_proc.stderr.strip() or f"exit {text_proc.returncode}"
            return False, f"adb input text failed: {err}"
        enter_proc = self._adb(serial, ["shell", "input", "keyevent", KEYCODE_ENTER])
        if enter_proc.returncode != 0:
            err = enter_proc.stderr.strip() or f"exit {enter_proc.returncode}"
            return False, f"adb keyevent {KEYCODE_ENTER} failed: {err}"
        return True, "Injected bootstrap command into Termux"

    def _is_worker_process_active(self, serial: str) -> bool:
        """Check whether llama-server or edge.server is already running/starting on device."""
        proc = self._adb(
            serial,
            ["shell", "pgrep", "-f", "llama-server|edge\\.server|bootstrap\\.sh"],
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())

    def attempt_bootstrap_injection(
        self,
        serial: str,
        command: str,
        local_port: int,
        *,
        sleep_fn: Callable[[float], object] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        cooldown_s: float = BOOTSTRAP_INJECTION_COOLDOWN_S,
        poll_interval_s: float = BOOTSTRAP_HEALTH_POLL_INTERVAL_S,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        """Try Termux bootstrap injection up to BOOTSTRAP_MAX_ATTEMPTS with cooldown polling."""
        serial = validate_serial(serial)
        with self._lock:
            state = self._states.get(serial) or WorkerProvisionState(
                serial=serial,
                simulated=False,
                stage=ProvisioningStage.AWAITING_BOOTSTRAP,
                execution_mode="fdroid_bootstrap",
                local_port=local_port,
                base_url=f"http://127.0.0.1:{local_port}",
                bootstrap_command=command,
            )

        last_reason = "Worker did not become healthy"
        for attempt in range(1, BOOTSTRAP_MAX_ATTEMPTS + 1):
            skip_injection = attempt > 1 and self._is_worker_process_active(serial)
            if skip_injection:
                logger.info(
                    "Bootstrap attempt %d/%d for %s: server/bootstrap process already active; "
                    "skipping duplicate input text",
                    attempt,
                    BOOTSTRAP_MAX_ATTEMPTS,
                    serial,
                )
                ok_inject, inject_msg = True, "Server process already active"
            else:
                ok_inject, inject_msg = self.inject_bootstrap_command(serial, command)

            window_start = clock_fn()
            if ok_inject:
                while True:
                    ok_health, health_msg = self.health_check(serial, local_port)
                    if ok_health:
                        return self._emit(
                            state,
                            ProvisioningStage.READY,
                            f"Worker ready at {state.base_url}",
                            on_stage_change,
                            error=None,
                        )
                    last_reason = health_msg
                    elapsed = clock_fn() - window_start
                    remaining = cooldown_s - elapsed
                    if remaining <= 0:
                        break
                    sleep_fn(min(poll_interval_s, remaining))
            else:
                last_reason = inject_msg
                if attempt < BOOTSTRAP_MAX_ATTEMPTS:
                    backoff = BOOTSTRAP_BACKOFF_SECONDS[
                        min(attempt - 1, len(BOOTSTRAP_BACKOFF_SECONDS) - 1)
                    ]
                    sleep_fn(backoff)

            logger.warning(
                "Bootstrap attempt %d/%d failed for %s: %s",
                attempt,
                BOOTSTRAP_MAX_ATTEMPTS,
                serial,
                last_reason,
            )

        reason = (
            f"Bootstrap command failed after {BOOTSTRAP_MAX_ATTEMPTS} attempts "
            f"({last_reason}). Run manually in Termux: {command}"
        )
        return self._emit(
            state,
            ProvisioningStage.BOOTSTRAP_FAILED,
            reason,
            on_stage_change,
            error=reason,
            bootstrap_command=command,
        )

    def _poll_health(self, serial: str, local_port: int) -> tuple[bool, str]:
        deadline = time.monotonic() + self.health_timeout
        last_msg = "Health check timed out"
        while True:
            ok, msg = self.health_check(serial, local_port)
            if ok:
                return True, msg
            last_msg = msg
            if time.monotonic() >= deadline:
                return False, last_msg
            time.sleep(self.poll_interval)

    def provision_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        serial = validate_serial(device.device_id)
        threads = int(plan_entry.get("threads", 4))
        context_size = int(plan_entry.get("context_size", 1024))
        model_id = str(model_spec.get("id") or plan_entry.get("model_id") or "qwen3-1.7b")
        state = WorkerProvisionState(
            serial=serial,
            simulated=False,
            model_id=model_id,
            threads=threads,
            context_size=context_size,
        )

        local_port: int | None = None
        keep_forward_on_exit = False
        try:
            self._emit(
                state,
                ProvisioningStage.VERIFYING_LOCAL,
                "Verifying local GGUF model and API key",
                on_stage_change,
            )
            model_file, model_sha, api_key_file = self._verify_local_artifacts(model_spec)
            state.model_sha256 = model_sha

            self._emit(
                state,
                ProvisioningStage.PACKAGING,
                "Packaging source transfer archive",
                on_stage_change,
            )
            archive_path = self._ensure_archive()

            mode = self._detect_mode(serial)
            state.execution_mode = mode
            stage_dir = (
                "/data/local/tmp/junkyard"
                if mode == "debug_termux_run_as"
                else "/sdcard/Download/junkyard"
            )

            self._adb(serial, ["shell", "mkdir", "-p", stage_dir])

            self._emit(
                state,
                ProvisioningStage.PUSHING_ARCHIVE,
                f"Pushing source archive to {stage_dir}",
                on_stage_change,
            )
            push_arch = self._adb(
                serial,
                ["push", str(archive_path), f"{stage_dir}/junkyard-edge-ai.tar.gz"],
                timeout=self.push_timeout,
            )
            if push_arch.returncode != 0:
                raise EdgeError(f"Failed to push archive: {push_arch.stderr.strip()}")

            # Stage API key via adb push (never embedded in shell command args).
            push_key = self._adb(
                serial,
                ["push", str(api_key_file), f"{stage_dir}/api-key"],
            )
            if push_key.returncode != 0:
                raise EdgeError("Failed to stage API keyfile on device")
            self._adb(serial, ["shell", "chmod", "600", f"{stage_dir}/api-key"])

            remote_model_path = f"{stage_dir}/{model_file.name}"
            local_size = model_file.stat().st_size
            profile = resolve_model_profile(model_id, str(model_file), context_size)
            min_ram_mib = max(
                512,
                int(profile.get("estimated_ram_mb") or profile.get("min_available_mb") or 2560),
            )
            if self._remote_model_matches(serial, remote_model_path, local_size, model_sha, mode):
                self._emit(
                    state,
                    ProvisioningStage.PUSHING_MODEL,
                    f"Model {model_file.name} already staged; skipping transfer",
                    on_stage_change,
                )
            else:
                self._emit(
                    state,
                    ProvisioningStage.PUSHING_MODEL,
                    f"Pushing {model_file.name} over USB",
                    on_stage_change,
                )
                push_model = self._adb(
                    serial,
                    ["push", str(model_file), remote_model_path],
                    timeout=self.push_timeout,
                )
                if push_model.returncode != 0:
                    raise EdgeError(f"Failed to push model: {push_model.stderr.strip()}")

            # Always stage the verified .sha256 sidecar alongside the GGUF.
            with tempfile.NamedTemporaryFile("w", suffix=".sha256", delete=False) as sha_tmp:
                sha_tmp.write(f"{model_sha}  {model_file.name}\n")
                sha_tmp_path = Path(sha_tmp.name)
            try:
                push_sha = self._adb(
                    serial, ["push", str(sha_tmp_path), f"{remote_model_path}.sha256"]
                )
                if push_sha.returncode != 0:
                    raise EdgeError("Failed to push model .sha256 sidecar")
            finally:
                sha_tmp_path.unlink(missing_ok=True)

            local_port = self.port_allocator.allocate(serial)
            base_url = f"http://127.0.0.1:{local_port}"
            self._emit(
                state,
                ProvisioningStage.FORWARDING_PORT,
                f"Forwarding 127.0.0.1:{local_port} -> phone:{DEFAULT_REMOTE_PORT}",
                on_stage_change,
                local_port=local_port,
                base_url=base_url,
            )
            fwd = self._adb(
                serial, ["forward", f"tcp:{local_port}", f"tcp:{DEFAULT_REMOTE_PORT}"]
            )
            if fwd.returncode != 0:
                raise EdgeError(f"adb forward failed: {fwd.stderr.strip()}")

            if mode == "debug_termux_run_as":
                self._emit(
                    state,
                    ProvisioningStage.STARTING_WORKER,
                    "Starting worker inside Termux via run-as",
                    on_stage_change,
                )
                cmd_str = (
                    "mkdir -p ~/junkyard-edge-ai ~/.config/junkyard-edge ~/models && "
                    "chmod 700 ~/.config/junkyard-edge && "
                    f"tar -xzf {shlex.quote(stage_dir)}/junkyard-edge-ai.tar.gz "
                    "-C ~/junkyard-edge-ai && "
                    f"cp {shlex.quote(stage_dir)}/api-key ~/.config/junkyard-edge/api-key && "
                    "chmod 600 ~/.config/junkyard-edge/api-key && "
                    f"ln -sf {shlex.quote(remote_model_path)} "
                    f"~/models/{shlex.quote(model_file.name)} && "
                    f"cp {shlex.quote(remote_model_path)}.sha256 "
                    f"~/models/{shlex.quote(model_file.name)}.sha256 && "
                    "cd ~/junkyard-edge-ai && "
                    f"LLM_MODEL=~/models/{shlex.quote(model_file.name)} "
                    f"LLM_MODEL_PATH=~/models/{shlex.quote(model_file.name)} "
                    f"LLM_MIN_RAM_MIB={min_ram_mib} "
                    f"LLM_CTX={context_size} "
                    f"LLM_PORT={DEFAULT_REMOTE_PORT} "
                    "LLM_HOST=127.0.0.1 "
                    "LLM_KEYFILE=~/.config/junkyard-edge/api-key "
                    f"(LLM_THREADS={threads} bash scripts/start-server.sh || "
                    f"LLM_THREADS={2 if threads > 2 else threads} bash scripts/start-server.sh)"
                )
                start_proc = self._adb(
                    serial, ["shell", "run-as", "com.termux", "sh", "-c", cmd_str]
                )
                if start_proc.returncode != 0:
                    raise EdgeError(
                        f"Termux worker startup failed: {start_proc.stderr.strip()}"
                    )
            else:
                script_text = self._build_bootstrap_script(
                    stage_dir,
                    model_file.name,
                    threads,
                    context_size,
                    model_sha,
                    model_id,
                    min_ram_mib=min_ram_mib,
                )
                with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as tmp:
                    tmp.write(script_text)
                    tmp_path = Path(tmp.name)
                try:
                    push_bs = self._adb(
                        serial, ["push", str(tmp_path), f"{stage_dir}/bootstrap.sh"]
                    )
                    if push_bs.returncode != 0:
                        raise EdgeError("Failed to push bootstrap.sh to device")
                finally:
                    tmp_path.unlink(missing_ok=True)
                keep_forward_on_exit = True
                return self._emit(
                    state,
                    ProvisioningStage.AWAITING_BOOTSTRAP,
                    "Run the bootstrap command in Termux on the phone",
                    on_stage_change,
                    bootstrap_command=f"bash {stage_dir}/bootstrap.sh",
                )

            self._emit(
                state,
                ProvisioningStage.HEALTH_CHECKING,
                f"Checking health & auth on {base_url}",
                on_stage_change,
            )
            ok, msg = self._poll_health(serial, local_port)
            if not ok:
                raise EdgeError(msg)

            keep_forward_on_exit = True
            return self._emit(
                state,
                ProvisioningStage.READY,
                f"Worker ready at {base_url}",
                on_stage_change,
            )
        except Exception as err:
            print(f"error: provisioning {serial} failed: {err}", file=sys.stderr)
            if local_port is not None and not keep_forward_on_exit:
                self._adb(serial, ["forward", "--remove", f"tcp:{local_port}"])
                self.port_allocator.release(serial)
            return self._emit(
                state,
                ProvisioningStage.FAILED,
                str(err),
                on_stage_change,
                error=str(err),
                local_port=None if not keep_forward_on_exit else local_port,
                base_url=None if not keep_forward_on_exit else state.base_url,
            )

    def stop_worker(self, serial: str) -> WorkerProvisionState:
        serial = validate_serial(serial)
        with self._lock:
            state = self._states.get(
                serial,
                WorkerProvisionState(
                    serial=serial, simulated=False, execution_mode="fdroid_bootstrap"
                ),
            )
        if state.execution_mode == "debug_termux_run_as":
            self._adb(
                serial,
                [
                    "shell",
                    "run-as",
                    "com.termux",
                    "sh",
                    "-c",
                    "cd ~/junkyard-edge-ai && bash scripts/stop-server.sh",
                ],
            )
        return self._emit(state, ProvisioningStage.STOPPED, "Worker stopped")

    def restart_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        self.stop_worker(device.device_id)
        return self.provision_worker(device, plan_entry, model_spec, on_stage_change)

    def teardown_worker(self, serial: str) -> None:
        serial = validate_serial(serial)
        with self._lock:
            state = self._states.get(serial)
        if state and state.execution_mode == "debug_termux_run_as":
            try:
                self.stop_worker(serial)
            except (EdgeError, OSError, subprocess.SubprocessError):
                pass
        port = self.port_allocator.get(serial)
        if port is not None:
            try:
                self._adb(serial, ["forward", "--remove", f"tcp:{port}"])
            except (EdgeError, OSError, subprocess.SubprocessError):
                pass
            self.port_allocator.release(serial)
        if state:
            self._emit(
                state,
                ProvisioningStage.STOPPED,
                "Worker torn down and port released",
                local_port=None,
                base_url=None,
            )


class MockProvisioner:
    """Deterministic simulated provisioner for tests and local demos (never calls adb)."""

    def __init__(self, port_allocator: PortAllocator | None = None):
        self.port_allocator = port_allocator or PortAllocator()
        self._lock = threading.Lock()
        self._faults: dict[str, dict] = {}
        self._states: dict[str, WorkerProvisionState] = {}

    def set_fault(
        self,
        serial: str,
        *,
        fail_stage: ProvisioningStage | None = None,
        error: str = "Injected mock fault",
        await_bootstrap: bool = False,
    ) -> None:
        with self._lock:
            self._faults[serial] = {
                "fail_stage": fail_stage,
                "error": error,
                "await_bootstrap": await_bootstrap,
            }

    def clear_fault(self, serial: str) -> None:
        with self._lock:
            self._faults.pop(serial, None)

    def _emit(
        self,
        state: WorkerProvisionState,
        stage: ProvisioningStage,
        message: str,
        on_stage_change: StageCallback | None = None,
        **updates,
    ) -> WorkerProvisionState:
        state.stage = stage
        state.message = message
        state.updated_at = time.time()
        for k, v in updates.items():
            setattr(state, k, v)
        with self._lock:
            self._states[state.serial] = state
        if on_stage_change:
            on_stage_change(state)
        return state

    def provision_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        serial = device.device_id
        fault = self._faults.get(serial, {})
        port = self.port_allocator.allocate(serial)
        base_url = f"http://127.0.0.1:{port}"
        state = WorkerProvisionState(
            serial=serial,
            simulated=True,
            execution_mode="simulated",
            local_port=port,
            base_url=base_url,
            model_id=str(model_spec.get("id") or "qwen3-1.7b"),
            model_sha256=model_spec.get("sha256"),
            threads=int(plan_entry.get("threads", 4)),
            context_size=int(plan_entry.get("context_size", 1024)),
        )

        for stage, msg in (
            (ProvisioningStage.VERIFYING_LOCAL, "Verifying simulated model profile"),
            (ProvisioningStage.PACKAGING, "Preparing simulated bundle"),
            (ProvisioningStage.PUSHING_ARCHIVE, "Staging simulated archive"),
            (ProvisioningStage.PUSHING_MODEL, "Staging simulated model"),
            (ProvisioningStage.FORWARDING_PORT, f"Mapped simulated port {port}"),
            (ProvisioningStage.STARTING_WORKER, "Starting simulated worker"),
            (ProvisioningStage.HEALTH_CHECKING, f"Checking simulated health on {base_url}"),
        ):
            if fault.get("fail_stage") == stage:
                self.port_allocator.release(serial)
                return self._emit(
                    state,
                    ProvisioningStage.FAILED,
                    fault.get("error", "Mock fault"),
                    on_stage_change,
                    error=fault.get("error", "Mock fault"),
                    local_port=None,
                    base_url=None,
                )
            self._emit(state, stage, msg, on_stage_change)
            if stage == ProvisioningStage.STARTING_WORKER and fault.get("await_bootstrap"):
                return self._emit(
                    state,
                    ProvisioningStage.AWAITING_BOOTSTRAP,
                    "Awaiting simulated bootstrap",
                    on_stage_change,
                    bootstrap_command="bash /sdcard/Download/junkyard/bootstrap.sh",
                )

        return self._emit(
            state,
            ProvisioningStage.READY,
            f"Simulated worker ready at {base_url}",
            on_stage_change,
        )

    def health_check(self, serial: str, local_port: int) -> tuple[bool, str]:
        fault = self._faults.get(serial, {})
        if fault.get("fail_stage") == ProvisioningStage.HEALTH_CHECKING:
            return False, fault.get("error", "Simulated health check failure")
        return True, "Simulated worker healthy"

    def stop_worker(self, serial: str) -> WorkerProvisionState:
        with self._lock:
            state = self._states.get(
                serial, WorkerProvisionState(serial=serial, simulated=True)
            )
        return self._emit(state, ProvisioningStage.STOPPED, "Simulated worker stopped")

    def restart_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        self.stop_worker(device.device_id)
        return self.provision_worker(device, plan_entry, model_spec, on_stage_change)

    def teardown_worker(self, serial: str) -> None:
        self.port_allocator.release(serial)
        with self._lock:
            state = self._states.get(serial)
        if state:
            self._emit(
                state,
                ProvisioningStage.STOPPED,
                "Simulated worker torn down",
                local_port=None,
                base_url=None,
            )


class CompositeProvisioner:
    """Dispatches provisioning to MockProvisioner or AdbProvisioner per device."""

    def __init__(
        self,
        adb_provisioner: AdbProvisioner | None = None,
        mock_provisioner: MockProvisioner | None = None,
        port_allocator: PortAllocator | None = None,
    ):
        shared_ports = port_allocator or PortAllocator()
        self.port_allocator = shared_ports
        self.adb = adb_provisioner or AdbProvisioner(port_allocator=shared_ports)
        self.mock = mock_provisioner or MockProvisioner(port_allocator=shared_ports)
        self._owners: dict[str, ProvisionerBackend] = {}

    def _backend_for(self, device: DeviceInfo) -> ProvisionerBackend:
        backend: ProvisionerBackend = self.mock if device.simulated else self.adb
        self._owners[device.device_id] = backend
        return backend

    def provision_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        return self._backend_for(device).provision_worker(
            device, plan_entry, model_spec, on_stage_change
        )

    def health_check(
        self, serial: str, local_port: int, simulated: bool = False
    ) -> tuple[bool, str]:
        backend = self._owners.get(serial) or (self.mock if simulated else self.adb)
        return backend.health_check(serial, local_port)

    def stop_worker(self, serial: str) -> WorkerProvisionState:
        backend = self._owners.get(serial, self.adb)
        return backend.stop_worker(serial)

    def restart_worker(
        self,
        device: DeviceInfo,
        plan_entry: dict,
        model_spec: dict,
        on_stage_change: StageCallback | None = None,
    ) -> WorkerProvisionState:
        return self._backend_for(device).restart_worker(
            device, plan_entry, model_spec, on_stage_change
        )

    def teardown_worker(self, serial: str) -> None:
        backend = self._owners.get(serial, self.adb)
        backend.teardown_worker(serial)
