import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from .models import manifest, model_info, model_path


def mem_available(text):
    for line in text.splitlines():
        if line.startswith("MemAvailable:"):
            try:
                return int(line.split()[1]) // 1024
            except (ValueError, IndexError):
                return None
    return None


def mem_total(text):
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            try:
                return int(line.split()[1]) // 1024
            except (ValueError, IndexError):
                break
    return None


def command(args):
    try:
        return subprocess.check_output(
            args, text=True, stderr=subprocess.DEVNULL, timeout=3
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def mac_memory():
    # This is Apple's pressure-based estimate, not Linux MemAvailable.
    total = command(["sysctl", "-n", "hw.memsize"])
    pressure = command(["memory_pressure", "-Q"])
    match = re.search(r"System-wide memory free percentage: ([0-9]+)%", pressure or "")
    total_mb = int(total) // 1024**2 if total and total.isdecimal() else None
    available = total_mb * int(match[1]) // 100 if total_mb is not None and match else None
    return available, total_mb


def available_ram():
    if platform.system() == "Darwin":
        return mac_memory()[0]
    try:
        return mem_available(Path("/proc/meminfo").read_text())
    except OSError:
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
            "cpu_count": os.cpu_count(),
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
                m["filename"]: model_path(m).is_file() for m in manifest()["models"].values()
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
    meminfo = raw.pop("meminfo", "")
    raw.setdefault("cpu_count", None)
    available, total = mem_available(meminfo), mem_total(meminfo)
    source = "SIMULATED fixture" if fixture else "device preflight"
    if not fixture and platform.system() == "Darwin":
        available, total = mac_memory()
        source = "Mac memory_pressure estimate"

    raw.update(
        available_ram_mb=available,
        total_ram_mb=total,
        source=source,
        captured_at=time.time(),
    )
    raw["battery_temperature_c"] = (raw.get("battery") or {}).get("temperature")
    warnings = []
    if available is None:
        warnings.append("Available RAM unknown; check preflight support on this OS")
    elif available < model_info()["min_available_mb"]:
        warnings.append("Below the 1.7B planning threshold: close ordinary apps and recheck")
    if raw.get("storage_free_mb", 0) < 1536:
        warnings.append("Low storage: aim for at least 1.5 GiB free for the 1.7B download")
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
