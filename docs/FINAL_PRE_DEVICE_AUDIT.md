# Final pre-device audit · November 23, 2026

## Real inference on the Mac

Used upstream llama.cpp b12648 (commit `44d50873b`) from the
[macOS ARM64 release](https://github.com/ggml-org/llama.cpp/releases/tag/b12648).
The release tarball matched SHA256
`0bd241a5dae70c6c98db113862de1abdccb60aa250cd7623f7eb1614c14b7708`.

Both pinned local GGUFs returned “The capital of India is New Delhi.” through the managed
llama.cpp API using CPU, four threads, context 1024, and zero GPU layers. The recorded
observations are single requests on the Mac.

| Model | Generated tokens | Generation speed | Managed request latency |
|---|---:|---:|---:|
| Qwen3 1.7B Q4_K_M | 9 | 54.25 tokens/s | 0.267 s |
| Qwen2.5 3B Instruct Q4_K_M | 9 | 33.82 tokens/s | 0.424 s |

Missing key, wrong key, and valid key returned 401, 401, and 200 for both models.
A separate private-Mac-IP self-connect also passed 401/401/200 with actual Mac inference.
Auto-Tune completed five requests each at two and four threads on the 1.7B Mac profile.
Four threads won that sample at 59.20 median tokens/s. The dashboard accepted an authenticated
3B request and exposed the same `MAC_LOCAL` receipt in history and both evidence exports.
Results are under local `output/readiness/`. Apple’s memory-pressure estimate is labeled as
such. Phone RAM continues to use Linux `MemAvailable`.

## Offline kit

Local `output/readiness/offline/` holds:

- `com.termux_1022.apk`, [F-Droid Termux](https://f-droid.org/packages/com.termux/)
  0.119.0-beta.3. Verified the JAR signature structure and embedded ARM64 bootstrap.
  Android installation and signature compatibility still need the device.
- `termux-aarch64-packages.tar.gz`, the original signed upstream `InRelease` and ARM64 index,
  plus 29 upstream package archives for Python, Git, llama.cpp and dependencies.
- `junkyard-edge-ai.tar.gz`, source, runbook and license files.
- `termux-package-sha256.txt` and `SHA256SUMS`, package and artifact verification lists.

Linux APT accepted the original release using keys extracted from the staged APK’s ARM64
bootstrap. With the bootstrap package status and networking disabled it resolved and fetched
the 12 packages it specifically needed using only the local cache. All 29 archives match
the signed index’s sizes and SHA256. The signed APT snapshot dates to November 23, 2026.
Package installation and execution were outside this Linux rehearsal and must be tested
in Termux. The package/build sources remain under their upstream licenses. This kit is
for local testing. Model weights and keys are separate.

The Mac has [official Android Platform-Tools](https://developer.android.com/tools/releases/platform-tools)
ADB 37.0.3 under `output/readiness/platform-tools/`. No Android device appeared in the ADB list.
Use the [phone runbook](TOMORROW_REALME_RUNBOOK.md) for exact transfer, startup, LAN and fallback
commands, and the [demo checklist](DEMO_2026-11-29.md) on presentation day.

## Physical checks still open

APK installation and actual Termux package execution, Android storage permission and USB copy,
free RAM, real Realme generation and receipt, Mac-to-phone LAN and ADB forwarding, sustained heat
and background behavior. Rehearsals and numbers in this document describe the Mac environment.

Regression check: 122 Python tests passed. Ruff, Python compile, and Bash syntax checks
passed. ShellCheck was unavailable. Both full-size GGUFs were copied to a private test
directory on the Mac, verified, and discovered on a second run. USB transfer itself is pending.
