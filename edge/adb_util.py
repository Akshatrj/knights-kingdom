"""Shared resource root and ADB binary resolution for source and frozen macOS .app runs."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .config import ROOT


def get_resource_root() -> Path:
    """Return the root directory containing dashboard/, scripts/, tools/, and models/."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent.parent / "Resources"
    return ROOT


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def resolve_adb_binary() -> str | None:
    """Resolve adb in priority order: env -> frozen bundle -> repo desktop/bin/adb -> PATH."""
    env_path = os.environ.get("JUNKYARD_ADB_PATH")
    if env_path:
        candidate = Path(env_path).expanduser()
        if _is_executable_file(candidate):
            return str(candidate)

    if getattr(sys, "frozen", False):
        bundle_root = get_resource_root()
        candidates = (
            bundle_root / "bin" / "adb",
            Path(sys.executable).resolve().parent / "bin" / "adb",
        )
        for rel in candidates:
            if _is_executable_file(rel):
                return str(rel)

    repo_adb = ROOT / "desktop" / "bin" / "adb"
    if _is_executable_file(repo_adb):
        return str(repo_adb)

    return shutil.which("adb")
