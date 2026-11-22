# Phone-day quick runbook — Realme 6 Pro

**Acceptance goal:** generate real local text, then an authenticated request. Phone Android,
RAM, thermal behavior and performance are not yet verified. Stay on 0.6B CPU first.

## Install first

Check Settings → About device → Android version (Android 7+ / SDK 24+ required).
Install **Termux only** from [F-Droid](https://f-droid.org/packages/com.termux/) (preferred),
or [official Termux GitHub releases](https://github.com/termux/termux-app/releases).
Use the normal Android installation approval; **keep Play Protect and package verification on**.
If blocked, stop and report the exact error rather than bypass safeguards.
Do not mix signing sources. Optional later: [Termux:API from F-Droid](https://f-droid.org/packages/com.termux.api/)
with F-Droid Termux, or the matching official GitHub source with GitHub Termux. It is not needed
for inference. No Termux:Boot, SSH, GPU package, RAG, root or system-app removal.

## First 10 commands in Termux

Connect trusted Wi-Fi, open Termux, keep it visible. Each line below is one command.
The GitHub repository is private: authenticate the HTTPS clone with your GitHub username and
a read-authorized token at the hidden password prompt; never embed a token in the URL.
If the directory already exists, inspect it instead of overwriting it.

```sh
getprop ro.build.version.release
uname -m
pkg update -y
pkg install -y git python
git clone https://github.com/Akshatrj/knights-kingdom.git ~/junkyard-edge-ai
cd ~/junkyard-edge-ai
bash scripts/preflight-termux.sh
bash scripts/install-termux.sh
bash scripts/download-model.sh
bash scripts/local-generate.sh
```

Expected: Android version and `aarch64`; preflight JSON with SDK >=24, ideally >=1536 MiB
available RAM and >=1 GiB free storage; minimal package setup and private key confirmation;
verified SHA256 download (~484 MB); **actual generated greeting on the Realme**. No exact
latency or output text is promised. If 4 threads is problematic, rerun the last command with
`LLM_THREADS=2 bash scripts/local-generate.sh`. SDK is also available with
`getprop ro.build.version.sdk`; free resources: `cat /proc/meminfo` and `df -h "$HOME"`.

**Clone fallback without phone GitHub credentials:** on Mac run `python3 tools/package_phone.py`,
then `adb push output/junkyard-edge-ai.tar.gz /sdcard/Download/` after authorizing only your Mac
for USB debugging. In Termux run `termux-setup-storage` and approve normal file access, then
`mkdir -p ~/junkyard-edge-ai` and
`tar -xzf ~/storage/downloads/junkyard-edge-ai.tar.gz -C ~/junkyard-edge-ai`.
Continue from `cd ~/junkyard-edge-ai`. Never overwrite an existing project unintentionally.

## Start, verify, benchmark, stop (phone)

```sh
bash scripts/start-server.sh
python3 -m edge.client --health
python3 -m edge.client --models
python3 -m edge.client --auth-check
python3 -m edge.client 'What is 2 plus 2? Answer briefly. /no_think'
bash scripts/status-server.sh
mkdir -p output
bash scripts/preflight-termux.sh > output/phone-preflight.json
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device Realme6Pro --telemetry output/phone-preflight.json --output output/first-real
bash scripts/stop-server.sh
```

Expected: status `ready`, host `127.0.0.1`, context 1024, threads 4; auth check reports
missing/wrong key 401 and valid key 200; 15 benchmark requests across 5 prompts, CSV/JSON/Markdown.
Startup includes one-token authenticated inference probes and can take time. The client reads
`~/.config/junkyard-edge/api-key` (mode 600); do not print or screenshot it. If using 2 threads,
start with `LLM_THREADS=2` and pass `--threads 2` to the benchmark. Keep these values consistent.
Snapshot RAM/temperature are timestamped, not a continuous memory trace. TTFT stays null because
this benchmark uses non-streaming responses. Optional battery: install the matching Termux:API
app, `pkg install termux-api`, then `bash scripts/preflight-termux.sh --battery`.

## Mac client over USB (preferred)

Enable developer USB debugging only to your trusted Mac, authorize it on-screen, connect a data
cable. Mac must have official Android platform-tools (`adb`) available; it is not installed by
this project. Run `adb devices`, then `adb forward tcp:8081 tcp:8081` (repeat after reconnect).
For multiple devices use `adb -s SERIAL forward tcp:8081 tcp:8081`.

Transfer the phone API key as a file rather than displaying it. One optional USB-only route:
phone `termux-setup-storage`, then `cp ~/.config/junkyard-edge/api-key ~/storage/downloads/junkyard-pairing-key`;
Mac `mkdir -p ~/.config/junkyard-edge` then
`adb pull /sdcard/Download/junkyard-pairing-key ~/.config/junkyard-edge/realme-key`;
Mac `chmod 600 ~/.config/junkyard-edge/realme-key` and
`adb shell rm /sdcard/Download/junkyard-pairing-key`.
**Downloads is shared storage: use this transient copy only during trusted USB pairing, remove it
immediately, and never send it to anyone.** The original phone key stays private. This is optional;
a trusted private file-transfer route is also valid. No key is included in the source archive.

Stop any Mac mock on port 8081 before forwarding. Start the real phone server, then on Mac:

```sh
cd /Users/abhishekdhull/Documents/ChatGPT/Knights/knights-kingdom
export LLM_KEYFILE="$HOME/.config/junkyard-edge/realme-key"
export LLM_HOST=127.0.0.1
python3 -m edge.client --auth-check
python3 -m edge.client 'Say hello from the phone. /no_think'
make dashboard
```

Open `http://127.0.0.1:8090`. A live endpoint label alone does not prove Realme inference:
retain the phone version, model/status and local generation evidence. Copy the phone's
preflight JSON to Mac and set `EDGE_TELEMETRY_FILE` before launching the dashboard if desired.

## Same-Wi-Fi alternative

Use a trusted LAN. On phone stop the server, then explicitly opt in:
`LLM_HOST=0.0.0.0 LLM_ALLOW_NETWORK=1 bash scripts/start-server.sh`.
Find phone Wi-Fi IP in Android's Wi-Fi network details. On Mac set `LLM_HOST` to that IP,
retain the paired key and repeat `--auth-check`. Plain Wi-Fi HTTP does not encrypt prompts or
keys; prefer USB or private Tailscale. Never forward router ports. Return to localhost after use.

## Failure branches and evidence to send

| Symptom | Safe next step |
|---|---|
| Missing package / apt 404 | `pkg update`; `pkg search llama`; save `pkg show llama-cpp`; retry installer; do not install arbitrary desktop binaries |
| Unsupported flag | Save `llama-server --version` and `llama-server --help`; update trusted `llama-cpp`; script fails closed rather than dropping auth/CPU controls |
| OOM / signal 9 / unexplained exit | Stop, preflight again, close normal apps, retry 0.6B / 2 threads / 1024; do not try 1.7B or count zram as free RAM |
| Permission error | Work under Termux home; run entry points with `bash`; key mode must be 600; do not use root or `chmod 777` |
| Low storage | Check `df -h`; remove only known disposable files; rerun partial download; never remove system apps |
| Slow inference | Keep prompt short, max tokens 64, try 2 vs 4 threads; do not assume GPU support |
| Excessive heat | Stop inference, let phone cool in ventilation, inspect battery condition; no thermal-limit bypass; battery sensor is not CPU temperature |
| Android kills background process | Keep Termux visible, record screen/idle state and exit; restart manually; do not disable OS safeguards or install boot persistence |
| Wi-Fi fails | Check same network/IP, client isolation, explicit bind opt-in, and server health locally; use USB fallback |
| HTTP 401 | Verify the paired file matches phone key, chmod 600 and LLM_KEYFILE; remove stale LLM_API_KEY overrides; never paste keys in chat |
| Port busy | Stop mock/old server; inspect status; choose the same alternate LLM_PORT on both devices if needed |
| Bad download | Integrity failure never installs a model; full corrupt .part is removed, interrupted partial retained; rerun; move an existing corrupt final file aside explicitly |

Capture: `bash scripts/preflight-termux.sh > output/preflight.json`,
`bash scripts/status-server.sh > output/status.json`, `llama-server --version`,
`llama-server --help`, and `pkg show llama-cpp`. Send those, the exact failed command,
exit/error text, model name and benchmark CSV/JSON. Redact local addresses if desired.
**Never send API keys, GitHub tokens or private prompts.** Raw llama logs are discarded by
default; if deeper logs are needed, reproduce with the public greeting only and review before sharing.
