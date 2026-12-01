"""Verify a phone's model, CPU generation, authenticated API and recorded receipt."""

import argparse
import ipaddress
import os
import shutil
from pathlib import Path

from . import recorder, server
from .client import Client
from .config import Config, EdgeError, atomic_json, get_output_dir, read_key
from .models import import_transferred, manifest, select_for_memory
from .preflight import collect

STAGES = ("Device", "Environment", "Model", "Local inference", "Authenticated API", "Diagnostics")
_DEFAULT_REPORT = Path("output/day1-smoke.json")
REPORT = _DEFAULT_REPORT


def run(profile=None, transfer_dir=None, lan=None, keep_running=False):
    results = {stage: {"status": "SKIP"} for stage in STAGES}
    requested = profile or os.environ.get("LLM_MODEL_ID") or manifest()["default"]
    env = {name: os.environ.get(name) for name in ("LLM_MODEL_ID", "LLM_HOST", "LLM_ALLOW_NETWORK")}
    stage = "Device"
    managed_started = False
    passed = False
    try:
        device = collect()
        keys = (
            "android_release",
            "android_sdk",
            "architecture",
            "total_ram_mb",
            "available_ram_mb",
            "storage_free_mb",
        )
        results[stage]["device"] = {key: device[key] for key in keys}
        if int(device["android_sdk"] or 0) < 24 or device["architecture"] not in (
            "arm64",
            "aarch64",
        ):
            raise EdgeError("Run the smoke test on supported ARM64 Android")
        results[stage]["status"] = "PASS"

        stage = "Environment"
        if not all(shutil.which(name) for name in ("pkg", "llama-cli", "llama-server")):
            raise EdgeError("Run bash scripts/install-termux.sh")
        os.environ["LLM_HOST"] = lan or "127.0.0.1"
        if lan:
            address = ipaddress.IPv4Address(lan)
            lan_ranges = tuple(
                map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
            )
            if not any(address in network for network in lan_ranges):
                raise EdgeError("--lan requires your phone's private Wi-Fi IPv4 address")
            os.environ["LLM_ALLOW_NETWORK"] = "1"
        config = server.settings()
        results[stage]["status"] = "PASS"

        stage = "Model"
        selected, info = select_for_memory(
            requested, device["available_ram_mb"], config["context"], allow_fallback=True
        )
        result = results[stage]
        result.update(requested=requested, selected=selected, fallback=selected != requested)
        result["file"] = import_transferred(info, transfer_dir or Path.home() / "storage/downloads")
        result["sha256"] = info["sha256"]
        result["status"] = "PASS"
        os.environ["LLM_MODEL_ID"] = selected

        stage = "Authenticated API"
        state = server.start()
        managed_started = True
        host = "127.0.0.1" if state["host"] == "0.0.0.0" else state["host"]
        client = Client(Config(f"http://{host}:{state['port']}", read_key()))
        results[stage] = {"status": "PASS", "auth": client.auth_check()}

        stage = "Local inference"
        result = client.chat(
            "What is the capital of India? Answer in one short sentence. /no_think", max_tokens=48
        )
        if not result["answer"].strip() or not result["usage"].get("completion_tokens", 0):
            raise EdgeError("The API returned no generated tokens or text")
        receipt = result["receipt"] or {}
        if receipt.get("execution_mode") != "REAL_DEVICE" or not receipt.get("success"):
            raise EdgeError("No successful phone-origin receipt. Check the managed server.")
        if receipt.get("model_sha256") != info["sha256"]:
            raise EdgeError("Receipt model checksum does not match the verified profile")
        recorder.get_recorder().flush()
        results[stage].update(status="PASS", receipt=receipt)
        print(f"Generated on device: {result['answer'].strip()}", flush=True)
        passed = True
    except EdgeError as error:
        results[stage].update(status="FAIL", diagnostic=str(error))
    except (OSError, ValueError):
        results[stage].update(status="FAIL", diagnostic="Inspect device setup and terminal output")
    finally:
        if managed_started and not (keep_running and passed):
            try:
                server.stop()
            except (EdgeError, OSError):
                results["Authenticated API"].update(status="FAIL", diagnostic="Server stop failed")
        elif managed_started:
            results["Authenticated API"].update(server_left_running=True, port=state["port"])
        for key, value in env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=manifest()["models"])
    parser.add_argument("--import-from", type=Path, help="Defaults to Termux's shared Downloads")
    parser.add_argument(
        "--lan", metavar="PHONE_IPV4", help="Expose authenticated API on trusted Wi-Fi"
    )
    parser.add_argument(
        "--keep-running", action="store_true", help="Leave a successful server running"
    )
    args = parser.parse_args()
    results = run(args.model, args.import_from, args.lan, args.keep_running)
    report_path = get_output_dir() / "day1-smoke.json" if REPORT == _DEFAULT_REPORT else REPORT
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        results["Diagnostics"] = {"status": "PASS", "file": str(report_path)}
        atomic_json(report_path, results)
    except OSError:
        results["Diagnostics"] = {"status": "FAIL", "diagnostic": "Could not save results"}
    for stage, result in results.items():
        print(f"{stage}: {result['status']} {result.get('diagnostic', '')}".rstrip())
    model = results["Model"]
    if model.get("fallback"):
        print(f"Memory fallback: {model['requested']} → {model['selected']}")
    if results["Authenticated API"].get("server_left_running"):
        print("Server is running. Stop with bash scripts/stop-server.sh")
    return int(any(r["status"] == "FAIL" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
