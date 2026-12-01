# Android phone setup

## Check compatibility

The Termux workflow requires an ARM64 Android device running Android 7 or later, USB debugging, and enough free storage and available RAM for the model. Check the memory the phone has available at startup. The amount printed on the box is the total RAM. The packaged Command Center runs on an Apple silicon Mac.

## Connect over USB

1. On the phone, find **Build number** in Settings and tap it seven times to enable **Developer options**. The location varies by Android version and manufacturer.
2. Enable **USB debugging**. Connect the unlocked phone to your computer with a USB data cable, then approve the debugging prompt for your computer.
3. Open **Cluster Command Center** and select **Refresh Devices**. If you have [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) installed, you can also check the connection in Terminal.

```sh
adb devices -l
```

The status should be `device`. If it shows `unauthorized`, look for the approval prompt on the unlocked phone. If the list is empty, try another data cable or USB port. See the [Android USB debugging guide](https://developer.android.com/studio/debug/dev-options) for help finding the settings.

## Prepare Termux

Install [Termux from a supported source](https://github.com/termux/termux-app#installation). Keep Termux and any Termux add-ons from the same source.

On your computer, run these commands from the repository root. Disconnect other phones for this step, or use `adb -s SERIAL` with the intended device's serial number.

```sh
python3 tools/package_phone.py
adb push output/junkyard-edge-ai.tar.gz /sdcard/Download/
```

In Termux, grant storage access when Android prompts you. Use a fresh folder for the archive.

```sh
termux-setup-storage
mkdir ~/junkyard-ai &&
tar -xzf ~/storage/downloads/junkyard-edge-ai.tar.gz -C ~/junkyard-ai &&
cd ~/junkyard-ai &&
bash scripts/install-termux.sh &&
bash scripts/preflight-termux.sh
```

The setup script installs the CPU runtime. The preflight reports the device's architecture, RAM, and free storage.

## Start with a model that fits

In **Cluster Command Center**, refresh devices, select the prepared phone, choose a compatible model, and select **Form / Reconfigure Cluster**. Wait for an active worker before using **Chat Here**. Start with one phone and a smaller profile. Check the memory estimate before increasing the model or context.

For a standalone phone check, run the following from the project folder in Termux. This example uses the smallest managed model included in the manifest. The smoke test verifies the model checksum, checks the runtime, and tries a short local response.

```sh
bash scripts/download-model.sh --model qwen3-1.7b &&
bash scripts/day1-smoke-test.sh --model qwen3-1.7b
```

The standalone smoke test stops its server on completion. Its result is saved to `output/day1-smoke.json`. A successful run records a `REAL_DEVICE` receipt.

## Troubleshoot startup

- **The device is listed but the model will not start.** Run the preflight in Termux again. If the model does not fit, close unused apps or choose a smaller supported model or context and retry.
- **Termux cannot install the runtime.** Check the error and package source, then retry the setup. Package availability depends on the Termux installation.
- **The UI shows a simulation.** Use the actual USB device in Command Center. In Flight Recorder, check for a successful `REAL_DEVICE` receipt.

See [cluster scalability](CLUSTER_SCALABILITY.md) for multi-device setup considerations and the [evidence log](EVIDENCE.md) for the validation record.
