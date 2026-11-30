"""Dynamic, heterogeneous N-device cluster scheduler and compatibility evaluator."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .discovery import DeviceInfo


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


def required_cluster_ram_mb(model_profile: dict, context: int = 1024) -> int:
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
