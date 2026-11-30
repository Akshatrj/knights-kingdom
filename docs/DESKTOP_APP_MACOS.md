# Junkyard Edge AI — macOS Apple Silicon Desktop App

## Running Locally from Source

Install the isolated desktop dependencies in your virtual environment (core `edge/` remains stdlib-only):

```sh
.venv/bin/python -m pip install -r requirements-desktop.txt
.venv/bin/python desktop/launcher.py
```

Headless smoke check (no GUI window):

```sh
.venv/bin/python desktop/launcher.py --headless-smoke
```

## Building `.app` and `.dmg` on MacBook Air (Apple Silicon `arm64`)

1. Ensure `adb` is installed (`brew install android-platform-tools`).
2. Run the build script:

```sh
bash scripts/build-macos-app.sh --dmg
```

Outputs:
- `dist/Junkyard Command Center.app` (ad-hoc signed `arm64` bundle with bundled `bin/adb`)
- `dist/Junkyard-Command-Center-arm64.dmg`

## Connecting Multiple Android Phones

- For **2 or more Android phones**, use a **powered USB-C hub** so USB bus power remains stable during model pushes (`adb push`) and sustained inference.
- Keep USB debugging authorized on each phone and use `Refresh Devices` in the Cluster Command Center.

## Gatekeeper Note for Unsigned Web Downloads

Because the `.app` is ad-hoc signed rather than Apple-notarized, macOS Gatekeeper may quarantine downloaded copies. Clear the quarantine attribute before launching:

```sh
xattr -dr com.apple.quarantine "/Applications/Junkyard Command Center.app"
```
