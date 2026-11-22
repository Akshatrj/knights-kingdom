# Five-day implementation and acceptance plan

Day numbers are relative to the first phone session; Day 0 began November 22, 2026.

| Day | Work | Acceptance evidence |
|---|---|---|
| 0 — Mac only | Clone/audit, replace S25 defaults; preflight/install/download/lifecycle; client/dashboard/mock/benchmark; regression checks; phone runbook | Passing `make check`, simulated end-to-end requests, SHA metadata provenance, transfer archive; no phone inference claim |
| 1 — phone arrives | Record Android/SDK/ABI/free RAM/storage; trusted Termux; 0.6B; local CLI then authenticated server | Real generated text, binary version/help, preflight JSON, 401/401/200 auth test and first real benchmark |
| 2 | Compare 2 and 4 threads at 1024 context, USB then same-Wi-Fi; 1.7B only if >=3072 MiB available | Three trials of each fixed prompt per profile, JSON/CSV and temperature/RAM snapshots; stability observations |
| 3 | Private native Tailscale on both peers, outbound college test, background observations | Successful authenticated remote generation on Realme, missing/wrong key rejected, disconnect/recovery notes; USB/Wi-Fi fallback retained |
| 4 | Dashboard polish based on actual phone results, charts, architecture screenshot, recorded backup, rehearse recovery/judge questions | Real-only comparison artifacts with configuration labels, offline backup recording, practiced stop/restart |

## Milestones and gates

1. Audit and provenance: inspect upstream and target; preserve MIT; use actual publisher filenames.
2. Device tools: read-only fixtures, installer refuses Mac, SHA/exact-size GGUF validation, no security changes.
3. Lifecycle: localhost + CPU + private key; required flag checks; owned PID identity; manually tested auth.
4. Client/demo: complete local flow and fault modes; no stored private prompts or exposed browser key.
5. Experiment harness: explicit declared settings, five prompts, repeat trials, no invented timing fields.
6. Phone handoff: copy-paste commands, safe failure branches, GitHub clone and optional USB transfer route.
7. Hardware acceptance: remains open; do not substitute mock/Mac throughput for Realme throughput.

## Prepared comparisons

```sh
# Stop the previous server before each profile. Run on phone from project root.
bash scripts/stop-server.sh
LLM_THREADS=2 LLM_CTX=1024 bash scripts/start-server.sh
python3 tools/benchmark.py --context 1024 --threads 2 --trials 3 --device Realme6Pro --output output/realme-06b-t2
bash scripts/stop-server.sh
LLM_THREADS=4 LLM_CTX=1024 bash scripts/start-server.sh
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device Realme6Pro --output output/realme-06b-t4
```

Optional only after resource gate and successful 0.6B trials:

```sh
bash scripts/stop-server.sh
bash scripts/preflight-termux.sh
bash scripts/download-model.sh qwen3-1.7b
LLM_MODEL_ID=qwen3-1.7b LLM_THREADS=4 LLM_CTX=1024 bash scripts/start-server.sh
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device Realme6Pro --output output/realme-17b-t4
```

No performance target is promised. Context/thread fields in reports are operator declarations,
not remote measurements. Match start flags to benchmark arguments and retain status output.

## Presentation narrative

Problem: useful compute becomes e-waste. Method: unrooted Termux + quantized model + CPU
inference + authenticated local API. Demonstrate actual phone generation, then cross-device
request. Compare measured configurations, discuss memory/thermal/network limits, and explain
that Tailscale may use coordination/relay infrastructure while inference stays on the phone.
If remote access fails, show live USB/Wi-Fi; if 1.7B fails, keep 0.6B. No synthetic numbers
belong in a Realme performance chart. Record a genuine successful demo as the final backup.
