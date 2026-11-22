import argparse
import json
import platform
import shutil
import subprocess
import time
from pathlib import Path

from .models import manifest


def mem_available(text):
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            try:
                return int(line.split()[1]) // 1024
            except (ValueError, IndexError):
                return None
    return None


def command(args):
    try:
        return subprocess.check_output(
            args, text=True, stderr=subprocess.DEVNULL, timeout=3
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def collect(fixture=None, battery=False):
    if fixture:
        raw = json.loads(Path(fixture).read_text())
    else:
        mem = Path("/proc/meminfo")
        raw = {
            "android_release": command(["getprop", "ro.build.version.release"]),
            "android_sdk": command(["getprop", "ro.build.version.sdk"]),
            "architecture": platform.machine(),
            "meminfo": mem.read_text() if mem.exists() else "",
            "storage_free_mb": shutil.disk_usage(Path.home()).free // 1024**2,
            "binaries": {
                n: shutil.which(n)
                for n in (
                    "pkg",
                    "python3",
                    "git",
                    "llama-cli",
                    "llama-server",
                    "termux-battery-status",
                )
            },
            "models": {
                m["filename"]: (Path.home() / "models" / m["filename"]).is_file()
                for m in manifest()["models"].values()
            },
            "battery": None,
        }
        if battery:
            result = command(["termux-battery-status"])
            if result:
                try:
                    raw["battery"] = json.loads(result)
                except ValueError:
                    pass
    available = mem_available(raw.pop("meminfo", ""))
    raw.update(
        available_ram_mb=available,
        source="SIMULATED fixture" if fixture else "device preflight",
        captured_at=time.time(),
    )
    raw["battery_temperature_c"] = (raw.get("battery") or {}).get("temperature")
    warnings = []
    if available is None:
        warnings.append("Available RAM unknown; /proc/meminfo not readable (normal on Mac)")
    elif available < 1536:
        warnings.append(
            "Less than 1536 MiB available: defer inference, close ordinary apps and recheck"
        )
    if raw.get("storage_free_mb", 0) < 1024:
        warnings.append("Low storage: aim for at least 1 GiB free for the 0.6B download")
    try:
        if int(raw.get("android_sdk") or 0) < 24:
            warnings.append(
                "Android SDK unknown or below 24; verify Android 7+ before package setup"
            )
    except ValueError:
        warnings.append("Unrecognized Android SDK")
    if raw.get("architecture") not in ("aarch64", "arm64"):
        warnings.append("Expected ARM64 Termux on Realme; verify CPU ABI before installation")
    raw["warnings"] = warnings
    return raw


def main():
    p = argparse.ArgumentParser(
        description="Read-only preflight; --fixture simulates Android on Mac"
    )
    p.add_argument("--fixture")
    p.add_argument(
        "--battery", action="store_true", help="Optional Termux:API query with 3s timeout"
    )
    args = p.parse_args()
    print(json.dumps(collect(args.fixture, args.battery), indent=2))


if __name__ == "__main__":
    main()
