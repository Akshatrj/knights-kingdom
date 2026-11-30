"""Dynamic, heterogeneous N-device cluster scheduler and compatibility evaluator."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import EdgeError, atomic_json, private_dir
from .discovery import DeviceInfo
from .models import model_info


SUPPORTED_ARCHES = {"arm64-v8a", "aarch64"}
MIN_WORKER_RAM_MB = 512


@dataclass
class WorkerAllocation:
    """Computed execution slice for a single participating worker."""

    device_id: str
    label: str
    partition_ratio: float
    allocated_ram_mb: int
    estimated_prefill_tps: float
    estimated_decode_tps: float
    bandwidth_mbps: float
    cpu_score: float
    simulated: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ClusterMetrics:
    """Estimated collective performance profile for a worker set."""

    worker_count: int
    model_capacity_mb: int
    fits_model: bool
    single_stream_latency_s: float
    prefill_tps: float
    decode_tps: float
    aggregate_throughput_tps: float
    sustained_score: float

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DistributionPlan:
    """Complete scheduling result for an arbitrary set of selected devices."""

    model_name: str
    context: int
    required_ram_mb: int
    allocations: list[WorkerAllocation] = field(default_factory=list)
    metrics: ClusterMetrics | None = None
    recommendations: list[str] = field(default_factory=list)
    excluded_recommendations: list[dict] = field(default_factory=list)
    live_redistribution_supported: bool = False
    rebalance_note: str = (
        "Active backend requires stopping inference before redistributing partitions."
    )

    def to_dict(self) -> dict:
        return {
            "model_name": self.model_name,
            "context": self.context,
            "required_ram_mb": self.required_ram_mb,
            "allocations": [a.to_dict() for a in self.allocations],
            "metrics": self.metrics.to_dict() if self.metrics else None,
            "recommendations": list(self.recommendations),
            "excluded_recommendations": list(self.excluded_recommendations),
            "live_redistribution_supported": self.live_redistribution_supported,
            "rebalance_note": self.rebalance_note,
        }


def check_compatibility(
    device: DeviceInfo, model_profile: dict, context: int = 1024
) -> tuple[bool, list[str]]:
    """Return (eligible, reasons) explaining clearly why a device can or cannot join."""
    reasons: list[str] = []
    if not device.authorized:
        reasons.append("Device is unauthorized (accept USB debugging prompt on phone).")
    if device.status != "online":
        reasons.append(f"Device status is '{device.status}', expected 'online'.")
    if not device.backend_supported:
        reasons.append("Configured inference backend is not supported on this device.")
    if device.architecture not in SUPPORTED_ARCHES:
        reasons.append(
            f"Unsupported CPU architecture '{device.architecture}'; requires arm64-v8a/aarch64."
        )
    if device.available_ram_mb is None:
        reasons.append("Available RAM could not be measured.")
    elif device.available_ram_mb < MIN_WORKER_RAM_MB:
        reasons.append(
            f"Available RAM ({device.available_ram_mb} MiB) is below minimum worker floor "
            f"({MIN_WORKER_RAM_MB} MiB)."
        )
    model_size_mb = int(model_profile.get("size", 0) // (1024 * 1024))
    if device.free_storage_mb is not None and model_size_mb > 0:
        if device.free_storage_mb < model_size_mb:
            reasons.append(
                f"Insufficient storage: {device.free_storage_mb} MiB free, "
                f"needs {model_size_mb} MiB."
            )
    return (len(reasons) == 0, reasons)


def estimate_gguf_ram_mb(file_size_bytes: int, context: int = 1024) -> int:
    """Dynamically estimate cluster RAM needed for an arbitrary GGUF file + KV cache."""
    size_mb = max(1, int(file_size_bytes) // (1024 * 1024))
    kv_overhead_mb = max(256, int(context * 0.5))
    return int(size_mb * 1.25) + kv_overhead_mb


def scan_local_gguf_models(
    extra_dirs: list[Path] | None = None,
    max_depth: int = 3,
) -> list[dict]:
    """Scan ~/Models and JUNKYARD_MODEL_DIRS (depth <= 3) for local *.gguf files."""
    roots: list[Path] = [Path.home() / "Models"]
    env_dirs = os.environ.get("JUNKYARD_MODEL_DIRS", "")
    for raw in env_dirs.split(os.pathsep):
        if raw.strip():
            roots.append(Path(raw.strip()).expanduser())
    if extra_dirs:
        roots.extend(Path(d).expanduser() for d in extra_dirs)

    found: dict[str, dict] = {}
    for root in roots:
        if not root.is_dir():
            continue
        root_depth = len(root.resolve().parts)
        for dirpath, dirnames, filenames in os.walk(root):
            cur = Path(dirpath)
            if len(cur.resolve().parts) - root_depth >= max_depth:
                dirnames[:] = []
            for fname in sorted(filenames):
                if not fname.lower().endswith(".gguf"):
                    continue
                fpath = cur / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                resolved = str(fpath.resolve())
                if resolved in found:
                    continue
                size_bytes = fpath.stat().st_size
                size_mb = round(size_bytes / (1024 * 1024), 1)
                found[resolved] = {
                    "id": f"local:{fpath.stem}",
                    "name": fname,
                    "path": resolved,
                    "size_bytes": size_bytes,
                    "size_mb": size_mb,
                    "estimated_ram_mb": estimate_gguf_ram_mb(size_bytes, 1024),
                }
    return sorted(found.values(), key=lambda m: (m["name"].lower(), m["path"]))


def custom_models_path() -> Path:
    return Path(
        os.environ.get(
            "JUNKYARD_CUSTOM_MODELS_FILE",
            Path.home() / ".config/junkyard-edge/custom-models.json",
        )
    )


def load_custom_models() -> list[dict]:
    path = custom_models_path()
    try:
        data = json.loads(path.read_text())
        if isinstance(data, list):
            return [row for row in data if isinstance(row, dict) and row.get("path")]
    except (OSError, ValueError):
        pass
    return []


def _save_custom_models(entries: list[dict]) -> None:
    path = custom_models_path()
    private_dir(path.parent)
    atomic_json(path, entries)


def add_custom_model(raw_path: str, name: str | None = None) -> dict:
    """Validate, estimate RAM, and persist a user-supplied local GGUF model path."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise EdgeError("Enter a local .gguf file path.")
    candidate = Path(raw_path.strip()).expanduser()
    if candidate.suffix.lower() != ".gguf":
        raise EdgeError("Model file must end with .gguf.")
    if not candidate.exists():
        raise EdgeError(f"Model file not found: {candidate}")
    if not candidate.is_file():
        raise EdgeError(f"Path is not a regular file: {candidate}")
    resolved = str(candidate.resolve())
    size_bytes = candidate.stat().st_size
    if size_bytes <= 0:
        raise EdgeError(f"Model file is empty: {candidate}")

    size_mb = round(size_bytes / (1024 * 1024), 1)
    display_name = name.strip() if isinstance(name, str) and name.strip() else candidate.name
    entry = {
        "id": f"custom:{candidate.stem}",
        "name": display_name,
        "path": resolved,
        "size_bytes": size_bytes,
        "size_mb": size_mb,
        "estimated_ram_mb": estimate_gguf_ram_mb(size_bytes, 1024),
        "source": "custom",
    }

    entries = [e for e in load_custom_models() if e.get("path") != resolved]
    entries.append(entry)
    entries.sort(key=lambda m: (m["name"].lower(), m["path"]))
    _save_custom_models(entries)
    return entry


def remove_custom_model(path_or_id: str) -> bool:
    if not isinstance(path_or_id, str) or not path_or_id.strip():
        return False
    target = path_or_id.strip()
    try:
        resolved = str(Path(target).expanduser().resolve())
    except OSError:
        resolved = target
    entries = load_custom_models()
    kept = [
        e for e in entries if e.get("path") not in (target, resolved) and e.get("id") != target
    ]
    if len(kept) == len(entries):
        return False
    _save_custom_models(kept)
    return True


def merged_local_models() -> list[dict]:
    """Merge saved custom models and auto-scanned ~/Models entries, deduplicated by path."""
    by_path: dict[str, dict] = {}
    for item in scan_local_gguf_models():
        entry = dict(item)
        entry.setdefault("source", "scanned")
        by_path[entry["path"]] = entry
    for item in load_custom_models():
        entry = dict(item)
        entry["source"] = "custom"
        by_path[entry["path"]] = entry
    return sorted(by_path.values(), key=lambda m: (m["name"].lower(), m["path"]))


def resolve_model_profile(
    model_name: str | None = None,
    model_path: str | None = None,
    context: int = 1024,
) -> dict:
    """Resolve a built-in preset or compute a dynamic profile for a custom local GGUF."""
    if model_path:
        candidate = Path(model_path).expanduser()
        if candidate.is_file():
            size_bytes = candidate.stat().st_size
            size_mb = max(1, size_bytes // (1024 * 1024))
            return {
                "id": model_name or candidate.stem,
                "filename": candidate.name,
                "size": size_bytes,
                "size_mb": size_mb,
                "min_available_mb": estimate_gguf_ram_mb(size_bytes, context),
                "estimated_ram_mb": estimate_gguf_ram_mb(size_bytes, context),
                "custom": True,
                "path": str(candidate),
            }
    try:
        return model_info(model_name)
    except Exception:
        if model_path:
            name = Path(model_path).name or (model_name or "custom.gguf")
            return {
                "id": model_name or name,
                "filename": name,
                "size": 0,
                "min_available_mb": 2560,
                "custom": True,
                "path": model_path,
            }
        raise


def required_cluster_ram_mb(model_profile: dict, context: int = 1024) -> int:
    if model_profile.get("custom") and model_profile.get("size"):
        return estimate_gguf_ram_mb(int(model_profile["size"]), context)
    base = int(model_profile.get("min_available_mb", 2560))
    return base + max(0, context - 1024) // 4


def _device_compute_weight(device: DeviceInfo) -> float:
    ram = float(device.available_ram_mb or 1024)
    cpu = float(device.cpu_score or (device.cpu_cores or 4) * 10.0)
    bw = float(device.bandwidth_mbps or 320.0)
    # Combine CPU capability, available RAM headroom, and link bandwidth.
    bw_factor = min(1.0, bw / 300.0)
    return max(0.1, cpu * (0.6 + 0.4 * min(2.0, ram / 2048.0)) * (0.7 + 0.3 * bw_factor))


def _evaluate_group(
    devices: list[DeviceInfo], required_ram: int, prompt_tokens: int = 128, gen_tokens: int = 64
) -> ClusterMetrics:
    if not devices:
        return ClusterMetrics(0, 0, False, 0.0, 0.0, 0.0, 0.0, 0.0)

    total_ram = sum(d.available_ram_mb or 0 for d in devices)
    fits = total_ram >= required_ram

    raw_prefill = sum((d.cpu_score or 40.0) * 0.9 for d in devices)
    raw_decode = sum((d.cpu_score or 40.0) * 0.22 for d in devices)

    n = len(devices)
    if n == 1:
        comm_overhead_ms = 0.0
        sync_penalty = 1.0
    else:
        min_bw = min((d.bandwidth_mbps or 320.0) for d in devices)
        # Inter-node activation transfer & synchronization cost grows with (N - 1) hops.
        comm_overhead_ms = (n - 1) * (18.0 * (320.0 / max(20.0, min_bw)))
        # Decode is latency-bound per token across pipeline/tensor hops.
        sync_penalty = 1.0 / (1.0 + (n - 1) * (0.28 * (320.0 / max(40.0, min_bw))))

    prefill_tps = round(raw_prefill * (0.92 if n > 1 else 1.0), 2)
    decode_tps = round(max(0.5, raw_decode * sync_penalty), 2)
    aggregate_tps = round(decode_tps * (1.0 + 0.35 * max(0, n - 1)), 2)
    latency_s = round(
        (prompt_tokens / max(1.0, prefill_tps))
        + (gen_tokens / max(0.5, decode_tps))
        + (gen_tokens * comm_overhead_ms / 1000.0),
        3,
    )

    temps = [d.battery_temp_c for d in devices if d.battery_temp_c is not None]
    avg_temp = sum(temps) / len(temps) if temps else 34.0
    thermal_factor = max(0.3, min(1.0, (48.0 - avg_temp) / 16.0))
    sustained = round(decode_tps * thermal_factor, 2)

    return ClusterMetrics(
        worker_count=n,
        model_capacity_mb=total_ram,
        fits_model=fits,
        single_stream_latency_s=latency_s,
        prefill_tps=prefill_tps,
        decode_tps=decode_tps,
        aggregate_throughput_tps=aggregate_tps,
        sustained_score=sustained,
    )


def schedule_cluster(
    eligible_devices: list[DeviceInfo],
    model_profile: dict,
    context: int = 1024,
    model_name: str = "qwen3-1.7b",
) -> DistributionPlan:
    """Evaluate an arbitrary number of heterogeneous workers and build a distribution plan."""
    req_ram = required_cluster_ram_mb(model_profile, context)
    plan = DistributionPlan(model_name=model_name, context=context, required_ram_mb=req_ram)
    if not eligible_devices:
        plan.metrics = _evaluate_group([], req_ram)
        plan.recommendations.append("No eligible selected devices available to schedule.")
        return plan

    ordered = sorted(eligible_devices, key=_device_compute_weight, reverse=True)
    weights = [_device_compute_weight(d) for d in ordered]
    total_weight = sum(weights)

    metrics = _evaluate_group(ordered, req_ram)
    plan.metrics = metrics

    for dev, w in zip(ordered, weights, strict=True):
        ratio = round(w / total_weight, 4)
        dev_ram = dev.available_ram_mb or 0
        alloc_ram = min(dev_ram, max(MIN_WORKER_RAM_MB, int(round(req_ram * ratio))))
        prefill = round((dev.cpu_score or 40.0) * 0.9, 2)
        decode = round((dev.cpu_score or 40.0) * 0.22, 2)
        plan.allocations.append(
            WorkerAllocation(
                device_id=dev.device_id,
                label=dev.label,
                partition_ratio=ratio,
                allocated_ram_mb=alloc_ram,
                estimated_prefill_tps=prefill,
                estimated_decode_tps=decode,
                bandwidth_mbps=float(dev.bandwidth_mbps or 320.0),
                cpu_score=float(dev.cpu_score or 40.0),
                simulated=dev.simulated,
            )
        )

    if not metrics.fits_model:
        plan.recommendations.append(
            f"Combined cluster RAM ({metrics.model_capacity_mb} MiB) is below "
            f"target ({req_ram} MiB); select additional devices or switch to a smaller model."
        )

    # Marginal benefit analysis: test whether each additional device helps or hurts.
    if len(ordered) > 1:
        baseline = _evaluate_group([ordered[0]], req_ram)
        prefix = [ordered[0]]
        for candidate in ordered[1:]:
            prev_m = _evaluate_group(prefix, req_ram)
            next_m = _evaluate_group(prefix + [candidate], req_ram)
            helps_capacity = (not prev_m.fits_model) and next_m.fits_model
            hurts_decode = next_m.decode_tps < prev_m.decode_tps
            hurts_latency = next_m.single_stream_latency_s > prev_m.single_stream_latency_s * 1.05
            if (hurts_decode or hurts_latency) and not helps_capacity:
                reason = (
                    f"Adding {candidate.label} ({candidate.device_id}) reduces estimated "
                    f"single-stream decode ({prev_m.decode_tps} -> {next_m.decode_tps} tok/s) "
                    f"or increases latency ({prev_m.single_stream_latency_s}s -> "
                    f"{next_m.single_stream_latency_s}s) due to interconnect overhead."
                )
                plan.recommendations.append(f"Recommend excluding {candidate.label}: {reason}")
                plan.excluded_recommendations.append(
                    {
                        "device_id": candidate.device_id,
                        "label": candidate.label,
                        "reason": reason,
                    }
                )
            elif helps_capacity:
                plan.recommendations.append(
                    f"Including {candidate.label} enables {model_name} memory capacity "
                    f"({prev_m.model_capacity_mb} -> {next_m.model_capacity_mb} MiB)."
                )
            prefix.append(candidate)

        if baseline.fits_model and metrics.decode_tps > baseline.decode_tps:
            plan.recommendations.append(
                f"{len(ordered)}-worker cluster improves decode throughput from "
                f"{baseline.decode_tps} to {metrics.decode_tps} tok/s."
            )

    return plan
