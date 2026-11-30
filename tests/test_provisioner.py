"""Tests for USB/ADB and simulated worker provisioning."""

import hashlib
import json
import socket
import subprocess
import time
from pathlib import Path

from edge.cluster import ClusterManager
from edge.discovery import DeviceInfo, DeviceInventory, MockDiscoveryBackend
from edge.provisioner import (
    AdbProvisioner,
    CompositeProvisioner,
    MockProvisioner,
    PortAllocator,
    ProvisioningStage,
)


def _real_device(serial: str, label: str = "Realme 6 Pro") -> DeviceInfo:
    return DeviceInfo(
        device_id=serial,
        label=label,
        transport="adb",
        authorized=True,
        status="online",
        architecture="arm64-v8a",
        total_ram_mb=6144,
        available_ram_mb=3200,
        cpu_cores=8,
        cpu_score=80.0,
        bandwidth_mbps=320.0,
        backend_supported=True,
        simulated=False,
    )


def _mock_device(serial: str, label: str = "Mock Phone") -> DeviceInfo:
    return DeviceInfo(
        device_id=serial,
        label=label,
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


def _setup_model_and_key(tmp_path: Path, monkeypatch) -> tuple[Path, str, str]:
    key_file = tmp_path / "api-key"
    secret = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90"
    key_file.write_text(secret + "\n")
    key_file.chmod(0o600)
    monkeypatch.setenv("LLM_KEYFILE", str(key_file))

    model_file = tmp_path / "Qwen_Qwen3-1.7B-Q4_K_M.gguf"
    payload = b"GGUF-TEST-PAYLOAD" * 64
    model_file.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    return model_file, sha, secret


def test_port_allocator_dynamic_conflict_reuse_and_release(monkeypatch):
    # Force port 8081 to look busy so allocator skips to 8082.
    busy_ports = {8081, 8084}
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: p not in busy_ports))

    alloc = PortAllocator(base_port=8081)
    ports = [alloc.allocate(f"dev-{i}") for i in range(1, 9)]
    assert len(set(ports)) == 8
    assert 8081 not in ports
    assert 8084 not in ports
    assert ports[0] == 8082

    # Reuse existing port for same serial.
    assert alloc.allocate("dev-1") == ports[0]
    assert alloc.get("dev-1") == ports[0]

    # Release frees the port for future allocation.
    released = alloc.release("dev-1")
    assert released == ports[0]
    assert alloc.get("dev-1") is None
    assert alloc.allocate("dev-9") == 8082


def test_port_allocator_handles_real_socket_conflict():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    occupied_port = sock.getsockname()[1]
    try:
        alloc = PortAllocator(base_port=occupied_port)
        assigned = alloc.allocate("dev-real-conflict")
        assert assigned > occupied_port
    finally:
        sock.close()


def test_adb_provisioner_debug_termux_and_key_redaction(tmp_path, monkeypatch):
    model_file, sha, secret = _setup_model_and_key(tmp_path, monkeypatch)
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        assert kwargs.get("shell") is False
        calls.append(cmd)
        # run-as probe succeeds -> debug_termux_run_as
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        # remote wc -c fails -> model not yet staged
        if "wc -c" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("edge.provisioner.package_phone.main", lambda: None)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    prov = AdbProvisioner(
        adb_bin="adb",
        health_probe=lambda port, timeout: (True, "ok"),
        poll_interval=0.01,
    )
    state = prov.provision_worker(
        _real_device("R6PRO001"),
        {"threads": 4, "context_size": 1024},
        {"id": "qwen3-1.7b", "path": str(model_file), "sha256": sha},
    )

    assert state.stage == ProvisioningStage.READY
    assert state.execution_mode == "debug_termux_run_as"
    assert state.local_port == 8081
    assert state.base_url == "http://127.0.0.1:8081"

    # Verify exact ADB sequence includes run-as probe, archive push, model push, forward, start.
    joined = [" ".join(c) for c in calls]
    assert any("adb -s R6PRO001 shell run-as com.termux true" in s for s in joined)
    assert any("adb -s R6PRO001 push" in s and "junkyard-edge-ai.tar.gz" in s for s in joined)
    assert any("adb -s R6PRO001 push" in s and model_file.name in s for s in joined)
    assert any("adb -s R6PRO001 forward tcp:8081 tcp:8081" in s for s in joined)

    # Security: API key value must NEVER appear in command args or serialized state.
    assert all(secret not in s for s in joined)
    assert secret not in json.dumps(state.to_dict())


def test_adb_provisioner_fdroid_bootstrap_fallback(tmp_path, monkeypatch):
    model_file, sha, _ = _setup_model_and_key(tmp_path, monkeypatch)
    pushed_bootstrap: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not debuggable")
        if "push" in cmd and str(cmd[-1]).endswith("bootstrap.sh"):
            pushed_bootstrap["content"] = Path(cmd[4]).read_text()
        if "wc" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    prov = AdbProvisioner(adb_bin="adb", poll_interval=0.01)
    state = prov.provision_worker(
        _real_device("FDROID01"),
        {"threads": 4, "context_size": 1024},
        {"id": "qwen3-1.7b", "path": str(model_file), "sha256": sha},
    )

    assert state.stage == ProvisioningStage.AWAITING_BOOTSTRAP
    assert state.execution_mode == "fdroid_bootstrap"
    assert state.bootstrap_command == "bash /sdcard/Download/junkyard/bootstrap.sh"
    assert state.local_port == 8081
    assert "scripts/start-server.sh" in pushed_bootstrap["content"]
    assert "chmod 600" in pushed_bootstrap["content"]


def test_adb_provisioner_skips_redundant_model_push(tmp_path, monkeypatch):
    model_file, sha, _ = _setup_model_and_key(tmp_path, monkeypatch)
    model_size = model_file.stat().st_size
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "wc -c" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{model_size}\n", stderr="")
        if "sha256sum" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{sha}  model.gguf\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    prov = AdbProvisioner(
        adb_bin="adb",
        health_probe=lambda port, timeout: (True, "ok"),
        poll_interval=0.01,
    )
    state = prov.provision_worker(
        _real_device("SKIP01"),
        {"threads": 4, "context_size": 1024},
        {"id": "qwen3-1.7b", "path": str(model_file), "sha256": sha},
    )

    assert state.stage == ProvisioningStage.READY
    assert not any(
        "push" in c and str(c[-1]).endswith(model_file.name) for c in calls
    ), "Redundant model push should be skipped when size and SHA256 match"


def test_adb_provisioner_health_failure_cleans_up_forward_and_port(tmp_path, monkeypatch):
    model_file, sha, _ = _setup_model_and_key(tmp_path, monkeypatch)
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "wc -c" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    ports = PortAllocator(base_port=8081)
    prov = AdbProvisioner(
        adb_bin="adb",
        port_allocator=ports,
        health_probe=lambda port, timeout: (False, "HTTP 401: auth failed"),
        health_timeout=0.05,
        poll_interval=0.01,
    )
    state = prov.provision_worker(
        _real_device("FAIL01"),
        {"threads": 4, "context_size": 1024},
        {"id": "qwen3-1.7b", "path": str(model_file), "sha256": sha},
    )

    assert state.stage == ProvisioningStage.FAILED
    assert "auth failed" in (state.error or "")
    assert ports.get("FAIL01") is None
    assert any(
        c[:4] == ["adb", "-s", "FAIL01", "forward"] and "--remove" in c for c in calls
    )


def test_unselected_device_isolation_and_disconnect_teardown(tmp_path, monkeypatch):
    model_file, sha, _ = _setup_model_and_key(tmp_path, monkeypatch)
    adb_serials_touched: set[str] = set()

    def fake_run(cmd, **kwargs):
        if len(cmd) >= 3 and cmd[0] == "adb" and cmd[1] == "-s":
            adb_serials_touched.add(cmd[2])
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "wc -c" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    class FakeRealBackend:
        def __init__(self):
            self.devices = [_real_device("SEL01"), _real_device("UNSEL02")]

        def discover(self):
            return list(self.devices)

    backend = FakeRealBackend()
    ports = PortAllocator(base_port=8081)
    comp = CompositeProvisioner(
        adb_provisioner=AdbProvisioner(
            adb_bin="adb",
            port_allocator=ports,
            health_probe=lambda port, timeout: (True, "ok"),
            poll_interval=0.01,
        ),
        port_allocator=ports,
    )
    mgr = ClusterManager(inventory=DeviceInventory([backend]), provisioner=comp)
    mgr.refresh()
    mgr.select("SEL01")
    snap = mgr.form_cluster("qwen3-1.7b", 1024, model_path=str(model_file))

    assert snap["ready_for_chat"] is True
    assert "SEL01" in adb_serials_touched
    assert "UNSEL02" not in adb_serials_touched
    assert ports.get("SEL01") == 8081

    # Simulate physical unplug of SEL01 -> teardown_worker must release port.
    backend.devices = [_real_device("UNSEL02")]
    mgr.refresh()
    assert ports.get("SEL01") is None
    assert mgr.active_workers() == []


def test_composite_provisioner_mock_and_bootstrap_promotion(monkeypatch):
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))
    ports = PortAllocator(base_port=8081)
    mock_prov = MockProvisioner(port_allocator=ports)
    comp = CompositeProvisioner(mock_provisioner=mock_prov, port_allocator=ports)

    mock_inv = MockDiscoveryBackend([_mock_device("mock-1"), _mock_device("mock-2")])
    mgr = ClusterManager(
        inventory=DeviceInventory([mock_inv]),
        mock_backend=mock_inv,
        provisioner=comp,
        bootstrap_poll_interval=0.02,
    )
    mgr.refresh()
    mgr.select_all()

    # mock-2 enters AWAITING_BOOTSTRAP, then becomes healthy.
    mock_prov.set_fault("mock-2", await_bootstrap=True)
    snap = mgr.form_cluster("qwen3-1.7b", 1024)
    assert snap["provisions"]["mock-1"]["stage"] == "READY"
    assert snap["provisions"]["mock-2"]["stage"] == "AWAITING_BOOTSTRAP"
    assert [w["device_id"] for w in snap["active_workers"]] == ["mock-1"]

    # Background bootstrap poller should auto-promote mock-2 once healthy.
    time.sleep(0.08)
    snap2 = mgr.snapshot()
    assert snap2["provisions"]["mock-2"]["stage"] == "READY"
    assert sorted(w["device_id"] for w in snap2["active_workers"]) == ["mock-1", "mock-2"]


def test_adb_provisioner_bootstrap_stages_sha256_sidecar_for_custom_gguf(tmp_path, monkeypatch):
    key_file = tmp_path / "api-key"
    key_file.write_text("a1b2c3d4e5f60718293a4b5c6d7e8f90" * 2 + "\n")
    key_file.chmod(0o600)
    monkeypatch.setenv("LLM_KEYFILE", str(key_file))

    custom_gguf = tmp_path / "qwen3.5-0.8b-q4_k_m.gguf"
    payload = b"GGUF" + b"X" * 2048
    custom_gguf.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()

    pushed_files: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not debuggable")
        if "push" in cmd:
            remote_dest = str(cmd[-1])
            if remote_dest.endswith("bootstrap.sh") or remote_dest.endswith(".sha256"):
                pushed_files[remote_dest] = Path(cmd[4]).read_text()
        if "wc" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    prov = AdbProvisioner(adb_bin="adb", poll_interval=0.01)
    state = prov.provision_worker(
        _real_device("CUSTOM01"),
        {"threads": 4, "context_size": 1024},
        {"id": "custom:qwen3.5-0.8b-q4_k_m", "path": str(custom_gguf), "sha256": None},
    )

    assert state.stage == ProvisioningStage.AWAITING_BOOTSTRAP
    sidecar_key = f"/sdcard/Download/junkyard/{custom_gguf.name}.sha256"
    assert sidecar_key in pushed_files
    assert pushed_files[sidecar_key].startswith(sha)

    bs = pushed_files["/sdcard/Download/junkyard/bootstrap.sh"]
    assert "sha256sum -c -" in bs
    assert "LLM_MODEL_PATH=" in bs
    assert "--model-path" in bs
    assert "llama-server" in bs


def test_adb_provisioner_bootstrap_uses_dynamic_ram_gate_for_small_gguf(tmp_path, monkeypatch):
    import os
    import re

    key_file = tmp_path / "api-key"
    key_file.write_text("a1b2c3d4e5f60718293a4b5c6d7e8f90" * 2 + "\n")
    key_file.chmod(0o600)
    monkeypatch.setenv("LLM_KEYFILE", str(key_file))

    small_gguf = tmp_path / "Qwen_Qwen3.5-0.8B-Q4_K_M.gguf"
    small_gguf.write_bytes(b"GGUF")
    os.truncate(small_gguf, 553 * 1024 * 1024)

    pushed_bs: dict[str, str] = {}

    def fake_run(cmd, **kwargs):
        if "run-as" in cmd and cmd[-1] == "true":
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not debuggable")
        if "push" in cmd and str(cmd[-1]).endswith("bootstrap.sh"):
            pushed_bs["content"] = Path(cmd[4]).read_text()
        if "wc" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    archive = tmp_path / "junkyard-edge-ai.tar.gz"
    archive.write_bytes(b"tar")
    monkeypatch.setattr(AdbProvisioner, "_ensure_archive", lambda self: archive)
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))

    prov = AdbProvisioner(adb_bin="adb", poll_interval=0.01)
    state = prov.provision_worker(
        _real_device("SMALL08B"),
        {"threads": 4, "context_size": 1024},
        {"id": "custom:Qwen_Qwen3.5-0.8B-Q4_K_M", "path": str(small_gguf), "sha256": None},
    )

    assert state.stage == ProvisioningStage.AWAITING_BOOTSTRAP
    bs = pushed_bs["content"]
    m = re.search(r"export LLM_MIN_RAM_MIB=(\d+)", bs)
    assert m is not None
    ram_gate = int(m.group(1))
    assert 512 <= ram_gate < 1500
