"""Staged real-device verification. Only sanitized stage outcomes are retained."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import server
from .client import Client
from .config import Config, EdgeError
from .models import model_info, model_path, require_ram, validate
from .preflight import collect

STAGES = ("Device", "Environment", "Model", "Local inference", "Authenticated API", "Diagnostics")


def run():
    results = {stage: {"status": "SKIP"} for stage in STAGES}
    stage = STAGES[0]
    info = model_info("qwen3-1.7b")
    os.environ["LLM_MODEL_ID"] = "qwen3-1.7b"
    os.environ["LLM_HOST"] = "127.0.0.1"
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
        results[stage]["device"] = {k: device[k] for k in keys}
        if int(device["android_sdk"] or 0) < 24 or device["architecture"] not in (
            "arm64",
            "aarch64",
        ):
            raise EdgeError("Run the smoke test on supported ARM64 Android")
        results[stage]["status"] = "PASS"
        stage = STAGES[1]
        if not all(shutil.which(name) for name in ("pkg", "llama-cli", "llama-server")):
            raise EdgeError("Run bash scripts/install-termux.sh")
        results[stage]["status"] = "PASS"
        stage = STAGES[2]
        if not validate(model_path(info), info):
            raise EdgeError("Transfer or download and verify the 1.7B GGUF")
        require_ram(info, device["available_ram_mb"], int(os.environ.get("LLM_CTX", "1024")))
        results[stage]["status"] = "PASS"
        stage = STAGES[3]
        before = time.monotonic()
        proc = subprocess.run(
            [sys.executable, "-m", "edge.local_generate"], timeout=300, check=False
        )
        if proc.returncode:
            raise EdgeError(
                "Local generation failed. Review the terminal and retry with two threads."
            )
        results[stage] = {"status": "PASS", "duration_s": time.monotonic() - before}
        stage = STAGES[4]
        state = server.start()
        try:
            key = Config.env().key
            client = Client(Config(f"http://127.0.0.1:{state['port']}", key))
            auth = client.auth_check()
            result = client.chat("Reply with one short greeting. /no_think")
            if not result["answer"].strip():
                raise EdgeError("The API returned no generated text")
            receipt = result["receipt"] or {}
            if receipt.get("execution_mode") != "REAL_DEVICE":
                raise EdgeError("No phone-origin receipt. Check the managed server and recorder.")
            results[stage] = {"status": "PASS", "auth": auth, "receipt": receipt}
        finally:
            server.stop()
    except EdgeError as error:
        results[stage].update(status="FAIL", diagnostic=str(error))
    except (OSError, ValueError, subprocess.SubprocessError):
        results[stage].update(status="FAIL", diagnostic="Inspect device setup and terminal output")
    return results


def main():
    results = run()
    dest = Path("output/day1-smoke.json")
    try:
        dest.parent.mkdir(exist_ok=True)
        results["Diagnostics"] = {"status": "PASS", "file": str(dest)}
        dest.write_text(json.dumps(results, indent=2) + "\n")
    except OSError:
        results["Diagnostics"] = {"status": "FAIL", "diagnostic": "Could not save results"}
    for stage, result in results.items():
        print(f"{stage}: {result['status']} {result.get('diagnostic', '')}".rstrip())
    sys.exit(any(r["status"] == "FAIL" for r in results.values()))


if __name__ == "__main__":
    main()
