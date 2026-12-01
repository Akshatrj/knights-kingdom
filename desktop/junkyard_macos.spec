# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Junkyard Command Center (macOS Apple Silicon arm64)."""

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "dashboard"), "dashboard"),
    (str(ROOT / "scripts"), "scripts"),
    (str(ROOT / "tools"), "tools"),
    (str(ROOT / "models" / "manifest.json"), "models"),
    (str(ROOT / "output" / "junkyard-edge-ai.tar.gz"), "resources"),
]

binaries = []
adb_bin = ROOT / "desktop" / "bin" / "adb"
if adb_bin.is_file():
    binaries.append((str(adb_bin), "bin"))

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["edge.adb_util", "edge.router", "edge.provisioner", "edge.cluster"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Junkyard Command Center",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    target_arch="arm64",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Junkyard Command Center",
)

app = BUNDLE(
    coll,
    name="Junkyard Command Center.app",
    icon=str(ROOT / "dashboard" / "logo.icns"),
    bundle_identifier="com.junkyard.edge.commandcenter",
)
