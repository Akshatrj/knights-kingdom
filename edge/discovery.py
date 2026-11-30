"""Dynamic, unbounded Android device discovery and inventory management."""

from __future__ import annotations

import subprocess
import time
from dataclasses import asdict, dataclass, field
from typing import Protocol

from .adb_util import resolve_adb_binary


@dataclass
class DeviceInfo:
    """Metadata and live capability telemetry for a discovered device."""

    device_id: str
    label: str
    transport: str  # "adb" | "network" | "mock"
    authorized: bool = True
    status: str = "online"  # "online" | "offline" | "unauthorized" | "disconnected"
    architecture: str = "arm64-v8a"
    total_ram_mb: int | None = None
    available_ram_mb: int | None = None
    free_storage_mb: int | None = None
    cpu_cores: int | None = None
    cpu_score: float | None = None
    bandwidth_mbps: float | None = None
    battery_temp_c: float | None = None
    backend_supported: bool = True
    simulated: bool = False
    last_seen: float = field(default_factory=time.time)
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class DiscoveryBackend(Protocol):
    """Protocol for any device discovery source (ADB, network, mock)."""

    def discover(self) -> list[DeviceInfo]:
        """Return all currently visible devices without any fixed count limit."""
        ...


def _parse_int(text: str) -> int | None:
    try:
        return int(text.strip())
    except (ValueError, AttributeError):
        return None


class AdbDiscoveryBackend:
    """Discovers every authorized/visible Android device via `adb devices -l`."""

    def __init__(self, adb_bin: str | None = None, timeout: float = 2.5):
        self.adb_bin = adb_bin or resolve_adb_binary()
        self.timeout = timeout

    def _run(self, args: list[str]) -> str | None:
        if not self.adb_bin:
            return None
        try:
            proc = subprocess.run(
                [self.adb_bin, *args],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        return proc.stdout

    def _probe_device(self, serial: str, label: str, now: float) -> DeviceInfo:
        arch = (self._run(["-s", serial, "shell", "getprop", "ro.product.cpu.abi"]) or "").strip()
        cores_raw = self._run(["-s", serial, "shell", "nproc"])
        meminfo = self._run(["-s", serial, "shell", "cat", "/proc/meminfo"]) or ""
        total_kb = None
        avail_kb = None
        for line in meminfo.splitlines():
            if line.startswith("MemTotal:"):
                total_kb = _parse_int(line.split()[1]) if len(line.split()) >= 2 else None
            elif line.startswith("MemAvailable:"):
                avail_kb = _parse_int(line.split()[1]) if len(line.split()) >= 2 else None

        total_mb = total_kb // 1024 if total_kb is not None else None
        avail_mb = avail_kb // 1024 if avail_kb is not None else None
        cores = _parse_int(cores_raw or "")
        return DeviceInfo(
            device_id=serial,
            label=label or serial,
            transport="adb",
            authorized=True,
            status="online",
            architecture=arch or "unknown",
            total_ram_mb=total_mb,
            available_ram_mb=avail_mb,
            cpu_cores=cores,
            cpu_score=float(cores * 10) if cores else None,
            bandwidth_mbps=320.0,  # Typical USB 2.0 effective ceiling when unmeasured
            backend_supported=arch in ("arm64-v8a", "aarch64", ""),
            simulated=False,
            last_seen=now,
            details={"serial": serial, "source": "adb"},
        )

    def discover(self) -> list[DeviceInfo]:
        output = self._run(["devices", "-l"])
        if not output:
            return []
        now = time.time()
        devices: list[DeviceInfo] = []
        for raw_line in output.splitlines()[1:]:
            line = raw_line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            meta = {}
            for token in parts[2:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    meta[k] = v
            label = meta.get("model", serial).replace("_", " ")
            if state == "device":
                devices.append(self._probe_device(serial, label, now))
            else:
                devices.append(
                    DeviceInfo(
                        device_id=serial,
                        label=label,
                        transport="adb",
                        authorized=(state != "unauthorized"),
                        status=state,
                        architecture="unknown",
                        backend_supported=False,
                        simulated=False,
                        last_seen=now,
                        details={"serial": serial, "adb_state": state},
                    )
                )
        return devices


class MockDiscoveryBackend:
    """In-memory dynamic pool of simulated Android devices for testing & demos."""

    def __init__(self, devices: list[DeviceInfo] | None = None):
        self._devices: dict[str, DeviceInfo] = {}
        for dev in devices or []:
            self.upsert(dev)

    def upsert(self, device: DeviceInfo) -> DeviceInfo:
        device.simulated = True
        device.last_seen = time.time()
        self._devices[device.device_id] = device
        return device

    def remove(self, device_id: str) -> bool:
        return self._devices.pop(device_id, None) is not None

    def set_status(self, device_id: str, status: str, authorized: bool | None = None) -> None:
        if device_id in self._devices:
            self._devices[device_id].status = status
            if authorized is not None:
                self._devices[device_id].authorized = authorized
            self._devices[device_id].last_seen = time.time()

    def discover(self) -> list[DeviceInfo]:
        now = time.time()
        out = []
        for dev in self._devices.values():
            if dev.status != "disconnected":
                dev.last_seen = now
                out.append(dev)
        return out


class DeviceInventory:
    """Dynamic, unbounded device inventory aggregating one or more discovery backends."""

    def __init__(self, backends: list[DiscoveryBackend] | None = None):
        self.backends: list[DiscoveryBackend] = list(backends or [])
        self._devices: dict[str, DeviceInfo] = {}
        self.last_refresh: float | None = None

    def refresh(self) -> dict:
        """Poll all backends, detect newly connected and disconnected devices."""
        seen: dict[str, DeviceInfo] = {}
        for backend in self.backends:
            for dev in backend.discover():
                seen[dev.device_id] = dev

        previous_ids = set(self._devices)
        current_ids = set(seen)
        added = sorted(current_ids - previous_ids)
        removed = sorted(previous_ids - current_ids)

        self._devices = seen
        self.last_refresh = time.time()
        return {
            "total": len(self._devices),
            "added": added,
            "removed": removed,
            "devices": self.list_devices(),
        }

    def list_devices(self) -> list[DeviceInfo]:
        return sorted(self._devices.values(), key=lambda d: (d.label.lower(), d.device_id))

    def get(self, device_id: str) -> DeviceInfo | None:
        return self._devices.get(device_id)
