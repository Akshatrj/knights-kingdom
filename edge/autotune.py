"""Compare CPU thread counts using the managed server and the existing benchmark."""

import argparse
import json
import os
import platform
import statistics
from pathlib import Path

from . import benchmark, recorder, server
from .client import Client
from .config import Config, EdgeError, atomic_json
from .models import manifest, required_ram
from .preflight import collect


def result_path():
    return recorder.log_path().with_name("auto-tune.json")


def recommendations(device):
    available = device["available_ram_mb"]
    return [
        {
            "profile": name,
            "context": info["recommended_context"],
            "required_ram_mb": required_ram(info, info["recommended_context"]),
            "fits_estimate": None
            if available is None
            else (available >= required_ram(info, info["recommended_context"])),
            "experimental": name == "qwen3-4b",
        }
        for name, info in manifest()["models"].items()
    ]


def rank(rows):
    candidates = []
    for result in rows:
        samples = result["requests"]
        speeds = [r["tokens_per_second"] for r in samples if r["tokens_per_second"]]
        if samples and all(r["success"] for r in samples) and len(speeds) == len(samples):
            candidates.append(
                {
                    "threads": result["threads"],
                    "median_tokens_per_second": statistics.median(speeds),
                    "median_latency_s": statistics.median(r["latency_s"] for r in samples),
                }
            )
    return min(
        candidates,
        key=lambda c: (-c["median_tokens_per_second"], c["median_latency_s"], c["threads"]),
        default=None,
    )


def run(device, profile, trials, fixture, mac_local=False):
    candidates = recommendations(device)
    selected = next((item for item in candidates if item["profile"] == profile), None)
    if selected is None:
        raise EdgeError("Unknown model profile")
    context = int(os.environ.get("LLM_CTX", selected["context"]))
    if not 256 <= context <= 8192:
        raise EdgeError("LLM_CTX must be 256–8192")
    output = {
        "mode": "SIMULATED" if fixture else "UNVERIFIED",
        "hardware": {
            k: device[k]
            for k in (
                "architecture",
                "android_release",
                "available_ram_mb",
                "total_ram_mb",
                "cpu_count",
            )
        },
        "model": profile,
        "context": context,
        "recommendations": candidates,
        "comparisons": [],
        "best": None,
    }
    if fixture:
        return output  # Fixtures test recommendations without inventing speed or latency.
    if not device["android_sdk"] and not (mac_local and platform.system() == "Darwin"):
        raise EdgeError("Use ARM64 Android, --mac-local on Mac, or --fixture for simulation")
    if device["architecture"] not in ("aarch64", "arm64"):
        raise EdgeError("Use an ARM64 device or --fixture")

    if server.status()["running"]:
        raise EdgeError("Stop the existing managed server before tuning")
    old = {k: os.environ.get(k) for k in ("LLM_MODEL_ID", "LLM_CTX", "LLM_THREADS", "LLM_HOST")}
    try:
        for threads in (2, 4):
            os.environ.update(
                LLM_MODEL_ID=profile,
                LLM_CTX=str(context),
                LLM_THREADS=str(threads),
                LLM_HOST="127.0.0.1",
            )
            state = server.start()
            try:
                client = Client(Config.env())
                client.config.base = f"http://127.0.0.1:{state['port']}"
                rows = benchmark.run(
                    client,
                    context=context,
                    threads=threads,
                    trials=trials,
                    device="Mac" if mac_local else "Termux",
                )
            finally:
                server.stop()
            output["comparisons"].append({"threads": threads, "requests": rows})
            if any(not row["success"] for row in rows):
                break
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    modes = {
        row.get("execution_mode") for result in output["comparisons"] for row in result["requests"]
    }
    if modes in ({"REAL_DEVICE"}, {"MAC_LOCAL"}):
        output["mode"] = next(iter(modes))
        if len(output["comparisons"]) == 2:
            output["best"] = rank(output["comparisons"])
    elif modes == {"SIMULATED"}:
        output["mode"] = "SIMULATED"
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture")
    parser.add_argument("--mac-local", action="store_true", help="Measure the local Mac CPU")
    parser.add_argument("--model", default=manifest()["default"])
    parser.add_argument("--trials", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report-dir", type=Path, help="Optional CSV/JSON/Markdown comparison")
    args = parser.parse_args()
    try:
        output = run(collect(args.fixture), args.model, args.trials, args.fixture, args.mac_local)
        path = args.output or result_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(path, output)
        requests = [row for result in output["comparisons"] for row in result["requests"]]
        if args.report_dir and requests:
            benchmark.report(requests, args.report_dir)
        print(json.dumps({k: v for k, v in output.items() if k != "comparisons"}, indent=2))
    except (EdgeError, OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
