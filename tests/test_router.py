"""Tests for edge.adb_util, edge.router, Flight Recorder privacy, and desktop launcher."""

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from edge import adb_util, recorder
from edge.cluster import ClusterManager
from edge.config import EdgeError
from edge.discovery import DeviceInfo, DeviceInventory, MockDiscoveryBackend
from edge.provisioner import CompositeProvisioner, MockProvisioner, PortAllocator
from edge.router import InferenceRouter, NoReadyWorkerError, WorkerUnavailableError


def _mock_phone(idx: int, *, ram_mb: int = 3200, cpu_score: float = 80.0) -> DeviceInfo:
    return DeviceInfo(
        device_id=f"mock-{idx}",
        label=f"Mock Phone {idx}",
        transport="mock",
        authorized=True,
        status="online",
        architecture="arm64-v8a",
        total_ram_mb=6144,
        available_ram_mb=ram_mb,
        cpu_cores=8,
        cpu_score=cpu_score,
        bandwidth_mbps=320.0,
        backend_supported=True,
        simulated=True,
    )


def _make_exec(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)
    return path


def test_adb_util_resolution_priority(tmp_path, monkeypatch):
    env_adb = _make_exec(tmp_path / "env/adb")
    bundle_root = tmp_path / "bundle"
    bundle_adb = _make_exec(bundle_root / "bin/adb")
    repo_root = tmp_path / "repo"
    repo_adb = _make_exec(repo_root / "desktop/bin/adb")
    path_adb = _make_exec(tmp_path / "sys/adb")

    monkeypatch.setattr(adb_util, "ROOT", repo_root)
    monkeypatch.setattr(adb_util.shutil, "which", lambda name: str(path_adb))

    # 1. JUNKYARD_ADB_PATH wins over everything.
    monkeypatch.setenv("JUNKYARD_ADB_PATH", str(env_adb))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_root), raising=False)
    assert adb_util.resolve_adb_binary() == str(env_adb)

    # 2. Frozen bundle bin/adb wins when env var is unset.
    monkeypatch.delenv("JUNKYARD_ADB_PATH", raising=False)
    assert adb_util.resolve_adb_binary() == str(bundle_adb)

    # 3. Repo-local desktop/bin/adb wins when not frozen.
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert adb_util.resolve_adb_binary() == str(repo_adb)

    # 4. System PATH fallback when repo-local binary is absent.
    repo_adb.unlink()
    assert adb_util.resolve_adb_binary() == str(path_adb)


def test_router_routes_strictly_to_ready_active_workers(monkeypatch):
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))
    ports = PortAllocator(base_port=8081)
    mock_prov = MockProvisioner(port_allocator=ports)
    comp = CompositeProvisioner(mock_provisioner=mock_prov, port_allocator=ports)
    inv_backend = MockDiscoveryBackend([_mock_phone(1), _mock_phone(2), _mock_phone(3)])
    mgr = ClusterManager(
        inventory=DeviceInventory([inv_backend]),
        mock_backend=inv_backend,
        provisioner=comp,
    )
    mgr.refresh()
    # Select mock-1 and mock-2; leave mock-3 unselected.
    mgr.set_selection(["mock-1", "mock-2"])
    # Make mock-2 stay in AWAITING_BOOTSTRAP (not READY).
    mock_prov.set_fault("mock-2", await_bootstrap=True)
    mgr.form_cluster("qwen3-1.7b", 1024)

    router = InferenceRouter(mgr)
    ready = router.get_ready_workers()
    assert [w["device_id"] for w in ready] == ["mock-1"]

    res = router.chat("Hello cluster")
    assert res["worker_serial"] == "mock-1"
    assert res["simulated"] is True
    assert mgr.executed_tasks.get("mock-2", 0) == 0
    assert mgr.executed_tasks.get("mock-3", 0) == 0

    # If mock-1 is stopped, no READY workers remain -> NoReadyWorkerError.
    mgr.stop_worker("mock-1")
    with pytest.raises(NoReadyWorkerError):
        router.chat("Should fail")


def test_router_inference_active_lock_and_concurrent_refcount(monkeypatch):
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))
    ports = PortAllocator(base_port=8081)
    comp = CompositeProvisioner(port_allocator=ports)
    inv_backend = MockDiscoveryBackend([_mock_phone(1), _mock_phone(2)])
    mgr = ClusterManager(
        inventory=DeviceInventory([inv_backend]),
        mock_backend=inv_backend,
        provisioner=comp,
    )
    mgr.refresh()
    mgr.select_all()
    mgr.form_cluster("qwen3-1.7b", 1024)

    entered = threading.Event()
    release = threading.Event()

    def slow_mock(worker, messages, max_tokens, temperature):
        entered.set()
        release.wait(timeout=2.0)
        return {"content": "ok", "tokens_generated": 1}

    router = InferenceRouter(mgr, mock_responder=slow_mock)

    t1 = threading.Thread(target=lambda: router.chat("req-1"))
    t1.start()
    assert entered.wait(timeout=1.0)
    assert mgr.inference_active is True
    assert router.active_request_count == 1

    # Cluster mutation is blocked while inference is active.
    with pytest.raises(EdgeError, match="live redistribution"):
        mgr.remove_worker("mock-2")

    # Concurrent second request keeps inference_active True until both finish.
    t2 = threading.Thread(target=lambda: router.chat("req-2"))
    t2.start()
    time.sleep(0.03)
    assert router.active_request_count == 2

    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert router.active_request_count == 0
    assert mgr.inference_active is False

    # Exception in upstream responder must also release lock cleanly.
    def failing_mock(*_):
        raise WorkerUnavailableError("boom")

    failing_router = InferenceRouter(mgr, mock_responder=failing_mock)
    with pytest.raises(WorkerUnavailableError):
        failing_router.chat("req-fail")
    assert failing_router.active_request_count == 0
    assert mgr.inference_active is False


def test_router_weighted_selection_and_failover(monkeypatch):
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))
    ports = PortAllocator(base_port=8081)
    comp = CompositeProvisioner(port_allocator=ports)
    # mock-1 is much stronger than mock-2
    inv_backend = MockDiscoveryBackend(
        [
            _mock_phone(1, ram_mb=4096, cpu_score=140.0),
            _mock_phone(2, ram_mb=2048, cpu_score=40.0),
        ]
    )
    mgr = ClusterManager(
        inventory=DeviceInventory([inv_backend]),
        mock_backend=inv_backend,
        provisioner=comp,
    )
    mgr.refresh()
    mgr.select_all()
    mgr.form_cluster("qwen3-1.7b", 1024)

    attempts: list[str] = []

    def failover_mock(worker, messages, max_tokens, temperature):
        attempts.append(worker["device_id"])
        if worker["device_id"] == "mock-1":
            inv_backend.set_status("mock-1", "disconnected")
            raise WorkerUnavailableError("USB unplugged")
        return {"content": "recovered", "tokens_generated": 1}

    router = InferenceRouter(mgr, mock_responder=failover_mock)
    # Higher-weighted mock-1 is tried first, disconnects, gets pruned, and fails over to mock-2.
    res = router.chat("failover test")
    assert attempts == ["mock-1", "mock-2"]
    assert res["worker_serial"] == "mock-2"
    assert res["content"] == "recovered"
    assert [w.device_id for w in mgr.active_workers()] == ["mock-2"]


def test_router_flight_recorder_metadata_only(tmp_path, monkeypatch):
    monkeypatch.setattr(PortAllocator, "_is_available", staticmethod(lambda p: True))
    log_file = tmp_path / "flight.jsonl"
    monkeypatch.setenv("EDGE_FLIGHT_LOG", str(log_file))

    ports = PortAllocator(base_port=8081)
    comp = CompositeProvisioner(port_allocator=ports)
    inv_backend = MockDiscoveryBackend([_mock_phone(1)])
    mgr = ClusterManager(
        inventory=DeviceInventory([inv_backend]),
        mock_backend=inv_backend,
        provisioner=comp,
    )
    mgr.refresh()
    mgr.select_all()
    mgr.form_cluster("qwen3-1.7b", 1024)

    secret_prompt = "TOP_SECRET_USER_PROMPT_DO_NOT_LOG"
    secret_key = "SUPER_SECRET_API_KEY_1234567890"
    router = InferenceRouter(mgr, key_loader=lambda: secret_key)
    router.chat(secret_prompt)
    recorder.get_recorder().flush()

    raw_log = log_file.read_text()
    row = json.loads(raw_log.strip().splitlines()[-1])
    assert row["execution_mode"] == "SIMULATED"
    assert row["success"] is True
    assert secret_prompt not in raw_log
    assert secret_key not in raw_log


def test_desktop_launcher_headless_smoke(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_KEYFILE", str(tmp_path / "api-key"))
    monkeypatch.setenv("EDGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("JUNKYARD_HEADLESS", "1")
    from desktop import launcher

    code = launcher.main(["--headless-smoke", "--port", "18090"])
    assert code == 0
