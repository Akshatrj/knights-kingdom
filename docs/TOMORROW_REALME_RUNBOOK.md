# Realme 6 Pro first run

Start with **Qwen3 1.7B Q4_K_M on CPU**, four threads, context 1024 and a loopback server.
The phone's installed Android version, RAM and thermal limits still need measurement.

Install [Termux from F-Droid](https://f-droid.org/packages/com.termux/) using Android’s
normal installer. Android 7+ and an ARM64 Termux userland are required for this project.
Keep Play Protect and package verification enabled. For battery telemetry, install the
[F-Droid Termux:API app](https://f-droid.org/packages/com.termux.api/) and run
`pkg install termux-api`. Match the signing source of Termux and its plugin.

## USB transfer from the Mac

Use a trusted USB data cable and [Android platform-tools](https://developer.android.com/tools/releases/platform-tools).
Authorize only this Mac. Wait until Mac-side model verification succeeds before copying a file.
Confirm available storage first. If staging both models in Downloads and copying both into
Termux, leave at least 6.5 GB free or transfer and remove each staged file individually.

```bash
cd /Users/abhishekdhull/Documents/ChatGPT/Knights/knights-kingdom
python3 tools/package_phone.py
shasum -a 256 output/junkyard-edge-ai.tar.gz
adb devices
adb push output/junkyard-edge-ai.tar.gz /sdcard/Download/
adb push "$HOME/Models/JunkyardEdgeAI/Qwen_Qwen3-1.7B-Q4_K_M.gguf" /sdcard/Download/
# Optional 3B, after getting the baseline to work
adb push "$HOME/Models/JunkyardEdgeAI/Qwen2.5-3B-Instruct-Q4_K_M.gguf" /sdcard/Download/
```

No GitHub credentials, API keys or model weights are included in the source archive.
On first run, use these ten Termux commands. If the project directory already exists, choose a
new path before extracting.

```bash
getprop ro.build.version.release
uname -m
termux-setup-storage
sha256sum ~/storage/downloads/junkyard-edge-ai.tar.gz
mkdir -p ~/junkyard-edge-ai ~/models
tar -xzf ~/storage/downloads/junkyard-edge-ai.tar.gz -C ~/junkyard-edge-ai
cd ~/junkyard-edge-ai
bash scripts/install-termux.sh
cp ~/storage/downloads/Qwen_Qwen3-1.7B-Q4_K_M.gguf ~/models/
bash scripts/download-model.sh --model qwen3-1.7b --verify
```

After the fourth command, compare the archive SHA256 to the Mac. Stop on a mismatch.
The final command checks exact size, GGUF magic and SHA256 without downloading.
The scripts use `~/models` by default. Override the directory with `EDGE_MODEL_DIR` if needed.
Once verified, remove the staged copy from Downloads to recover storage.

### Private GitHub alternative

Authenticated HTTPS listed the branch refs on the Mac. A credential-free probe failed at the
username prompt, as expected for a private repository. Termux can use HTTPS Git with a
compatible Git package, internet access and a collaborator credential that grants read access to
this repository. A physical Termux clone has not been tested. Never paste a token into the URL
or configure a plaintext credential helper. If the token cannot read a collaborator-owned repo,
use USB. [GitHub clone troubleshooting](https://docs.github.com/en/repositories/creating-and-managing-repositories/troubleshooting-cloning-errors).

```bash
pkg install git
git -c credential.helper= clone https://github.com/Akshatrj/knights-kingdom.git ~/junkyard-edge-ai
```

## Smoke test and first real receipt

```bash
bash scripts/preflight-termux.sh --battery
bash scripts/day1-smoke-test.sh
python3 -m edge.recorder --mode REAL_DEVICE --format json > output/real-receipts.json
```

Preflight reports Android/SDK, architecture, storage and memory. The smoke test verifies the
1.7B file, checks RAM, runs a local greeting, starts the server, checks missing/wrong/valid
authentication and submits an authenticated generation. It then stops its server and saves
PASS/FAIL/SKIP results in `output/day1-smoke.json`. Its API stage includes the request ID and
phone-origin receipt. The receipt describes what local software observed. Independent hardware
attestation is outside its scope. A missing battery or timing field stays null.

To send a request from the Mac, start the server again on the phone with
`bash scripts/start-server.sh` and run `adb forward tcp:8081 tcp:8081` from the Mac.
Use the Realme API key as `LLM_KEYFILE` pointing to a mode-600 file on the Mac.
Transfer it via a private trusted channel. Avoid placing the key in shared Downloads.
Stop any Mac mock on port 8081 first. Run `make dashboard` and open
[Edge Flight Recorder](http://127.0.0.1:8090/#flight-recorder). Send a request and choose
JSON or CSV under **Export Evidence**. The Mac dashboard sees receipts for requests made from
that Mac. To view all runs recorded on the phone, export there using the command above, or use
the phone’s local dashboard.

## Benchmark and next profiles

```bash
bash scripts/start-server.sh
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device Realme6Pro --output output/realme-17b-t4
bash scripts/stop-server.sh
python3 -m edge.autotune --model qwen3-1.7b --report-dir output/auto-tune
```

Auto-Tune runs the same prompts at two and four threads and ranks successful configurations by
median backend tokens/s. It exits without taking over a running managed server. View
[Edge Auto-Tune](http://127.0.0.1:8090/#auto-tune) in a dashboard on the phone, or transfer
the phone's `~/.local/state/junkyard-edge/auto-tune.json` to the matching Mac directory.
Exported timing is based on available backend fields. TTFT is blank for non-streaming tests.

After successful 1.7B trials, optionally copy the staged 3B file into `~/models` and run:

```bash
cp ~/storage/downloads/Qwen2.5-3B-Instruct-Q4_K_M.gguf ~/models/
bash scripts/download-model.sh --model qwen2.5-3b --verify
bash scripts/preflight-termux.sh
LLM_MODEL_ID=qwen2.5-3b bash scripts/start-server.sh
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device Realme6Pro --output output/realme-3b-t4
bash scripts/stop-server.sh
```

The initial estimates are 2560 MiB available for 1.7B, 3584 MiB for 3B and 4608 MiB for 4B.
Increase the margin with `EDGE_EXTRA_RAM_MIB`, and recheck RAM before each load.
`LLM_CTX=512`, `1024` or `2048` is supported. The 4B experiment requires stable smaller runs,
adequate RAM after ordinary apps are closed, thermal headroom, and a verified model.
Start with `LLM_MODEL_ID=qwen3-4b LLM_CTX=512 LLM_THREADS=2 bash scripts/start-server.sh`.
A failed load ends the experiment. Return to the 1.7B default.

## If something fails

| Symptom | Action |
|---|---|
| Missing or stale package | Run `pkg update` and `pkg search llama`. Save the package error. |
| Unsupported flag | Save `llama-server --version`, `llama-server --help` and `llama-cli --help`. |
| Low RAM or signal 9 | Stop, run preflight again, close ordinary apps, retry at two threads and context 512. |
| Low storage or bad checksum | Remove verified staging copies. Re-transfer the exact pinned file and verify again. |
| Authentication failure | Check the key file and mode 600. The key belongs to the server you are calling. |
| Port in use | Stop the Mac mock or old managed server. Set a matching `LLM_PORT` if needed. |
| Background termination or heat | Keep Termux visible, stop inference and let the phone cool. |

Send the failed command, sanitized error, preflight, versions, `output/day1-smoke.json`
and a receipt if available. Keep credentials and personal prompts private.
