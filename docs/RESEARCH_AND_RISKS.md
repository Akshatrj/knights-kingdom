# Research, risks and decisions

Research began November 22, 2026 (India time); session continued after midnight.
Hardware is the user's stated Realme 6 Pro, 6 GB RAM / 128 GB storage. Its actual installed
Android release, ABI, battery condition and free RAM are **unknown until phone day**.

## Sources inspected

- [Chosen upstream](https://github.com/ankamteja/android-llm-server/tree/2a858ab4c02300091cdb92a6fd6b0e39bafa27da): README, LICENSE, install.sh, bin/llm-server.sh,
  bin/fetch-model.sh, boot/start-lab.sh, client/llm, bench/probe.py, setup, architecture,
  networking, maintenance, tests and pyproject.toml were read locally before implementation.
- [llama.cpp Android guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/android.md):
  Termux and NDK are supported paths; a desktop binary is not an Android binary.
- [llama-server documentation](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
  and [argument implementation](https://github.com/ggml-org/llama.cpp/blob/master/common/arg.cpp):
  current upstream exposes CPU offload control, context, threads, API-key file, metrics,
  performance timing, and log suppression. Installed Termux build remains unknown.
- [Termux app installation](https://github.com/termux/termux-app#installation): Android 7+
  package support; same-source app/plugin signatures; Android 12+ process termination caveats.
- [Termux package recipe](https://github.com/termux/termux-packages/blob/master/packages/llama-cpp/build.sh):
  llama-cpp exists; optional Vulkan/OpenCL backends are suggested packages, not our baseline.
- [0.6B publisher files](https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF/tree/main),
  [1.7B publisher files](https://huggingface.co/bartowski/Qwen_Qwen3-1.7B-GGUF/tree/main):
  file identities verified through API `?blobs=true`, then pinned resolve HEAD requests.
- [Realme specifications](https://www.realme.com/in/realme-6-pro/specs): Snapdragon 720G;
  current installed Android cannot be inferred from shipping specifications.
- [Tailscale Android](https://tailscale.com/kb/1079/install-android) and
  [connection types](https://tailscale.com/kb/1257/connection-types): native Android VPN app,
  direct connections where possible, encrypted relay fallback where necessary.

## Questions and findings

1. **S25 assumptions:** install.sh installs GPU, SSH, tmux, API and boot services. The server
   selects a 4B model, 8192 context, six pinned cores, mask 0x3f, GPU layers 99, polling and
   all-interface binding. Client key paths and docs name S25. These are unsuitable Realme defaults.
2. **Termux compatibility:** expected aarch64/arm64, Android SDK >=24. Detect both; do not infer
   ABI solely from SoC. A current package recipe is not proof the selected mirror serves a
   compatible binary. Package install and `llama-server --help` must run on the phone.
3. **Lowest-risk baseline:** CPU only (`--n-gpu-layers 0`), 1024 context, 4 threads,
   fallback 2, batch/ubatch 128 when supported, one slot, localhost, mandatory API-key file.
   Required flags are checked exactly; missing core controls cause a clear failure rather
   than an insecure approximation. Optional metrics/perf/no-webui/log-disable are probed.
4. **Memory:** file size is not resident working-set size. 0.6B weights are 484,220,320 bytes
   (~462 MiB); 1.7B weights are 1,282,439,584 bytes (~1223 MiB). KV cache, compute buffers,
   runtime and Android need extra space. Initial gates of 1536/3072 MiB MemAvailable are
   conservative planning choices, **not measurements or guarantees**. No larger-model
   download is justified before observing RSS, stability and thermal behavior. Swap/zram
   is not a dependable capacity extension. A 4B default is rejected.
5. **OOM/background kills:** allocation can fail, the model process can receive signal 9,
   requests may disconnect or time out, or Android may kill the entire Termux process tree.
   The supervisor reports a child exit while alive; after its own death status detects a
   stale identity without killing another process. No unattended restart loop is installed.
   Keep Termux visible initially and stop/restart manually. Do not disable OS process limits.
6. **API compatibility:** client uses `/health`, `/v1/models`, `/v1/chat/completions`.
   Current health is public; discovery access is not proof of authentication. Auth checks
   POST inference without a key, with a wrong key, and with the correct key (401/401/200).
   Before LAN bind the lifecycle validates the actual binary on loopback, then restarts on
   the requested address and repeats auth checks. `/metrics` is optional. Timing fields are
   version-dependent and absent values remain null; TTFT is not measured by non-streaming calls.
7. **Transport:** explicit ADB port forwarding works with a loopback server; Wi-Fi/private
   Tailscale address requires explicit network opt-in and a protected endpoint. Plain HTTP
   on Wi-Fi exposes bearer credentials to network observers. Prefer USB or encrypted tailnet.
8. **Today vs phone:** parsers, fixtures, SHA validation, HTTP errors, mock API flow, lifecycle
   ownership and report generation are Mac-testable. Real inference, Android package compatibility,
   native auth, thermal/battery behavior, background survival and remote reachability require Realme.
9. **Rejected upstream instructions:** docs/SETUP.md disabled package verification; architecture
   disabled phantom-process monitoring; maintenance proposed system-app removal; install printed
   the secret and installed boot/SSH/RAG/GPU services. Those instructions were replaced rather
   than reused. MIT attribution and Git history remain. No protection or enforcement policy added.
10. **Five-day experiments:** demonstrate local 0.6B first; compare 2 vs 4 threads at context
    1024 and fixed prompts; try 1.7B only after RAM gate; USB then same-Wi-Fi; tailnet on Day 3.
    A 0.6B USB/Wi-Fi demo remains viable if remote networking or 1.7B fails.

## Verified model provenance

| Profile | Publisher filename | Revision | SHA256 |
|---|---|---|---|
| 0.6B Q4_K_M | Qwen_Qwen3-0.6B-Q4_K_M.gguf | 60b85c0e3d8fe0f6474f406922a26d12aca4550d | 9acfc1e001311f34b4252001b626f2e466d592a42065f66571bff3790d4e1b14 |
| 1.7B Q4_K_M | Qwen_Qwen3-1.7B-Q4_K_M.gguf | dcb19155b962dbb6389f4691a982043a8e651022 | 72c5c3cb38fa32d5256e2fe30d03e7a64c6c79e668ad84057e3bd66e250b24fb |

The brief omitted the publisher's `Qwen_` prefix; implementation uses actual filenames.
API `lfs.sha256` and `size` matched resolve `x-linked-etag`, `x-linked-size` and final HTTP
200 Content-Length. Checksums are copied from publisher metadata, not invented. No model
weights were fetched on Mac. These hashes establish artifact identity, not model safety or quality.

## Decision record

- Retain upstream history/license and target the existing shared repository. The user clarified that the work must be published there; publish after tests.
- Use stdlib Python + small shell entry points; no runtime pip packages, Docker, cloud GPU or CI dependency.
- Default authenticated manual CPU inference; fail closed on missing required controls.
- Keep raw inference output out of server logs; only lifecycle metadata/errors persist privately.
- Prefer reproducible fixed prompt IDs, seed 42, temperature 0, max 64 tokens, sequential trials.
- Display actual API timings only; distinguish dashboard uptime, device snapshots, and simulated data.
- Leave real-device and remote acceptance open until direct observation.
