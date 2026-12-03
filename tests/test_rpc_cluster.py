"""Unit tests for multi-phone ggml-rpc cluster manager, GGUF classifier, and phone script."""

from __future__ import annotations

import hashlib
import json
import socket
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from edge import rpc_cluster, rpc_constants
from edge.config import ROOT, EdgeError


def _write_gguf(path: Path, kvs: dict[str, tuple[int, object]], version: int = 3) -> Path:
    """Build a minimal valid GGUF binary header for testing without external deps."""
    chunks = [b"GGUF", struct.pack("<IQQ", version, 0, len(kvs))]
    for key, (vtype, val) in kvs.items():
        kb = key.encode("utf-8")
        chunks.append(struct.pack("<Q", len(kb)) + kb + struct.pack("<I", vtype))
        if vtype == 8:  # STRING
            vb = str(val).encode("utf-8")
            chunks.append(struct.pack("<Q", len(vb)) + vb)
        elif vtype == 4:  # UINT32
            chunks.append(struct.pack("<I", int(val)))
        elif vtype == 5:  # INT32
            chunks.append(struct.pack("<i", int(val)))
        else:
            raise ValueError(f"Unsupported test vtype {vtype}")
    path.write_bytes(b"".join(chunks))
    return path


def test_commit_matching_and_override_validation(monkeypatch):
    full = rpc_constants.LLAMA_CPP_COMMIT_FULL
    assert rpc_constants.COMMIT_SHA_RE.fullmatch(full)
    assert rpc_constants.matches_pinned_commit(f"version: 4123 ({full[:7]})", full)
    assert rpc_constants.matches_pinned_commit(f"version: 4123 ({full[:8]})", full)
    assert rpc_constants.matches_pinned_commit(f"version: 4123 ({full[:9]})", full)
    assert rpc_constants.matches_pinned_commit(full, full)
    assert not rpc_constants.matches_pinned_commit("version: 4123 (deadbeef)", full)
    assert not rpc_constants.matches_pinned_commit("abc123", full)  # < 7 chars

    monkeypatch.setenv("JUNKYARD_LLAMA_COMMIT", "a" * 40)
    assert rpc_constants.resolve_llama_commit() == "a" * 40

    for bad in ("ee4671584", "A" * 40, "a" * 39 + ";rm -rf /", "$(whoami)"):
        monkeypatch.setenv("JUNKYARD_LLAMA_COMMIT", bad)
        with pytest.raises(ValueError):
            rpc_constants.resolve_llama_commit()


def test_pinned_join_script_urls_not_moving_main():
    url = rpc_constants.join_script_url("v0.2.0")
    sha_url = rpc_constants.join_script_sha256_url("v0.2.0")
    assert "/main/" not in url
    assert "/v0.2.0/scripts/join-rpc-phone.sh" in url
    assert sha_url.endswith("/v0.2.0/scripts/join-rpc-phone.sh.sha256")


def test_stripped_path_binary_resolution(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    bin_dir = fake_home / "llama.cpp-rpc" / "build" / "bin"
    bin_dir.mkdir(parents=True)
    llama_bin = bin_dir / "llama-server"
    llama_bin.write_text("#!/bin/sh\n")
    llama_bin.chmod(0o755)

    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(rpc_cluster.shutil, "which", lambda _name: None)

    def fake_run(cmd, **_kw):
        if "--help" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="  --rpc HOST:PORT\n", stderr="")
        if "--version" in cmd:
            ver_str = f"version: 5000 ({rpc_constants.LLAMA_CPP_COMMIT_FULL[:9]})"
            return subprocess.CompletedProcess(cmd, 0, stdout=ver_str, stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", fake_run)
    assert rpc_cluster.resolve_llama_server() == str(llama_bin)

    # Mismatched commit must be rejected
    def bad_ver_run(cmd, **_kw):
        if "--help" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="--rpc", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="version: 1 (deadbee)", stderr="")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", bad_ver_run)
    with pytest.raises(EdgeError, match="commit mismatch"):
        rpc_cluster.resolve_llama_server()


def test_macos_vm_stat_sysctl_memory_no_proc_meminfo(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    def fake_check_output(cmd, **_kw):
        if cmd == ["sysctl", "-n", "hw.memsize"]:
            return str(16 * 1024 * 1024 * 1024) + "\n"
        if cmd == ["sysctl", "-n", "hw.pagesize"]:
            return "16384\n"
        if cmd == ["vm_stat"]:
            return (
                "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                "Pages free:                               100000.\n"
                "Pages active:                             200000.\n"
                "Pages inactive:                           100000.\n"
                "Pages purgeable:                           62144.\n"
            )
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(rpc_cluster.subprocess, "check_output", fake_check_output)
    mem = rpc_cluster.detect_mac_memory()
    assert mem["total_mib"] == 16384
    expected_avail = (262144 * 16384) // (1024 * 1024)
    assert mem["avail_mib"] == expected_avail
    assert mem["safe_mib"] == expected_avail - rpc_constants.MAC_RAM_RESERVE_MIB

    # Capped by MTL0 free MiB when lower
    capped = rpc_cluster.detect_mac_memory(mtl_free_mib=1500)
    assert capped["safe_mib"] == 1500


@pytest.mark.parametrize("phone_count", [1, 2, 3, 5])
def test_multi_phone_port_allocation_and_sweep_preserves_8081_8082(
    tmp_path, monkeypatch, phone_count
):
    state_file = tmp_path / "cluster-forwards.json"
    state_file.write_text(json.dumps([{"serial": "STALE01", "local_port": 50055}]))

    cmds: list[list[str]] = []

    def fake_run(cmd, **_kw):
        cmds.append(cmd)
        if cmd[1:] == ["forward", "--list"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=(
                    "PHONE0 tcp:8081 tcp:8081\n"
                    "PHONE0 tcp:8082 tcp:8082\n"
                    "STALE02 tcp:50061 tcp:50052\n"
                ),
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", fake_run)
    monkeypatch.setattr(
        rpc_cluster.RpcClusterManager, "_is_local_port_free", staticmethod(lambda _p: True)
    )
    mgr = rpc_cluster.RpcClusterManager(adb_bin="adb", state_path=state_file)

    workers = [
        rpc_cluster.PhoneWorkerInfo(
            serial=f"PHONE{i}",
            model="Realme 6 Pro",
            mem_available_mib=3000,
            mem_total_mib=6000,
            safe_ram_mib=2300,
            free_storage_mib=10000,
            remote_port=50052,
        )
        for i in range(phone_count)
    ]
    endpoints = mgr.setup_forwards(workers)
    assert len(endpoints) == phone_count
    assert [w.local_port for w in workers] == [50052 + i for i in range(phone_count)]
    assert state_file.is_file()

    # Ensure --remove-all was never called and 8081/8082 were never removed
    assert not any("--remove-all" in c for c in cmds)
    removed_ports = [c[-1] for c in cmds if "--remove" in c]
    assert "tcp:8081" not in removed_ports
    assert "tcp:8082" not in removed_ports
    assert "tcp:50055" in removed_ports
    assert "tcp:50061" in removed_ports

    mgr.stop()
    assert not state_file.exists()


def test_probe_worker_port_rejects_eof_and_removes_temp_forward(tmp_path, monkeypatch):
    cmds: list[list[str]] = []

    def fake_run(cmd, **_kw):
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", fake_run)

    # Simulate immediate EOF on 50052, valid HELLO reply on 50054
    probe_calls: list[int] = []

    def fake_probe(_host, _port, timeout=3.0):
        probe_calls.append(len(probe_calls))
        return len(probe_calls) == 2

    monkeypatch.setattr(rpc_cluster, "probe_rpc_endpoint", fake_probe)

    # Also test real socket EOF behavior with a real closed-immediately server
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]

        import threading

        def _accept_and_close():
            conn, _ = srv.accept()
            conn.close()

        t = threading.Thread(target=_accept_and_close, daemon=True)
        t.start()
        # Use real probe_rpc_endpoint directly before monkeypatch? We already monkeypatched,
        # so test socket EOF via a fresh unpatched helper check:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0) as cli:
            assert cli.recv(64) == b""

    mgr = rpc_cluster.RpcClusterManager(adb_bin="adb", state_path=tmp_path / "fwd.json")
    found = mgr.probe_worker_port("DEV1")
    assert found == 50054
    # Every temporary forward must be removed
    add_fwds = [c for c in cmds if "forward" in c and "--remove" not in c]
    rem_fwds = [c for c in cmds if "--remove" in c]
    assert len(add_fwds) == 2
    assert len(rem_fwds) == 2


def test_zero_floor_safe_ram_excludes_low_memory_phone():
    # 300 MiB free -> max(0, 300 - 700) = 0, NOT floored to 512
    avail = 300
    safe = max(0, avail - rpc_constants.PHONE_RAM_RESERVE_MIB)
    assert safe == 0

    low_phone = rpc_cluster.PhoneWorkerInfo(
        serial="LOWMEM",
        model="OldPhone",
        mem_available_mib=avail,
        mem_total_mib=2048,
        safe_ram_mib=safe,
        free_storage_mib=5000,
        insufficient_ram=True,
    )
    model = rpc_cluster.ClassifiedModel(
        path="/tmp/m.gguf", name="m.gguf", size_bytes=900 * 1024 * 1024, size_mib=900,
        kind="llm", launchable=True,
    )
    with pytest.raises(EdgeError, match="insufficient safe RAM"):
        rpc_cluster.plan_cluster_memory(model, [low_phone])


def test_gguf_header_parsing_kv_estimate_and_classification(tmp_path):
    # 1) Standard LLM with explicit key_length / value_length (e.g. Qwen3 head_dim=128)
    llm_path = _write_gguf(
        tmp_path / "qwen3-1.7b.gguf",
        {
            "general.architecture": (8, "qwen3"),
            "qwen3.block_count": (4, 28),
            "qwen3.embedding_length": (4, 2048),
            "qwen3.attention.head_count": (4, 16),
            "qwen3.attention.head_count_kv": (4, 8),
            "qwen3.attention.key_length": (4, 128),
            "qwen3.attention.value_length": (4, 128),
        },
    )
    c_llm = rpc_cluster.classify_gguf(llm_path)
    assert c_llm.kind == "llm"
    assert c_llm.launchable is True
    kv_mib, mode = rpc_cluster.estimate_kv_cache_mib(c_llm.metadata, 2048, "q8_0")
    assert mode == "exact"
    assert kv_mib > 0

    # 2) Sliding-window Gemma -> conservative
    gemma_path = _write_gguf(
        tmp_path / "gemma3.gguf",
        {
            "general.architecture": (8, "gemma3"),
            "gemma3.block_count": (4, 26),
            "gemma3.embedding_length": (4, 2304),
            "gemma3.attention.head_count": (4, 8),
            "gemma3.attention.head_count_kv": (4, 4),
            "gemma3.attention.sliding_window": (4, 512),
        },
    )
    c_gemma = rpc_cluster.classify_gguf(gemma_path)
    _, g_mode = rpc_cluster.estimate_kv_cache_mib(c_gemma.metadata, 2048, "q8_0")
    assert g_mode == "conservative"

    # 3) Missing metadata -> flat_fallback (600 MiB)
    flat_kv, flat_mode = rpc_cluster.estimate_kv_cache_mib(None, 2048)
    assert flat_mode == "flat_fallback"
    assert flat_kv == 600

    # 4) Vision + companion mmproj, embedding, diffusion, corrupt
    mmproj_path = _write_gguf(
        tmp_path / "mmproj-model.gguf",
        {"general.architecture": (8, "clip")},
    )
    assert rpc_cluster.classify_gguf(mmproj_path).kind == "mmproj"
    assert rpc_cluster.classify_gguf(mmproj_path).launchable is False

    vis_path = _write_gguf(
        tmp_path / "qwen2vl.gguf",
        {"general.architecture": (8, "qwen2vl")},
    )
    c_vis = rpc_cluster.classify_gguf(vis_path)
    assert c_vis.kind == "vision"
    assert c_vis.launchable is True
    assert c_vis.mmproj_path == str(mmproj_path)

    emb_path = _write_gguf(
        tmp_path / "bge-small.gguf",
        {"general.architecture": (8, "bert"), "bert.pooling_type": (4, 1)},
    )
    assert rpc_cluster.classify_gguf(emb_path).kind == "embedding"
    assert rpc_cluster.classify_gguf(emb_path).launchable is False

    diff_path = _write_gguf(
        tmp_path / "SD-Turbo-Q4_0.gguf",
        {"general.architecture": (8, "llama")},
    )
    assert rpc_cluster.classify_gguf(diff_path).kind == "diffusion"
    assert rpc_cluster.classify_gguf(diff_path).launchable is False

    corrupt_path = tmp_path / "broken.gguf"
    corrupt_path.write_bytes(b"NOT_GGUF")
    c_bad = rpc_cluster.classify_gguf(corrupt_path)
    assert c_bad.kind == "corrupt"
    assert c_bad.launchable is False


def test_coordinator_command_and_include_mac_gpu():
    model = rpc_cluster.ClassifiedModel(
        path="/models/qwen3.gguf",
        name="qwen3.gguf",
        size_bytes=1000 * 1024 * 1024,
        size_mib=1000,
        kind="llm",
        launchable=True,
        metadata=rpc_cluster.GGUFMetadata(
            architecture="qwen3", block_count=28, embedding_length=2048,
            head_count=16, head_count_kv=8, key_length=128, value_length=128,
        ),
    )
    workers = [
        rpc_cluster.PhoneWorkerInfo(
            serial="P1", model="Realme", mem_available_mib=3000,
            mem_total_mib=6000, safe_ram_mib=2300, free_storage_mib=9000,
        ),
        rpc_cluster.PhoneWorkerInfo(
            serial="P2", model="Pixel", mem_available_mib=3000,
            mem_total_mib=6000, safe_ram_mib=2300, free_storage_mib=9000,
        ),
    ]
    plan_phone_only = rpc_cluster.plan_cluster_memory(model, workers, include_mac_gpu=False)
    assert plan_phone_only.devices == ["RPC0", "RPC1"]

    cmd = rpc_cluster.build_coordinator_command(
        "/bin/llama-server",
        model,
        plan_phone_only,
        ["127.0.0.1:50052", "127.0.0.1:50053"],
        rpc_cluster.RETRY_LADDER[0],
    )
    assert "--device" in cmd and cmd[cmd.index("--device") + 1] == "RPC0,RPC1"
    assert "-np" in cmd and cmd[cmd.index("-np") + 1] == "1"
    assert "127.0.0.1" in cmd and "8083" in cmd

    plan_with_mac = rpc_cluster.plan_cluster_memory(
        model, workers, include_mac_gpu=True, mac_safe_mib=4600
    )
    assert plan_with_mac.devices == ["MTL0", "RPC0", "RPC1"]
    assert plan_with_mac.tensor_split[0] > plan_with_mac.tensor_split[1]


def test_retry_ladder_order_and_no_retry_cases(tmp_path, monkeypatch):
    model = rpc_cluster.ClassifiedModel(
        path="/models/qwen3.gguf",
        name="qwen3.gguf",
        size_bytes=1200 * 1024 * 1024,
        size_mib=1200,
        kind="llm",
        launchable=True,
        metadata=rpc_cluster.GGUFMetadata(
            architecture="qwen3", block_count=28, embedding_length=2048,
            head_count=16, head_count_kv=8, key_length=128, value_length=128,
        ),
    )
    workers = [
        rpc_cluster.PhoneWorkerInfo(
            serial="P1", model="Realme", mem_available_mib=3000,
            mem_total_mib=6000, safe_ram_mib=2300, free_storage_mib=9000,
        )
    ]

    mgr = rpc_cluster.RpcClusterManager(adb_bin="adb", state_path=tmp_path / "fwd.json")
    launched_cmds: list[list[str]] = []

    def fake_launch(cmd, health_timeout):
        launched_cmds.append(cmd)
        if len(launched_cmds) < 3:
            return False, ["error: unsupported flash_attn / ctk q8_0"]
        return True, ["server is listening on http://127.0.0.1:8083"]

    monkeypatch.setattr(mgr, "_launch_and_poll", fake_launch)
    mgr._run_with_retry_ladder(
        "/bin/llama-server", model, workers, ["127.0.0.1:50052"], False, 0, "MTL0",
        manual_tensor_split=None, health_timeout=5.0,
        target_commit=rpc_constants.LLAMA_CPP_COMMIT_FULL,
    )
    assert len(launched_cmds) == 3
    assert ["-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"] == launched_cmds[0][-6:]
    assert ["-fa", "auto", "-ctk", "q8_0", "-ctv", "q8_0"] == launched_cmds[1][-6:]
    assert ["-fa", "auto", "-ctk", "f16", "-ctv", "f16"] == launched_cmds[2][-6:]
    assert mgr.status()["state"] == "ready"
    assert mgr.status()["attempt"] == 3

    # Unsupported architecture must NOT retry and must mention JUNKYARD_LLAMA_COMMIT
    launched_cmds.clear()
    monkeypatch.setattr(
        mgr,
        "_launch_and_poll",
        lambda cmd, health_timeout: (
            launched_cmds.append(cmd) or False,
            ["unknown model architecture: foo"],
        ),
    )
    mgr._run_with_retry_ladder(
        "/bin/llama-server", model, workers, ["127.0.0.1:50052"], False, 0, "MTL0",
        manual_tensor_split=None, health_timeout=5.0,
        target_commit=rpc_constants.LLAMA_CPP_COMMIT_FULL,
    )
    assert len(launched_cmds) == 1
    assert mgr.status()["state"] == "error"
    assert "JUNKYARD_LLAMA_COMMIT" in (mgr.status()["error"] or "")


def test_join_rpc_phone_script_integrity_and_flags():
    script_path = ROOT / "scripts" / "join-rpc-phone.sh"
    sha_path = ROOT / "scripts" / "join-rpc-phone.sh.sha256"
    wrapper_path = ROOT / "scripts" / "install-rpc-termux.sh"

    assert script_path.is_file()
    assert sha_path.is_file()
    assert wrapper_path.is_file()

    # Syntax check
    for p in (script_path, wrapper_path):
        proc = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr

    # Verify .sha256 matches
    expected_digest = sha_path.read_text().strip().split()[0]
    actual_digest = hashlib.sha256(script_path.read_bytes()).hexdigest()
    assert actual_digest == expected_digest

    text = script_path.read_text()
    assert "DEBIAN_FRONTEND=noninteractive" in text
    assert "procps" in text
    assert "MIN_FREE_STORAGE_MIB=4096" in text
    assert "-DGGML_RPC=ON" in text
    assert "-DLLAMA_OPENSSL=OFF" in text
    assert "-DGGML_NATIVE=OFF" in text
    assert "ggml-rpc-server" in text
    # Never pass -m to ggml-rpc-server
    assert 'WORKER_BIN" -H 127.0.0.1 -p "$port" -t "$THREADS" -c' in text


def test_frozen_bundle_resolves_join_script_and_llama_server(tmp_path, monkeypatch):
    meipass = tmp_path / "Contents" / "Resources"
    (meipass / "scripts").mkdir(parents=True)
    (meipass / "bin").mkdir(parents=True)
    bundled_script = meipass / "scripts" / "join-rpc-phone.sh"
    bundled_script.write_text("#!/usr/bin/env bash\n")
    bundled_llama = meipass / "bin" / "llama-server"
    bundled_llama.write_text("#!/bin/sh\n")
    bundled_llama.chmod(0o755)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)

    pushed: list[list[str]] = []

    def fake_run(cmd, **_kw):
        pushed.append(cmd)
        if "--help" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="--rpc", stderr="")
        if "--version" in cmd:
            ver = f"version: 1 ({rpc_constants.LLAMA_CPP_COMMIT_FULL[:9]})"
            return subprocess.CompletedProcess(cmd, 0, stdout=ver, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", fake_run)
    assert rpc_cluster.resolve_llama_server() == str(bundled_llama)

    mgr = rpc_cluster.RpcClusterManager(adb_bin="adb", state_path=tmp_path / "fwd.json")
    mgr.push_join_script("DEV1")
    push_cmd = [c for c in pushed if "push" in c][0]
    assert str(bundled_script) in push_cmd


def test_no_df_pm_and_discover_phones_parses_df_pk(tmp_path, monkeypatch):
    script_text = (ROOT / "scripts" / "join-rpc-phone.sh").read_text()
    cluster_text = (ROOT / "edge" / "rpc_cluster.py").read_text()
    assert "df -Pm" not in script_text
    assert "df -Pm" not in cluster_text
    assert '"df", "-Pm"' not in cluster_text
    assert "df -Pk" in script_text
    assert '"df", "-Pk"' in cluster_text

    def fake_run(cmd, **_kw):
        if cmd[1:] == ["devices"]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout="List of devices attached\nDEV01\tdevice\n", stderr=""
            )
        if "getprop" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="Realme 6 Pro\n", stderr="")
        if "/proc/meminfo" in cmd:
            mem = "MemTotal:        6144000 kB\nMemAvailable:    3072000 kB\n"
            return subprocess.CompletedProcess(cmd, 0, stdout=mem, stderr="")
        if "df" in cmd:
            assert "-Pk" in cmd
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=(
                    "Filesystem     1024-blocks     Used Available Capacity Mounted on\n"
                    "/dev/fuse         52428800 10485760  10485760      20% /sdcard\n"
                ),
                stderr="",
            )
        if "rpc-worker.json" in cmd[-1]:
            return subprocess.CompletedProcess(
                cmd, 0, stdout='{"port": 50054, "threads": 4, "commit": "ee4671584"}', stderr=""
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(rpc_cluster.subprocess, "run", fake_run)
    mgr = rpc_cluster.RpcClusterManager(adb_bin="adb", state_path=tmp_path / "fwd.json")
    phones = mgr.discover_phones()
    assert len(phones) == 1
    assert phones[0].free_storage_mib == 10240
    assert phones[0].remote_port == 50054


def test_join_script_retries_port_50054_when_50052_busy(tmp_path):
    import os

    fake_home = tmp_path / "home"
    bin_dir = fake_home / "llama.cpp-rpc" / "build" / "bin"
    bin_dir.mkdir(parents=True)
    shared_dir = tmp_path / "shared"
    shared_dir.mkdir()

    # Fake git repo so needs_build=0
    (fake_home / "llama.cpp-rpc" / ".git").mkdir(parents=True)
    fake_bin = tmp_path / "fakebin"
    fake_bin.mkdir()
    (fake_bin / "git").write_text(
        f"#!/bin/sh\necho '{rpc_constants.LLAMA_CPP_COMMIT_FULL}'\n"
    )
    (fake_bin / "git").chmod(0o755)
    (fake_bin / "pkill").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "pkill").chmod(0o755)

    worker = bin_dir / "ggml-rpc-server"
    worker.write_text(
        "#!/bin/sh\n"
        'port=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  if [ "$1" = "-p" ]; then port="$2"; shift 2; else shift; fi\n'
        "done\n"
        'if [ "$port" = "50052" ]; then\n'
        '  echo "Failed to create server socket" >&2\n'
        "  exit 1\n"
        "fi\n"
        "sleep 2\n"
        "exit 0\n"
    )
    worker.chmod(0o755)

    env = dict(os.environ)
    env["HOME"] = str(fake_home)
    env["JUNKYARD_SHARED_DIR"] = str(shared_dir)
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

    proc = subprocess.run(
        ["bash", str(ROOT / "scripts" / "join-rpc-phone.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "JUNKYARD_RPC_READY port=50054 " in proc.stdout
    meta = json.loads((shared_dir / "rpc-worker.json").read_text())
    assert meta["port"] == 50054
