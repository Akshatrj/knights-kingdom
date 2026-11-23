"""Write an allowlisted report without reading API keys, raw logs, or prompts."""

import json
import re

from . import recorder, server
from .preflight import collect, command
from .smoke import REPORT, STAGES


def report():
    device = collect()
    state = server.status()
    version = command(["llama-server", "--version"]) or ""
    match = re.search(
        r"(?im)^version:\s*(?:[0-9.]+(?:-dev)?\s*\(build\s+)?"
        r"(\d+)(?:[, ]+(?:commit )?([a-f0-9]{7,40}))?",
        version,
    )
    try:
        smoke = json.loads(REPORT.read_text())
        stages = {
            stage: smoke[stage]["status"]
            for stage in STAGES
            if stage in smoke and smoke[stage].get("status") in ("PASS", "FAIL", "SKIP")
        }
    except (OSError, ValueError, TypeError, AttributeError):
        stages = {}
    rows = recorder.read_events()
    # Include typed errors and timing only, without addresses, paths, identifiers, or text.
    safe_fields = (
        "execution_mode",
        "success",
        "error_type",
        "http_status",
        "latency_s",
        "generated_tokens",
        "generation_tokens_per_second",
    )
    return {
        "device": {
            key: device[key]
            for key in (
                "architecture",
                "android_sdk",
                "total_ram_mb",
                "available_ram_mb",
                "storage_free_mb",
            )
        },
        "tools_available": {name: bool(path) for name, path in device["binaries"].items()},
        "model_files_present": device["models"],
        "llama_build": match[1] if match else None,
        "llama_commit": match[2] if match else None,
        "server_running": state["running"],
        "server_status": recorder.enum(
            state.get("status"), {"starting", "ready", "failed", "stopped"}
        ),
        "last_smoke_stages": stages,
        "recent_requests": [{key: row[key] for key in safe_fields} for row in rows[-10:]],
    }


def main():
    print(json.dumps(report(), indent=2))


if __name__ == "__main__":
    main()
