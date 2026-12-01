import argparse
import csv
import json
import math
import os
import time
from pathlib import Path

from .adb_util import get_resource_root
from .client import Client
from .config import Config, EdgeError, get_output_dir


def telemetry(path=None):
    """Explicit snapshot only: never confuse the Mac's resources with the phone's."""
    path = path or os.environ.get("EDGE_TELEMETRY_FILE")
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text())
        return {
            k: data.get(k)
            for k in ("available_ram_mb", "battery_temperature_c", "captured_at", "source")
        }
    except (OSError, ValueError):
        raise EdgeError(
            "Cannot read telemetry snapshot; rerun phone preflight "
            "and configure EDGE_TELEMETRY_FILE"
        ) from None


def nonnegative(value):
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    ):
        return value
    return None


def run(
    client,
    *,
    context,
    threads,
    trials=1,
    max_tokens=64,
    seed=42,
    device="unverified",
    snapshot=None,
):
    prompts = json.loads((get_resource_root() / "tools/prompts.json").read_text())
    rows = []
    for trial in range(1, trials + 1):
        for prompt in prompts:
            row = {
                "case": prompt["id"],
                "trial": trial,
                "device_label": device,
                "context_size_declared": context,
                "threads_declared": threads,
                "max_tokens": max_tokens,
                "seed": seed,
                "temperature": 0,
                "model": None,
                "prompt_tokens": None,
                "generated_tokens": None,
                "ttft_s": None,
                "generation_s": None,
                "latency_s": None,
                "tokens_per_second": None,
                "success": False,
                "error": None,
                "simulated": None,
                "execution_mode": None,
                "request_id": None,
                "ram_before_mb": None,
                "ram_after_mb": None,
                "available_ram_mb": None,
                "battery_temperature_c": None,
                "telemetry_source": None,
                "telemetry_captured_at": None,
                "captured_at": time.time(),
            }
            before = time.perf_counter()
            try:
                result = client.chat(prompt["prompt"], max_tokens=max_tokens, seed=seed)
                usage, timings = result["usage"], result["timings"]
                row.update(
                    model=result["model"],
                    success=True,
                    latency_s=result["latency_s"],
                    simulated=result["simulated"],
                    prompt_tokens=nonnegative(usage.get("prompt_tokens", timings.get("prompt_n"))),
                    generated_tokens=nonnegative(
                        usage.get("completion_tokens", timings.get("predicted_n"))
                    ),
                    tokens_per_second=nonnegative(timings.get("predicted_per_second")),
                )
                ms = nonnegative(timings.get("predicted_ms"))
                row["generation_s"] = ms / 1000 if ms is not None else None
                receipt = result.get("receipt") or {}
                row.update(
                    {
                        k: receipt.get(k)
                        for k in (
                            "execution_mode",
                            "request_id",
                            "ram_before_mb",
                            "ram_after_mb",
                            "battery_temperature_c",
                        )
                    }
                )
                t = telemetry(snapshot)
                row.update(
                    available_ram_mb=t.get("available_ram_mb"),
                    battery_temperature_c=(
                        row["battery_temperature_c"]
                        if row["battery_temperature_c"] is not None
                        else t.get("battery_temperature_c")
                    ),
                    telemetry_source=t.get("source"),
                    telemetry_captured_at=t.get("captured_at"),
                )
            except EdgeError as e:
                receipt = getattr(e, "edge_receipt", None) or {}
                row.update({k: receipt.get(k) for k in ("execution_mode", "request_id")})
                row.update(success=False, error=str(e), latency_s=time.perf_counter() - before)
            rows.append(row)
    return rows


def report(rows, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    with (directory / "results.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    simulated = any(r["simulated"] or "simulat" in r["device_label"].lower() for r in rows)
    text = [
        "# SIMULATED / MOCKED benchmark"
        if simulated
        else "# Benchmark (operator device label; verify hardware evidence)",
        "",
        f"Successful requests: {sum(r['success'] for r in rows)}/{len(rows)}.",
        "",
        "Context and threads are declared by the operator, not remotely verified. "
        "TTFT is unavailable in non-streaming mode. Missing timing values remain null. "
        "RAM and battery temperature are optional timestamped snapshots, not live CPU temperature. "
        "Prompts/responses and API keys are not stored in results.",
        "",
        "| Case | Trial | Model | Mode | Threads | Context | Success | Latency (s) | tok/s |",
        "|---|---:|---|---|---:|---:|---|---:|---:|",
    ]
    for r in rows:
        model = str(r["model"] or "unknown").replace("|", " ").replace("\n", " ")
        text.append(
            f"| {r['case']} | {r['trial']} | {model} | "
            f"{r['execution_mode'] or 'UNVERIFIED'} | {r['threads_declared']} | "
            f"{r['context_size_declared']} | {r['success']} | "
            f"{r['latency_s']:.3f} | "
            f"{r['tokens_per_second'] if r['tokens_per_second'] is not None else 'unavailable'} |"
        )
    (directory / "SUMMARY.md").write_text("\n".join(text) + "\n")


def main():
    p = argparse.ArgumentParser(description="Repeatable benchmark; no prompt or response logging")
    p.add_argument("--context", required=True, type=int)
    p.add_argument("--threads", required=True, type=int)
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--max-tokens", type=int, default=64)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--device", required=True, help="e.g. SIMULATED-Mac or Realme6Pro-Android11")
    p.add_argument("--telemetry")
    p.add_argument("--output", default=None)
    args = p.parse_args()
    output_dir = args.output or str(get_output_dir() / "benchmark")
    if not (
        args.context >= 256
        and 1 <= args.threads <= 8
        and 1 <= args.trials <= 100
        and 1 <= args.max_tokens <= 1024
    ):
        p.error("Invalid context, threads, trials or max tokens")
    try:
        rows = run(
            Client(Config.env()),
            context=args.context,
            threads=args.threads,
            trials=args.trials,
            max_tokens=args.max_tokens,
            seed=args.seed,
            device=args.device,
            snapshot=args.telemetry,
        )
        report(rows, output_dir)
        print(
            f"Results: {output_dir}; "
            f"{sum(r['success'] for r in rows)}/{len(rows)} requests succeeded"
        )
        if not all(r["success"] for r in rows):
            p.exit(1, "Some benchmark requests failed; see results.json\n")
    except EdgeError as e:
        p.exit(1, f"error: {e}\n")


if __name__ == "__main__":
    main()
