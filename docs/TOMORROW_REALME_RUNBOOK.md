# Realme 6 Pro first run

Start with **Qwen3 1.7B Q4_K_M**, CPU only, four threads, context 1024. The phone's Android
version, RAM, package compatibility and performance will be measured on the device.

## Transfer over USB

On the Mac, use the staged bundle and Android platform-tools. Authorize the trusted Mac through
the phone's normal USB debugging prompt. Keep Android package verification and security settings
enabled. If USB debugging is unavailable, use a trusted file transfer to the same Downloads folder.

```bash
cd /Users/abhishekdhull/Documents/ChatGPT/Knights/knights-kingdom
ADB="$PWD/output/readiness/platform-tools/platform-tools/adb"
"$ADB" devices -l
(cd output/readiness/offline && shasum -a 256 -c SHA256SUMS)
"$ADB" push output/readiness/offline/SHA256SUMS /sdcard/Download/
"$ADB" push output/readiness/offline/com.termux_1022.apk /sdcard/Download/
"$ADB" push output/readiness/offline/termux-aarch64-packages.tar.gz /sdcard/Download/
"$ADB" push output/readiness/offline/junkyard-edge-ai.tar.gz /sdcard/Download/
"$ADB" push "$HOME/Models/JunkyardEdgeAI/Qwen_Qwen3-1.7B-Q4_K_M.gguf" /sdcard/Download/
# Optional after the 1.7B baseline succeeds
"$ADB" push "$HOME/Models/JunkyardEdgeAI/Qwen2.5-3B-Instruct-Q4_K_M.gguf" /sdcard/Download/
```

Use the official [F-Droid Termux](https://f-droid.org/packages/com.termux/) distribution.
The offline APK is F-Droid-signed Termux 0.119.0-beta.3 (1022) with an embedded ARM64 bootstrap.
Install it with the normal installer on a fresh phone, or use an already functional compatible
F-Droid Termux. Keep an existing app from another signing source in place and use its trusted
online package path if needed. If device policy blocks the normal install, stop there.
Keep optional Termux:API from the same signing source as Termux.

In Termux, grant storage access via the normal prompt. Use a new project directory if the
one below already contains work. Verify the source archive and package repository before
extracting. Without ADB, copy the four listed artifacts to Downloads through a trusted channel.
The per-package inventory is optional to copy.

```bash
termux-setup-storage
cd ~/storage/downloads
sha256sum -c SHA256SUMS --ignore-missing
mkdir -p ~/junkyard-edge-ai
tar -xzf junkyard-edge-ai.tar.gz -C ~/junkyard-edge-ai
tar -xzf termux-aarch64-packages.tar.gz -C "$HOME"
cd ~/junkyard-edge-ai
bash scripts/install-termux.sh --offline "$HOME/termux-offline"
```

Check that the APK, project archive, and package archive each report OK. Compare the Mac's
checksum file separately if transferring across an untrusted channel. The installer uses the
phone's existing APT trust keys and a temporary local source configuration. The bundle targets
the staged bootstrap. Different Termux package states can need other packages. If offline
verification or resolution fails, use `bash scripts/install-termux.sh` on trusted Wi-Fi.
Keep signature checks enabled. Leave roughly 3 GB free after staging 1.7B to allow the private
copy and package installation. More free space is needed if staging both models.

## One-command validation and startup

```bash
bash scripts/day1-smoke-test.sh --keep-running
```

The command checks ARM64 Android and resources, finds the pinned file under `~/models` or imports
it from shared Downloads, and validates the size, GGUF header and SHA256 before exposing it.
It runs CPU generation, verifies missing and wrong keys return 401 and a valid key returns 200,
then saves the successful `REAL_DEVICE` receipt in `output/day1-smoke.json` and the Flight Recorder
timeline. It reports PASS/FAIL/SKIP for each stage. The server is left on loopback after PASS
when `--keep-running` is present. Otherwise it stops. Use `--import-from DIRECTORY` for a different
staging folder. After verification, you can remove the shared copy to recover its size.

Use `bash scripts/stop-server.sh` before changing bindings or profiles.
Request 3B with `bash scripts/day1-smoke-test.sh --model qwen2.5-3b --keep-running`.
If measured RAM is below the 3B gate, that command selects 1.7B and verifies its GGUF separately.
If RAM is also below the 1.7B gate, the command stops. Integrity and startup failures remain
visible. An explicit `LLM_MODEL` path disables selection of a different file.
Default estimated gates are 2,560 MiB for 1.7B and 3,584 MiB for 3B at context 1024.
If the 3B backend later fails for uncertain reasons, review diagnostics and choose 1.7B manually.

## Mac connection on a trusted LAN, with ADB fallback

After a loopback smoke pass, stop it and start the authenticated LAN test. Replace the placeholder
with the phone's Wi-Fi IPv4 address shown in Android's network details.

```bash
bash scripts/stop-server.sh
bash scripts/day1-smoke-test.sh --lan PHONE_WIFI_IP --keep-running
```

On the Mac, pair the printed phone key privately. The phone key is stored at
`~/.config/junkyard-edge/api-key`. If you display it to yourself for pairing, keep it off
recordings and screenshots. In Mac Terminal use this Bash block and paste the key when asked.
The key stays in a private temporary file and does not enter shell history.

```bash
bash
umask 077
PAIR_DIR=$(mktemp -d)
read -rsp 'Paste phone API key: ' JUNKYARD_PAIR_KEY
printf '\n'
printf '%s\n' "$JUNKYARD_PAIR_KEY" > "$PAIR_DIR/api-key"
unset JUNKYARD_PAIR_KEY
export LLM_KEYFILE="$PAIR_DIR/api-key"
unset LLM_API_KEY
export LLM_BASE_URL=http://PHONE_WIFI_IP:8081
python3 -m edge.client --auth-check
python3 -m edge.client 'What is the capital of India? Answer in one sentence. /no_think'
make dashboard
```

Use LAN only on a trusted network since HTTP carries the bearer key and prompts without TLS.
Keep the dashboard open at [localhost:8090](http://127.0.0.1:8090). Check that the receipt says
`REAL_DEVICE`. Mac-to-Mac LAN authentication was rehearsed. Wi-Fi isolation, Android bind access
and actual Mac-to-phone reachability remain phone checks.

If LAN fails, restart the phone command without `--lan`. On the Mac, stop any demo using
the dashboard port, set the ADB path as in the transfer section, and use the same paired key:

```bash
"$ADB" devices -l
"$ADB" forward --no-rebind tcp:18081 tcp:8081
export LLM_BASE_URL=http://127.0.0.1:18081
python3 -m edge.client --auth-check
make dashboard
# Afterward, stop the dashboard with Ctrl-C, then:
"$ADB" forward --remove tcp:18081
```

For multiple devices add `-s SERIAL` before the adb subcommand. Remove the temporary key file
when finished with `rm -- "$PAIR_DIR/api-key"; rmdir -- "$PAIR_DIR"` and stop the phone server.

## Diagnostics and benchmark

```bash
mkdir -p output
python3 -m edge.diagnostics > output/diagnostics.json
python3 -m edge.recorder --mode REAL_DEVICE --format json > output/real-receipts.json
python3 tools/benchmark.py --context 1024 --threads 4 --trials 1 --device Realme6Pro --output output/realme-benchmark
bash scripts/stop-server.sh
python3 -m edge.autotune --model qwen3-1.7b --trials 1 --report-dir output/auto-tune
```

Share `output/diagnostics.json` for troubleshooting. It includes resource data, tool availability,
smoke stage outcomes and recent typed request errors. It leaves out keys, raw error strings,
addresses, prompts and replies. Use the dashboard Flight Recorder to export JSON or CSV.
If RAM is tight, close ordinary apps and retry with `LLM_THREADS=2 LLM_CTX=512`. If the phone
heats up or terminates the process, stop and let it cool. Skip 4B for the presentation.

See [November 29 demo checklist](DEMO_2026-11-29.md).
