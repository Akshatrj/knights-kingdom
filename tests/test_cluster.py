"""Acceptance tests for unlimited device discovery, selection, scheduling, and cluster management.

NOTE: These tests use `MockDiscoveryBackend` (`simulated=True`, `mode="SIMULATED"`).
They verify cluster logic and are explicitly distinct from `REAL_DEVICE` hardware tests.
"""

import pytest

from edge.cluster import ClusterManager
from edge.config import EdgeError
from edge.discovery import DeviceInfo, DeviceInventory, MockDiscoveryBackend


def make_phone(
    idx: int,
    *,
    ram_mb: int = 3200,
    total_ram_mb: int = 6144,
    cpu_cores: int = 8,
    cpu_score: float = 80.0,
    bandwidth_mbps: float = 320.0,
    authorized: bool = True,
    status: str = "online",
    arch: str = "arm64-v8a",
    backend_supported: bool = True,
) -> DeviceInfo:
    return DeviceInfo(
        device_id=f"phone-{idx}",
        label=f"Phone {idx}",
        transport="mock",
        authorized=authorized,
        status=status,
        architecture=arch,
        total_ram_mb=total_ram_mb,
        available_ram_mb=ram_mb,
        cpu_cores=cpu_cores,
        cpu_score=cpu_score,
        bandwidth_mbps=bandwidth_mbps,
        backend_supported=backend_supported,
        simulated=True,
    )


def make_manager(count: int = 0) -> tuple[ClusterManager, MockDiscoveryBackend]:
    mock = MockDiscoveryBackend([make_phone(i) for i in range(1, count + 1)])
    inv = DeviceInventory([mock])
    mgr = ClusterManager(inventory=inv, mock_backend=mock)
    mgr.refresh()
    return mgr, mock


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 8])
def test_variable_cluster_sizes_with_no_fixed_limit(count):
    mgr, _ = make_manager(count)
    assert len(mgr.available_devices()) == count

    selected = mgr.select_all()
    assert len(selected) == count

    snap = mgr.form_cluster("qwen3-1.7b", 1024)
    assert snap["mode"] == "SIMULATED"
    assert snap["simulated"] is True
    assert snap["counts"]["available"] == count
    assert snap["counts"]["selected"] == count
    assert snap["counts"]["active_workers"] == count
    assert len(snap["active_workers"]) == count
    assert abs(sum(w["partition_ratio"] for w in snap["active_workers"]) - 1.0) < 0.02


def test_arbitrary_subset_selection_and_unselected_isolation():
    mgr, _ = make_manager(8)

    # Select only Phones 2, 4, 5, and 8 out of 8.
    chosen = ["phone-2", "phone-4", "phone-5", "phone-8"]
    mgr.set_selection(chosen)
    snap = mgr.form_cluster("qwen3-1.7b", 1024)

    assert [w["device_id"] for w in snap["active_workers"]] == chosen
    assert snap["counts"]["available"] == 8
    assert snap["counts"]["selected"] == 4
    assert snap["counts"]["active_workers"] == 4

    # Run inference and verify unselected devices receive no model files or tasks.
    result = mgr.run_simulated_inference()
    assert set(result["workers_used"]) == set(chosen)
    for idx in (1, 3, 6, 7):
        did = f"phone-{idx}"
        assert did not in mgr.staged_models
        assert mgr.executed_tasks.get(did, 0) == 0


def test_only_one_selected_from_many_and_select_none():
    mgr, _ = make_manager(6)
    mgr.select("phone-3")
    snap = mgr.form_cluster("qwen3-1.7b", 1024)
    assert [w["device_id"] for w in snap["active_workers"]] == ["phone-3"]

    mgr.select_none()
    snap_none = mgr.form_cluster("qwen3-1.7b", 1024)
    assert snap_none["counts"]["selected"] == 0
    assert snap_none["counts"]["active_workers"] == 0


def test_exclusion_and_auto_select():
    mgr, _ = make_manager(4)
    mgr.exclude("phone-2")
    auto = mgr.auto_select("qwen3-1.7b", 1024)
    assert "phone-2" not in auto
    assert set(auto) == {"phone-1", "phone-3", "phone-4"}


def test_late_connected_device_and_mid_cluster_disconnect():
    mgr, mock = make_manager(2)
    mgr.select_all()
    mgr.form_cluster("qwen3-1.7b", 1024)
    assert mgr.refresh()["added"] == []

    # Connect a 3rd phone after discovery and cluster formation.
    mock.upsert(make_phone(3))
    diff = mgr.refresh()
    assert diff["added"] == ["phone-3"]
    assert len(mgr.available_devices()) == 3
    # Newly connected device is NOT automatically forced into active workers.
    assert len(mgr.active_workers()) == 2

    # Add it explicitly, then disconnect phone-2 during cluster operation.
    mgr.add_worker("phone-3")
    assert len(mgr.active_workers()) == 3

    mock.set_status("phone-2", "disconnected")
    diff2 = mgr.refresh()
    assert diff2["removed"] == ["phone-2"]
    active_ids = [w.device_id for w in mgr.active_workers()]
    assert active_ids == ["phone-1", "phone-3"]


def test_selected_incompatible_devices_explain_reasons():
    mock = MockDiscoveryBackend(
        [
            make_phone(1, ram_mb=3200),
            make_phone(2, authorized=False, status="unauthorized"),
            make_phone(3, ram_mb=256),
            make_phone(4, arch="armeabi-v7a"),
        ]
    )
    mgr = ClusterManager(inventory=DeviceInventory([mock]), mock_backend=mock)
    mgr.refresh()
    mgr.set_selection(["phone-1", "phone-2", "phone-3", "phone-4"])
    snap = mgr.form_cluster("qwen3-1.7b", 1024)

    assert [w["device_id"] for w in snap["active_workers"]] == ["phone-1"]
    assert "unauthorized" in " ".join(snap["rejected"]["phone-2"]).lower()
    assert "ram" in " ".join(snap["rejected"]["phone-3"]).lower()
    assert "architecture" in " ".join(snap["rejected"]["phone-4"]).lower()


def test_heterogeneous_scheduling_and_marginal_exclusion_recommendation():
    mock = MockDiscoveryBackend(
        [
            make_phone(1, ram_mb=4096, cpu_score=120.0, bandwidth_mbps=480.0),
            make_phone(2, ram_mb=1024, cpu_score=18.0, bandwidth_mbps=30.0),
        ]
    )
    mgr = ClusterManager(inventory=DeviceInventory([mock]), mock_backend=mock)
    mgr.refresh()
    mgr.select_all()
    snap = mgr.form_cluster("qwen3-1.7b", 1024)

    allocs = {a["device_id"]: a for a in snap["plan"]["allocations"]}
    # Heterogeneous proportional partitioning (not equal 50/50 split).
    assert allocs["phone-1"]["partition_ratio"] > allocs["phone-2"]["partition_ratio"]
    # Slow, weak 2nd device hurts decode/latency when 1st already fits 1.7B -> recommend excluding.
    assert len(snap["plan"]["excluded_recommendations"]) == 1
    assert snap["plan"]["excluded_recommendations"][0]["device_id"] == "phone-2"


def test_worker_lifecycle_and_safe_reconfiguration_during_active_inference():
    mgr, _ = make_manager(3)
    mgr.select_all()
    mgr.form_cluster("qwen3-1.7b", 1024)

    # Stop and restart an individual worker.
    snap = mgr.stop_worker("phone-2")
    statuses = {w["device_id"]: w["status"] for w in snap["active_workers"]}
    assert statuses["phone-2"] == "stopped"
    snap = mgr.restart_worker("phone-2")
    statuses = {w["device_id"]: w["status"] for w in snap["active_workers"]}
    assert statuses["phone-2"] == "running"

    # Active inference blocks live reconfiguration unless stopped safely.
    mgr.inference_active = True
    with pytest.raises(EdgeError, match="live redistribution"):
        mgr.remove_worker("phone-3")

    snap = mgr.remove_worker("phone-3", stop_inference=True)
    assert mgr.inference_active is False
    assert [w["device_id"] for w in snap["active_workers"]] == ["phone-1", "phone-2"]
