"""Universal multi-phone ggml-rpc cluster manager, GGUF classifier, and coordinator."""

from __future__ import annotations

import atexit
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from .adb_util import get_resource_root, resolve_adb_binary
from .config import EdgeError
from .rpc_constants import (
    CLUSTER_FORWARDS_STATE_PATH,
    COORDINATOR_PORT,
    MAC_RAM_RESERVE_MIB,
    MIN_FREE_STORAGE_MIB,
    MIN_SAFE_PHONE_RAM_MIB,
    PHONE_RAM_RESERVE_MIB,
    RPC_BASE_LOCAL_PORT,
    RPC_MAX_LOCAL_PORT,
    RPC_REMOTE_CANDIDATES,
    matches_pinned_commit,
    resolve_llama_commit,
)

RUNTIME_OVERHEAD_MIB = 450
FLAT_KV_FALLBACK_MIB = 600

RETRY_LADDER: tuple[tuple[str, ...], ...] = (
    ("-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0"),
    ("-fa", "auto", "-ctk", "q8_0", "-ctv", "q8_0"),
    ("-fa", "auto", "-ctk", "f16", "-ctv", "f16"),
)

_NON_STANDARD_ARCHS = frozenset({"deepseek", "deepseek2", "mamba", "rwkv", "jamba"})
_EMBEDDING_ARCHS = frozenset({"bert", "nomic-bert", "bge", "jina-bert-v2"})
_VISION_ARCHS = frozenset({"qwen2vl", "qwen25vl", "llava", "minicpmv", "mllama", "internvl"})
_DIFFUSION_KEYWORDS = ("sd-turbo", "sd_turbo", "stable-diffusion", "flux")
_FA_KV_ERROR_MARKERS = (
    "flash_attn",
    "flash attention",
    "flash-attn",
    "ctk",
    "ctv",
    "cache type",
    "kv cache type",
    "unsupported cache",
    "ggml_type",
)
_NO_RETRY_MARKERS = (
    "out of memory",
    "failed to allocate",
    "peer closed",
    "connection reset",
    "address already in use",
    "bind failed",
)
_UNSUPPORTED_ARCH_MARKERS = (
    "unknown model architecture",
    "unsupported model architecture",
    "unknown tensor type",
    "unsupported tensor type",
    "unknown quant",
    "unsupported quant",
)

# GGUF scalar sizes for fixed-width KV value skipping
_GGUF_SCALAR_SIZES = {
    0: 1,   # UINT8
    1: 1,   # INT8
    2: 2,   # UINT16
    3: 2,   # INT16
    4: 4,   # UINT32
    5: 4,   # INT32
    6: 4,   # FLOAT32
    7: 1,   # BOOL
    10: 8,  # UINT64
    11: 8,  # INT64
    12: 8,  # FLOAT64
}


@dataclass
class PhoneWorkerInfo:
    serial: str
    model: str
    mem_available_mib: int
    mem_total_mib: int
    safe_ram_mib: int
    free_storage_mib: int | None
    remote_port: int | None = None
    local_port: int | None = None
    worker_commit: str | None = None
    threads: int | None = None
    insufficient_ram: bool = False
    reason: str | None = None


@dataclass
class GGUFMetadata:
    architecture: str = ""
    file_type: int | None = None
    block_count: int | None = None
    embedding_length: int | None = None
    head_count: int | None = None
    head_count_kv: int | None = None
    key_length: int | None = None
    value_length: int | None = None
    sliding_window: int | None = None
    context_length: int | None = None
    pooling_type: int | None = None
    has_vision: bool = False


@dataclass
class ClassifiedModel:
    path: str
    name: str
    size_bytes: int
    size_mib: int
    kind: str  # llm, vision, mmproj, embedding, reranker, diffusion, corrupt
    launchable: bool
    architecture: str = ""
    mmproj_path: str | None = None
    reason: str | None = None
    metadata: GGUFMetadata | None = None


@dataclass
class ClusterMemoryPlan:
    context_size: int
    kv_cache_mib: int
    kv_estimate_mode: str  # exact, conservative, flat_fallback
    total_required_mib: int
    total_safe_mib: int
    tensor_split: list[int]
    devices: list[str]
    include_mac_gpu: bool
    mac_safe_mib: int


def resolve_adb() -> str | None:
    """Resolve adb across bundled, PATH, and standard macOS Homebrew/SDK locations."""
    found = resolve_adb_binary()
    if found:
        return found
    for candidate in (
        Path("/opt/homebrew/bin/adb"),
        Path("/usr/local/bin/adb"),
        Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def resolve_llama_server(
    configured_path: str | None = None,
    expected_commit: str | None = None,
) -> str:
    """Resolve llama-server, verify --rpc support, and check pinned commit alignment."""
    target_commit = resolve_llama_commit(expected_commit)
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        res = get_resource_root()
        candidates.extend(
            [
                res / "bin" / "llama-server",
                Path(sys.executable).resolve().parent / "bin" / "llama-server",
            ]
        )
    candidates.append(Path.home() / "llama.cpp-rpc" / "build" / "bin" / "llama-server")
    if configured_path:
        candidates.append(Path(configured_path).expanduser())
    for extra in (
        shutil.which("llama-server"),
        "/opt/homebrew/bin/llama-server",
        "/usr/local/bin/llama-server",
    ):
        if extra:
            candidates.append(Path(extra))

    binary: str | None = None
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            binary = str(cand)
            break
    if not binary:
        raise EdgeError(
            "llama-server binary not found. Build ~/llama.cpp-rpc/build/bin/llama-server "
            "or install llama.cpp with -DGGML_RPC=ON."
        )

    try:
        help_proc = subprocess.run(
            [binary, "--help"], capture_output=True, text=True, timeout=5
        )
        help_text = (help_proc.stdout or "") + "\n" + (help_proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as err:
        raise EdgeError(f"Failed to inspect llama-server --help: {err}") from err
    if "--rpc" not in help_text:
        raise EdgeError(
            f"llama-server at {binary} does not support --rpc (build with -DGGML_RPC=ON)"
        )

    try:
        ver_proc = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=5
        )
        ver_text = (ver_proc.stdout or "") + "\n" + (ver_proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as err:
        raise EdgeError(f"Failed to inspect llama-server --version: {err}") from err
    if not matches_pinned_commit(ver_text, target_commit):
        raise EdgeError(
            f"llama-server commit mismatch at {binary}: expected {target_commit[:9]} "
            f"(got: {ver_text.strip() or 'unknown'})"
        )
    return binary


def detect_mac_memory(mtl_free_mib: int | None = None) -> dict[str, int]:
    """Read macOS total/available RAM via sysctl + vm_stat (never /proc/meminfo)."""
    if sys.platform != "darwin":
        return {"total_mib": 0, "avail_mib": 0, "safe_mib": 0}
    try:
        memsize_out = subprocess.check_output(
            ["sysctl", "-n", "hw.memsize"], text=True, timeout=3
        ).strip()
        total_bytes = int(memsize_out)
        pagesize_out = subprocess.check_output(
            ["sysctl", "-n", "hw.pagesize"], text=True, timeout=3
        ).strip()
        page_size = int(pagesize_out)
        vm_out = subprocess.check_output(["vm_stat"], text=True, timeout=3)
    except (OSError, subprocess.SubprocessError, ValueError) as err:
        raise EdgeError(f"Failed to read macOS memory via sysctl/vm_stat: {err}") from err

    header_match = re.search(r"page size of (\d+) bytes", vm_out)
    if header_match:
        page_size = int(header_match.group(1))

    pages = 0
    for label in ("Pages free", "Pages inactive", "Pages purgeable"):
        m = re.search(rf"{re.escape(label)}:\s+(\d+)\.", vm_out)
        if m:
            pages += int(m.group(1))

    total_mib = total_bytes // (1024 * 1024)
    avail_mib = (pages * page_size) // (1024 * 1024)
    safe_mib = max(0, avail_mib - MAC_RAM_RESERVE_MIB)
    if mtl_free_mib is not None and mtl_free_mib >= 0:
        safe_mib = min(safe_mib, mtl_free_mib)
    return {"total_mib": total_mib, "avail_mib": avail_mib, "safe_mib": safe_mib}


def _read_gguf_str(fh) -> str:
    raw_len = fh.read(8)
    if len(raw_len) < 8:
        raise ValueError("Truncated GGUF string length")
    (length,) = struct.unpack("<Q", raw_len)
    if length > 16 * 1024 * 1024:
        raise ValueError("Unreasonable GGUF string length")
    data = fh.read(length)
    if len(data) < length:
        raise ValueError("Truncated GGUF string data")
    return data.decode("utf-8", errors="replace")


def _skip_or_read_gguf_value(fh, vtype: int, store: bool = True):
    if vtype in _GGUF_SCALAR_SIZES:
        size = _GGUF_SCALAR_SIZES[vtype]
        raw = fh.read(size)
        if len(raw) < size:
            raise ValueError("Truncated GGUF scalar")
        if not store:
            return None
        fmt = {
            0: "<B", 1: "<b", 2: "<H", 3: "<h",
            4: "<I", 5: "<i", 6: "<f", 7: "<?",
            10: "<Q", 11: "<q", 12: "<d",
        }[vtype]
        return struct.unpack(fmt, raw)[0]
    if vtype == 8:  # STRING
        if not store:
            raw_len = fh.read(8)
            if len(raw_len) < 8:
                raise ValueError("Truncated GGUF string length")
            (length,) = struct.unpack("<Q", raw_len)
            fh.seek(length, os.SEEK_CUR)
            return None
        return _read_gguf_str(fh)
    if vtype == 9:  # ARRAY
        raw_hdr = fh.read(12)
        if len(raw_hdr) < 12:
            raise ValueError("Truncated GGUF array header")
        elem_type, count = struct.unpack("<IQ", raw_hdr)
        if elem_type in _GGUF_SCALAR_SIZES:
            fh.seek(count * _GGUF_SCALAR_SIZES[elem_type], os.SEEK_CUR)
            return None
        for _ in range(count):
            _skip_or_read_gguf_value(fh, elem_type, store=False)
        return None
    raise ValueError(f"Unknown GGUF value type: {vtype}")


def parse_gguf_header(path: Path) -> GGUFMetadata:
    """Parse GGUF v2/v3 header metadata in pure Python."""
    with Path(path).open("rb") as fh:
        magic = fh.read(4)
        if magic != b"GGUF":
            raise ValueError("Not a GGUF file (bad magic)")
        hdr = fh.read(20)
        if len(hdr) < 20:
            raise ValueError("Truncated GGUF header")
        version, _tensor_count, kv_count = struct.unpack("<IQQ", hdr)
        if version not in (2, 3):
            raise ValueError(f"Unsupported GGUF version: {version}")
        if kv_count > 100_000:
            raise ValueError("Unreasonable GGUF KV count")

        kv: dict[str, object] = {}
        for _ in range(kv_count):
            key = _read_gguf_str(fh)
            raw_type = fh.read(4)
            if len(raw_type) < 4:
                raise ValueError("Truncated GGUF KV type")
            (vtype,) = struct.unpack("<I", raw_type)
            val = _skip_or_read_gguf_value(fh, vtype, store=True)
            if val is not None:
                kv[key] = val

    arch = str(kv.get("general.architecture", "") or "").lower()

    def _int_key(*names: str) -> int | None:
        for name in names:
            v = kv.get(name)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
        return None

    return GGUFMetadata(
        architecture=arch,
        file_type=_int_key("general.file_type"),
        block_count=_int_key(f"{arch}.block_count", "llama.block_count"),
        embedding_length=_int_key(f"{arch}.embedding_length", "llama.embedding_length"),
        head_count=_int_key(f"{arch}.attention.head_count", "llama.attention.head_count"),
        head_count_kv=_int_key(
            f"{arch}.attention.head_count_kv", "llama.attention.head_count_kv"
        ),
        key_length=_int_key(f"{arch}.attention.key_length", "llama.attention.key_length"),
        value_length=_int_key(f"{arch}.attention.value_length", "llama.attention.value_length"),
        sliding_window=_int_key(
            f"{arch}.attention.sliding_window", "llama.attention.sliding_window"
        ),
        context_length=_int_key(f"{arch}.context_length", "llama.context_length"),
        pooling_type=_int_key(f"{arch}.pooling_type", "pooling_type"),
        has_vision=any(k.startswith("vision.") or ".vision." in k for k in kv),
    )


def classify_gguf(path: Path) -> ClassifiedModel:
    """Classify a .gguf file into llm/vision/mmproj/embedding/reranker/diffusion/corrupt."""
    p = Path(path)
    size_bytes = p.stat().st_size if p.is_file() else 0
    size_mib = max(1, size_bytes // (1024 * 1024)) if size_bytes > 0 else 0
    lower_name = p.name.lower()

    try:
        meta = parse_gguf_header(p)
    except (OSError, ValueError, struct.error) as err:
        return ClassifiedModel(
            path=str(p),
            name=p.name,
            size_bytes=size_bytes,
            size_mib=size_mib,
            kind="corrupt",
            launchable=False,
            reason=str(err),
        )

    arch = meta.architecture
    if any(tok in lower_name or tok in arch for tok in _DIFFUSION_KEYWORDS):
        return ClassifiedModel(
            path=str(p),
            name=p.name,
            size_bytes=size_bytes,
            size_mib=size_mib,
            kind="diffusion",
            launchable=False,
            architecture=arch,
            reason="Diffusion models are not supported by llama-server",
            metadata=meta,
        )

    if "mmproj" in lower_name or arch == "clip":
        return ClassifiedModel(
            path=str(p),
            name=p.name,
            size_bytes=size_bytes,
            size_mib=size_mib,
            kind="mmproj",
            launchable=False,
            architecture=arch,
            reason="Multimodal projector file (not standalone)",
            metadata=meta,
        )

    if (meta.pooling_type is not None and meta.pooling_type > 0) or arch in _EMBEDDING_ARCHS:
        kind = "reranker" if "rerank" in lower_name else "embedding"
        return ClassifiedModel(
            path=str(p),
            name=p.name,
            size_bytes=size_bytes,
            size_mib=size_mib,
            kind=kind,
            launchable=False,
            architecture=arch,
            reason=f"{kind.capitalize()} model is not chat-launchable",
            metadata=meta,
        )

    if meta.has_vision or arch in _VISION_ARCHS:
        mmproj = next(
            (
                str(cand)
                for cand in sorted(p.parent.glob("*.gguf"))
                if cand != p and "mmproj" in cand.name.lower()
            ),
            None,
        )
        return ClassifiedModel(
            path=str(p),
            name=p.name,
            size_bytes=size_bytes,
            size_mib=size_mib,
            kind="vision",
            launchable=mmproj is not None,
            architecture=arch,
            mmproj_path=mmproj,
            reason=None if mmproj else "Companion mmproj .gguf not found",
            metadata=meta,
        )

    return ClassifiedModel(
        path=str(p),
        name=p.name,
        size_bytes=size_bytes,
        size_mib=size_mib,
        kind="llm",
        launchable=True,
        architecture=arch,
        metadata=meta,
    )


def scan_models(roots: list[Path] | None = None) -> list[ClassifiedModel]:
    """Recursively scan ~/models and ~/Models for .gguf files and classify each."""
    search_roots = roots or [Path.home() / "models", Path.home() / "Models"]
    seen: set[Path] = set()
    results: list[ClassifiedModel] = []
    for root in search_roots:
        if not root.is_dir():
            continue
        for file_path in sorted(root.rglob("*.gguf")):
            resolved = file_path.resolve()
            if resolved in seen or not file_path.is_file():
                continue
            seen.add(resolved)
            results.append(classify_gguf(file_path))
    return results


def estimate_kv_cache_mib(
    meta: GGUFMetadata | None, ctx: int, kv_dtype: str = "q8_0"
) -> tuple[int, str]:
    """Estimate KV cache MiB and report estimate mode (exact / conservative / flat_fallback)."""
    if meta is None or not meta.block_count or not meta.head_count:
        return FLAT_KV_FALLBACK_MIB, "flat_fallback"

    n_layers = meta.block_count
    n_kv_heads = meta.head_count_kv or meta.head_count

    if meta.key_length and meta.value_length:
        key_len = meta.key_length
        value_len = meta.value_length
    elif meta.embedding_length and meta.head_count:
        head_dim = meta.embedding_length // meta.head_count
        key_len = head_dim
        value_len = head_dim
    else:
        return FLAT_KV_FALLBACK_MIB, "flat_fallback"

    bytes_per_elem = 1.0625 if kv_dtype == "q8_0" else 2.0
    kv_bytes = n_layers * n_kv_heads * (key_len + value_len) * ctx * bytes_per_elem
    kv_mib = max(1, math.ceil(kv_bytes / (1024 * 1024)))

    non_standard = (
        (meta.sliding_window is not None and meta.sliding_window > 0)
        or meta.architecture in _NON_STANDARD_ARCHS
    )
    mode = "conservative" if non_standard else "exact"
    return kv_mib, mode


def plan_cluster_memory(
    model: ClassifiedModel,
    workers: list[PhoneWorkerInfo],
    *,
    include_mac_gpu: bool = False,
    mac_safe_mib: int = 0,
    mac_device_id: str = "MTL0",
    kv_dtype: str = "q8_0",
    manual_tensor_split: list[int] | None = None,
) -> ClusterMemoryPlan:
    """Validate safe RAM across selected devices, step ctx 2048->1024, and build tensor split."""
    eligible: list[tuple[str, int]] = []
    if include_mac_gpu:
        eligible.append((mac_device_id, max(0, mac_safe_mib)))

    for idx, w in enumerate(workers):
        if w.insufficient_ram or w.safe_ram_mib < MIN_SAFE_PHONE_RAM_MIB:
            raise EdgeError(
                f"Device {w.serial} has insufficient safe RAM "
                f"({w.safe_ram_mib} MiB < {MIN_SAFE_PHONE_RAM_MIB} MiB minimum)"
            )
        eligible.append((f"RPC{idx}", w.safe_ram_mib))

    if not eligible:
        raise EdgeError("No eligible devices with sufficient safe RAM")

    total_safe_mib = sum(ram for _, ram in eligible)
    chosen_ctx = None
    chosen_kv_mib = 0
    chosen_mode = "flat_fallback"
    chosen_req = 0

    for ctx in (2048, 1024):
        kv_mib, mode = estimate_kv_cache_mib(model.metadata, ctx, kv_dtype=kv_dtype)
        req_mib = model.size_mib + kv_mib + RUNTIME_OVERHEAD_MIB
        if req_mib <= total_safe_mib:
            chosen_ctx = ctx
            chosen_kv_mib = kv_mib
            chosen_mode = mode
            chosen_req = req_mib
            break

    if chosen_ctx is None:
        kv_1024, _ = estimate_kv_cache_mib(model.metadata, 1024, kv_dtype=kv_dtype)
        req_1024 = model.size_mib + kv_1024 + RUNTIME_OVERHEAD_MIB
        raise EdgeError(
            f"Insufficient pooled safe RAM for {model.name} at ctx=1024: "
            f"need {req_1024} MiB, have {total_safe_mib} MiB"
        )

    if manual_tensor_split is not None:
        if len(manual_tensor_split) != len(eligible) or any(x <= 0 for x in manual_tensor_split):
            raise EdgeError("manual_tensor_split must match active device count with positive ints")
        tensor_split = list(manual_tensor_split)
    else:
        tensor_split = [max(1, int(round((ram / total_safe_mib) * 100))) for _, ram in eligible]

    return ClusterMemoryPlan(
        context_size=chosen_ctx,
        kv_cache_mib=chosen_kv_mib,
        kv_estimate_mode=chosen_mode,
        total_required_mib=chosen_req,
        total_safe_mib=total_safe_mib,
        tensor_split=tensor_split,
        devices=[dev_id for dev_id, _ in eligible],
        include_mac_gpu=include_mac_gpu,
        mac_safe_mib=max(0, mac_safe_mib),
    )


def classify_launch_failure(log_text: str, target_commit: str) -> tuple[str, str]:
    """Classify llama-server failure into ('unsupported_arch'|'fa_kv_retry'|'fatal', message)."""
    lower = log_text.lower()
    for marker in _UNSUPPORTED_ARCH_MARKERS:
        if marker in lower:
            return (
                "unsupported_arch",
                f"Unsupported model architecture or quantization ({marker}); "
                f"update JUNKYARD_LLAMA_COMMIT (currently {target_commit[:9]})",
            )
    for marker in _NO_RETRY_MARKERS:
        if marker in lower:
            return "fatal", log_text.strip() or marker
    for marker in _FA_KV_ERROR_MARKERS:
        if marker in lower:
            return "fa_kv_retry", log_text.strip() or marker
    return "fatal", log_text.strip() or "llama-server failed to start"


def build_coordinator_command(
    llama_server_bin: str,
    model: ClassifiedModel,
    plan: ClusterMemoryPlan,
    rpc_endpoints: list[str],
    extra_flags: tuple[str, ...],
    port: int = COORDINATOR_PORT,
) -> list[str]:
    """Build the llama-server coordinator CLI command."""
    cmd = [
        llama_server_bin,
        "-m",
        model.path,
        "--rpc",
        ",".join(rpc_endpoints),
        "--device",
        ",".join(plan.devices),
        "--tensor-split",
        ",".join(str(x) for x in plan.tensor_split),
        "-ngl",
        "99",
        "-np",
        "1",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-c",
        str(plan.context_size),
        *extra_flags,
    ]
    if model.kind == "vision" and model.mmproj_path:
        cmd.extend(["--mmproj", model.mmproj_path])
    return cmd


def sweep_stale_forwards(
    adb_bin: str | None,
    state_path: Path = CLUSTER_FORWARDS_STATE_PATH,
) -> list[tuple[str, int]]:
    """Remove persisted and live adb forwards in 50052..50099 individually (never --remove-all)."""
    targets: set[tuple[str, int]] = set()
    if state_path.is_file():
        try:
            saved = json.loads(state_path.read_text())
            for item in saved if isinstance(saved, list) else []:
                serial = item.get("serial")
                lport = int(item.get("local_port", 0))
                if serial and RPC_BASE_LOCAL_PORT <= lport <= RPC_MAX_LOCAL_PORT:
                    targets.add((str(serial), lport))
        except (OSError, ValueError, TypeError):
            pass

    if adb_bin:
        try:
            proc = subprocess.run(
                [adb_bin, "forward", "--list"], capture_output=True, text=True, timeout=5
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].startswith("tcp:"):
                        try:
                            lport = int(parts[1][4:])
                        except ValueError:
                            continue
                        if RPC_BASE_LOCAL_PORT <= lport <= RPC_MAX_LOCAL_PORT:
                            targets.add((parts[0], lport))
        except (OSError, subprocess.SubprocessError):
            pass

    removed: list[tuple[str, int]] = []
    if adb_bin:
        for serial, lport in sorted(targets):
            try:
                subprocess.run(
                    [adb_bin, "-s", serial, "forward", "--remove", f"tcp:{lport}"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                removed.append((serial, lport))
            except (OSError, subprocess.SubprocessError):
                pass

    try:
        if state_path.exists():
            state_path.unlink()
    except OSError:
        pass
    return removed


def _persist_forwards(
    forwards: list[tuple[str, int]],
    state_path: Path = CLUSTER_FORWARDS_STATE_PATH,
) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [{"serial": s, "local_port": p} for s, p in forwards]
    state_path.write_text(json.dumps(payload, indent=2))


def probe_rpc_endpoint(host: str, port: int, timeout: float = 3.0) -> bool:
    """Send a ggml-rpc HELLO probe; immediate EOF or timeout means no worker is listening."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            # ggml-rpc HELLO command byte + 8-byte payload size (0)
            sock.sendall(struct.pack("<BQ", 17, 0))
            reply = sock.recv(64)
            return len(reply) > 0
    except OSError:
        return False


class RpcClusterManager:
    """Manages ADB-connected ggml-rpc phone workers and the Mac llama-server coordinator."""

    def __init__(
        self,
        adb_bin: str | None = None,
        state_path: Path = CLUSTER_FORWARDS_STATE_PATH,
        coordinator_port: int = COORDINATOR_PORT,
    ):
        self.adb_bin = adb_bin or resolve_adb()
        self.state_path = state_path
        self.coordinator_port = coordinator_port
        self._lock = threading.RLock()
        self._state = "idle"  # idle -> starting -> loading_tensors -> ready -> error
        self._error: str | None = None
        self._started_at: float | None = None
        self._active_flags: tuple[str, ...] = ()
        self._attempt: int = 0
        self._log_tail: list[str] = []
        self._proc: subprocess.Popen | None = None
        self._active_forwards: list[tuple[str, int]] = []
        self._model_name: str | None = None
        self._active_devices: list[str] = []
        self._phone_count: int = 0
        self._cleanup_registered = False

    def _register_cleanup(self) -> None:
        if self._cleanup_registered:
            return
        self._cleanup_registered = True
        atexit.register(self.stop)
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                prev = signal.getsignal(sig)
                if callable(prev) and prev not in (signal.SIG_DFL, signal.SIG_IGN):
                    continue
                signal.signal(sig, lambda *_a: self.stop())
            except (ValueError, OSError):
                pass

    def _adb(self, args: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess:
        if not self.adb_bin:
            raise EdgeError("adb binary not found")
        return subprocess.run(
            [self.adb_bin, *args], capture_output=True, text=True, timeout=timeout
        )

    def discover_phones(self) -> list[PhoneWorkerInfo]:
        """Discover ADB-connected phones, memory, storage, and worker metadata."""
        if not self.adb_bin:
            return []
        proc = self._adb(["devices"], timeout=5.0)
        if proc.returncode != 0:
            return []
        serials: list[str] = []
        for line in proc.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                serials.append(parts[0])

        workers: list[PhoneWorkerInfo] = []
        for serial in serials:
            model_proc = self._adb(["-s", serial, "shell", "getprop", "ro.product.model"])
            model = model_proc.stdout.strip() or serial

            mem_proc = self._adb(["-s", serial, "shell", "cat", "/proc/meminfo"])
            avail_mib = 0
            total_mib = 0
            for mline in mem_proc.stdout.splitlines():
                if mline.startswith("MemAvailable:"):
                    avail_mib = int(mline.split()[1]) // 1024
                elif mline.startswith("MemTotal:"):
                    total_mib = int(mline.split()[1]) // 1024

            df_proc = self._adb(["-s", serial, "shell", "df", "-Pk", "/sdcard"])
            free_storage: int | None = None
            df_lines = [ln for ln in df_proc.stdout.splitlines() if ln.strip()]
            if len(df_lines) >= 2:
                cols = df_lines[-1].split()
                if len(cols) >= 4 and cols[3].isdigit():
                    free_storage = int(cols[3]) // 1024

            safe_mib = max(0, avail_mib - PHONE_RAM_RESERVE_MIB)
            insufficient = safe_mib < MIN_SAFE_PHONE_RAM_MIB

            meta_proc = self._adb(
                ["-s", serial, "shell", "cat", "/sdcard/Download/junkyard/rpc-worker.json"]
            )
            remote_port: int | None = None
            worker_commit: str | None = None
            threads: int | None = None
            if meta_proc.returncode == 0 and meta_proc.stdout.strip():
                try:
                    meta = json.loads(meta_proc.stdout)
                    remote_port = int(meta["port"]) if meta.get("port") else None
                    worker_commit = meta.get("commit")
                    threads = int(meta["threads"]) if meta.get("threads") else None
                except (ValueError, TypeError, KeyError):
                    pass

            if remote_port is None:
                remote_port = self.probe_worker_port(serial)

            workers.append(
                PhoneWorkerInfo(
                    serial=serial,
                    model=model,
                    mem_available_mib=avail_mib,
                    mem_total_mib=total_mib,
                    safe_ram_mib=safe_mib,
                    free_storage_mib=free_storage,
                    remote_port=remote_port,
                    worker_commit=worker_commit,
                    threads=threads,
                    insufficient_ram=insufficient,
                    reason=(
                        f"Safe RAM {safe_mib} MiB < {MIN_SAFE_PHONE_RAM_MIB} MiB"
                        if insufficient
                        else None
                    ),
                )
            )
        return workers

    def probe_worker_port(self, serial: str) -> int | None:
        """Probe candidate remote ports via temporary adb forward + RPC HELLO handshake."""
        for candidate in RPC_REMOTE_CANDIDATES:
            tmp_local = self._find_free_local_port(start=RPC_MAX_LOCAL_PORT - 9)
            fwd = self._adb(
                ["-s", serial, "forward", f"tcp:{tmp_local}", f"tcp:{candidate}"],
                timeout=5.0,
            )
            if fwd.returncode != 0:
                continue
            try:
                if probe_rpc_endpoint("127.0.0.1", tmp_local, timeout=3.0):
                    return candidate
            finally:
                self._adb(
                    ["-s", serial, "forward", "--remove", f"tcp:{tmp_local}"],
                    timeout=5.0,
                )
        return None

    @staticmethod
    def _is_local_port_free(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return True
            except OSError:
                return False

    @classmethod
    def _find_free_local_port(
        cls, start: int = RPC_BASE_LOCAL_PORT, exclude: set[int] | None = None
    ) -> int:
        excluded = exclude or set()
        for port in range(start, RPC_MAX_LOCAL_PORT + 1):
            if port not in excluded and cls._is_local_port_free(port):
                return port
        raise EdgeError("No free local RPC forward ports in 50052..50099")

    def push_join_script(self, serial: str) -> str:
        """Push scripts/join-rpc-phone.sh to /sdcard/Download/junkyard/join-rpc-phone.sh."""
        local_script = get_resource_root() / "scripts" / "join-rpc-phone.sh"
        remote_dir = "/sdcard/Download/junkyard"
        remote_path = f"{remote_dir}/join-rpc-phone.sh"
        self._adb(["-s", serial, "shell", f"mkdir -p {shlex.quote(remote_dir)}"])
        proc = self._adb(["-s", serial, "push", str(local_script), remote_path], timeout=30.0)
        if proc.returncode != 0:
            raise EdgeError(f"Failed to push join-rpc-phone.sh to {serial}: {proc.stderr.strip()}")
        return remote_path

    def setup_forwards(self, workers: list[PhoneWorkerInfo]) -> list[str]:
        """Sweep stale cluster forwards and map each worker to 50052+i."""
        sweep_stale_forwards(self.adb_bin, self.state_path)
        endpoints: list[str] = []
        created: list[tuple[str, int]] = []
        used_ports: set[int] = set()

        for idx, worker in enumerate(workers):
            remote_port = worker.remote_port or RPC_REMOTE_CANDIDATES[0]
            desired = RPC_BASE_LOCAL_PORT + idx
            if desired not in used_ports and self._is_local_port_free(desired):
                local_port = desired
            else:
                local_port = self._find_free_local_port(
                    RPC_BASE_LOCAL_PORT, exclude=used_ports
                )
            used_ports.add(local_port)

            proc = self._adb(
                ["-s", worker.serial, "forward", f"tcp:{local_port}", f"tcp:{remote_port}"],
                timeout=5.0,
            )
            if proc.returncode != 0:
                sweep_stale_forwards(self.adb_bin, self.state_path)
                raise EdgeError(
                    f"Failed to forward {worker.serial} tcp:{local_port}->tcp:{remote_port}"
                )
            worker.local_port = local_port
            created.append((worker.serial, local_port))
            endpoints.append(f"127.0.0.1:{local_port}")

        self._active_forwards = created
        _persist_forwards(created, self.state_path)
        self._register_cleanup()
        return endpoints

    @staticmethod
    def list_rpc_devices(
        llama_server_bin: str,
        rpc_endpoints: list[str],
        include_mac_gpu: bool = False,
        timeout: float = 10.0,
    ) -> dict[str, dict]:
        """Run llama-server --rpc ... --list-devices and parse RPC0.. and MTL0."""
        cmd = [llama_server_bin, "--rpc", ",".join(rpc_endpoints), "--list-devices"]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as err:
            raise EdgeError("Timed out waiting for RPC worker --list-devices") from err
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode != 0 or "peer closed" in output.lower():
            raise EdgeError(f"RPC worker health check failed: {output.strip()}")

        devices: dict[str, dict] = {}
        for line in output.splitlines():
            m = re.search(r"\b(RPC\d+|MTL\d+):\s*(.+)", line)
            if not m:
                continue
            dev_id, desc = m.group(1), m.group(2).strip()
            if dev_id.startswith("MTL") and not include_mac_gpu:
                continue
            free_m = re.search(r"(\d+)\s*MiB\s+free", desc, re.IGNORECASE)
            devices[dev_id] = {
                "description": desc,
                "free_mib": int(free_m.group(1)) if free_m else None,
            }
        return devices

    def start_cluster(
        self,
        model: ClassifiedModel,
        workers: list[PhoneWorkerInfo],
        *,
        include_mac_gpu: bool = False,
        llama_server_bin: str | None = None,
        manual_tensor_split: list[int] | None = None,
        health_timeout: float = 120.0,
    ) -> dict:
        """Start coordinator asynchronously with 3-step FA/KV retry ladder."""
        if not model.launchable:
            raise EdgeError(f"Model {model.name} is not launchable ({model.reason or model.kind})")

        target_commit = resolve_llama_commit()
        bin_path = llama_server_bin or resolve_llama_server(expected_commit=target_commit)
        endpoints = self.setup_forwards(workers)
        listed = self.list_rpc_devices(bin_path, endpoints, include_mac_gpu=include_mac_gpu)

        mac_safe = 0
        mac_dev_id = "MTL0"
        if include_mac_gpu:
            mtl_info = listed.get("MTL0")
            mtl_free = mtl_info["free_mib"] if mtl_info else None
            mac_safe = detect_mac_memory(mtl_free_mib=mtl_free)["safe_mib"]

        with self._lock:
            self._state = "starting"
            self._error = None
            self._started_at = time.monotonic()
            self._log_tail = []
            self._model_name = model.name
            self._phone_count = len(workers)
            devs = ([mac_dev_id] if include_mac_gpu else []) + [
                f"RPC{i}" for i in range(len(workers))
            ]
            self._active_devices = devs

        t = threading.Thread(
            target=self._run_with_retry_ladder,
            args=(bin_path, model, workers, endpoints, include_mac_gpu, mac_safe, mac_dev_id),
            kwargs={
                "manual_tensor_split": manual_tensor_split,
                "health_timeout": health_timeout,
                "target_commit": target_commit,
            },
            daemon=True,
        )
        t.start()
        return self.status()

    def _run_with_retry_ladder(
        self,
        bin_path: str,
        model: ClassifiedModel,
        workers: list[PhoneWorkerInfo],
        endpoints: list[str],
        include_mac_gpu: bool,
        mac_safe: int,
        mac_dev_id: str,
        *,
        manual_tensor_split: list[int] | None,
        health_timeout: float,
        target_commit: str,
    ) -> None:
        for attempt_idx, flags in enumerate(RETRY_LADDER, start=1):
            kv_dtype = "f16" if "f16" in flags else "q8_0"
            try:
                plan = plan_cluster_memory(
                    model,
                    workers,
                    include_mac_gpu=include_mac_gpu,
                    mac_safe_mib=mac_safe,
                    mac_device_id=mac_dev_id,
                    kv_dtype=kv_dtype,
                    manual_tensor_split=manual_tensor_split,
                )
            except EdgeError as err:
                with self._lock:
                    self._state = "error"
                    self._error = str(err)
                return

            cmd = build_coordinator_command(
                bin_path, model, plan, endpoints, flags, port=self.coordinator_port
            )
            with self._lock:
                self._attempt = attempt_idx
                self._active_flags = flags
                self._active_devices = list(plan.devices)
                self._state = "loading_tensors"

            ok, logs = self._launch_and_poll(cmd, health_timeout=health_timeout)
            if ok:
                with self._lock:
                    self._state = "ready"
                    self._error = None
                return

            kind, msg = classify_launch_failure("\n".join(logs), target_commit)
            if kind == "fa_kv_retry" and attempt_idx < len(RETRY_LADDER):
                continue

            with self._lock:
                self._state = "error"
                self._error = msg
            return

    def _launch_and_poll(self, cmd: list[str], health_timeout: float) -> tuple[bool, list[str]]:
        logs: list[str] = []
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
        with self._lock:
            self._proc = proc

        def _drain():
            if not proc.stdout:
                return
            for line in proc.stdout:
                cleaned = line.rstrip()
                logs.append(cleaned)
                with self._lock:
                    self._log_tail = logs[-40:]

        reader = threading.Thread(target=_drain, daemon=True)
        reader.start()

        url = f"http://127.0.0.1:{self.coordinator_port}/health"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + health_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                reader.join(timeout=1.0)
                return False, logs
            try:
                with opener.open(url, timeout=1.0) as resp:
                    if resp.status == 200:
                        return True, logs
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.2)

        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
        reader.join(timeout=1.0)
        logs.append("Timed out waiting for coordinator /health")
        return False, logs

    def stop(self) -> dict:
        """Stop coordinator process and sweep cluster forwards (never touches 8081/8082)."""
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        sweep_stale_forwards(self.adb_bin, self.state_path)
        with self._lock:
            self._active_forwards = []
            self._model_name = None
            self._active_devices = []
            self._phone_count = 0
            self._state = "idle"
            self._error = None
        return self.status()

    def status(self) -> dict:
        with self._lock:
            elapsed = (
                round(time.monotonic() - self._started_at, 2)
                if self._started_at is not None
                else 0.0
            )
            return {
                "state": self._state,
                "error": self._error,
                "model": self._model_name,
                "devices": list(self._active_devices),
                "phone_count": self._phone_count,
                "attempt": self._attempt,
                "active_flags": list(self._active_flags),
                "elapsed_s": elapsed,
                "log_tail": list(self._log_tail),
                "coordinator_port": self.coordinator_port,
                "forwards": [
                    {"serial": s, "local_port": p} for s, p in self._active_forwards
                ],
                "min_free_storage_mib": MIN_FREE_STORAGE_MIB,
            }


def status_dict(info: PhoneWorkerInfo) -> dict:
    return asdict(info)
