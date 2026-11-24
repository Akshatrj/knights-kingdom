# Junkyard Edge AI — Project Memory & Handoff

**Snapshot date:** 23 November 2026 (IST)  
**Purpose:** Give a new teammate, developer, or AI coding agent enough context to continue the existing project without losing its goals, constraints, or prior work.  
**Status caveat:** This is a reconstruction from project briefs and a partial coding-session transcript, **not** a fresh audit of the private repository or the physical phone. Statements below distinguish confirmed decisions, previously reported code changes, and items still requiring evidence.

## 1. Read this first: the project in 60 seconds

**Junkyard Edge AI** aims to turn an old/disused Android smartphone into a useful **offline, locally hosted AI compute node**. Instead of buying new hardware or sending prompts to the cloud, the project repurposes a **Realme 6 Pro** to run a quantized language model locally and, when safely enabled, provide an authenticated API that another device can call. It should show **real, reproducible measurements** of inference performance, memory, reliability, and eventually energy/thermal trade-offs.

The academic inspiration is *Junkyard Computing: Repurposing Discarded Smartphones to Minimize Carbon* (Switzer et al., ASPLOS 2023; DOI: https://doi.org/10.1145/3575693.3575710). That research demonstrates the broader reuse/cloudlet concept; it does **not** automatically prove the current project saves a particular amount of carbon or runs an LLM successfully on this phone.

**Success for the first demonstration:** A genuine on-phone inference on the Realme 6 Pro using **Qwen3 1.7B Q4_K_M**, followed by an authenticated local API request, a truthful performance reading, and an exportable execution receipt. A 3B model is the next target; a 4B model is an optional experiment only if memory permits. A slick dashboard or simulated response alone is **not** a successful hardware demonstration.

## 2. Identity, ownership, and environment

| Item | Known context |
| --- | --- |
| Project name | Junkyard Edge AI / Junkyard Computing-inspired project |
| Working repository | https://github.com/Akshatrj/knights-kingdom |
| Last reported working branch | `codex/realme6pro-mvp` |
| Desired integration branch | `main` — owner explicitly requested tested, completed work to be pushed/merged |
| Development laptop | MacBook Air M4 |
| Target edge device | Realme 6 Pro; **6 GB total RAM**, 128 GB storage, Snapdragon 720G, Adreno 618 |
| Preferred initial runtime | Termux + `llama.cpp`, CPU-first; no root required in the intended path |
| Other devices/cluster | Not established; a future multi-phone cloudlet is a research direction, not the demonstrated MVP |
| Presentation urgency | On 22 Nov 2026 the owner reported roughly five days remaining; re-confirm the actual presentation date |
| Repository access | Private access may be needed. Do not assume direct Git clone works from Termux; support USB source transfer |

No ownership of the original ASPLOS research or of Google's Android code is implied. Any third-party source reuse requires license and attribution review.

## 3. Product scope and expected data flow

1. A quantized GGUF model is placed on the phone and verified against a trusted checksum.
2. `llama.cpp` loads it with a conservative, memory-aware configuration.
3. A local generation request returns **real model output** and measured timings.
4. The managed server exposes a **localhost-only authenticated API** for initial validation; private-LAN access is a later explicit step with authentication and safe binding.
5. CLI/client, dashboard, and benchmark tools consume the same server/client integration.
6. The **Edge Flight Recorder** captures metadata and real telemetry as a passive, best-effort execution history.
7. **Edge Auto-Tune** recommends safe model/thread/context settings based on actual hardware checks and measured benchmarks; mock profiles may be used for development, never for claimed phone results.

The project is **not Sernixa**. Some observability ideas are borrowed from Sernixa, but **do not** add its intent engine, ALLOW/DENY/REVIEW, policy enforcement, approval interruptions, or agent governance. Flight Recorder failures must never block successful inference.

## 4. Model policy — an explicit decision

The previous 0.6B default was rejected. **Do not silently select 0.6B** in setup, dashboard, benchmarks, or mock fixtures. A smaller model may exist historically in the repo, but it is no longer the intended demonstration default.

| Role | Model | GGUF publisher/repository | Expected file | Approx. download |
| --- | --- | --- | --- | --- |
| **Mandatory first** | Qwen3 1.7B, Q4_K_M | `bartowski/Qwen_Qwen3-1.7B-GGUF` | `Qwen_Qwen3-1.7B-Q4_K_M.gguf` | ~1.28 GB |
| **Preferred second** | Qwen2.5 3B Instruct, Q4_K_M | `bartowski/Qwen2.5-3B-Instruct-GGUF` | `Qwen2.5-3B-Instruct-Q4_K_M.gguf` | ~1.93 GB |
| **Experimental maximum** | Qwen3 4B, Q4_K_M | `bartowski/Qwen_Qwen3-4B-GGUF` | `Qwen_Qwen3-4B-Q4_K_M.gguf` | ~2.50 GB |

The repositories/files above are **requirements from the project brief**, not a fresh verification of availability, exact size, current revision, license, checksum, or compatibility. A previous coding-session note explicitly chose the named **Bartowski-published GGUF artifacts**, rather than treating differently sized Qwen-first-party artifacts as interchangeable.

**Rules:**

- Download actual GGUF files directly for `llama.cpp`/Termux rather than relying on Ollama format conversion. Never commit weights to Git.
- Manifest must record case-sensitive filename, publisher, pinned revision, architecture, quantization, license, expected size, and **real SHA-256**. Do not invent hashes.
- Check disk space before download; support resumable download, cache, and checksum verification. Do not auto-download all three models.
- First phone test: CPU-only, context **1024**, configurable **4 threads** and fallback **2 threads**. Offer 512/1024/2048 contexts, but do not assume every setting is safe.
- No forced Vulkan, Snapdragon 8 Elite core masks, speculative GPU acceleration, RAG/embeddings service, or auto-starting background service during the first validation.
- The phone has **6 GB total**, not 6 GB free. Measure available RAM and reserve a configurable safety margin. GGUF size is **not** runtime RAM requirement.
- Try 1.7B first; 3B only after 1.7B works and the memory preflight passes. Try 4B only with justified memory headroom and owner agreement; do not crash-loop it.
- Detect the installed `llama.cpp` CLI flags; don't assume a build exposes particular command options.

## 5. Known code and activity as of the last captured session

This table is intentionally conservative. The captured transcript stops during work, so a claim like “tests passed” does not prove code was subsequently committed, pushed, or device-validated.

| Area | Evidence from 22–23 Nov context | What the new owner must check |
| --- | --- | --- |
| Existing application | The coding agent reported a shared client used by CLI, dashboard, and benchmarks; an existing model manifest, downloader, server lifecycle, smoke test, and phone runbook were described in the brief | Inspect actual files and test each component |
| Git | Working checkout reportedly clean at the start on `codex/realme6pro-mvp`; agent said remote branches matched local commit at that time | Recheck `git status`, remote, commit IDs, divergence, PRs, and `main` now |
| Flight Recorder | Initial edits included `edge/recorder.py`, `edge/client.py`, `edge/gateway.py` plus one more file; initial session was interrupted by a usage limit | Determine whether changes remain uncommitted, were completed, or merged; ensure non-blocking/privacy behavior |
| Tests | Follow-up agent reported **106 existing tests passing** together with recorder-targeted checks for absent telemetry, missing battery API, privacy, and disk-write failure | Repeat tests in current checkout and preserve actual output; no phone test follows from this |
| Default model / preflight | Agent reported changes to make 1.7B default and add RAM checks for 3B/4B | Inspect manifest, scripts, dashboard, mocks, and benchmark defaults; run tests |
| Model downloads | Agent said the 1.7B and 3B downloads **were still in progress** at a checkpoint; no final integrity/path evidence is present in the captured text | Locate both files on the Mac, record absolute paths, SHA-256, sizes, and verified source revisions; assume **unverified** until checked |
| Edge Auto-Tune | Agent reported using the benchmark runner to compare **2 vs 4 threads** at the same model/context; mock profiles showed feasibility with no manufactured winner | Verify implementation, tests, export, and recommendation semantics; run on real device when available |
| Google Gallery study | Agent reported Gallery Android build needing **API 31** at the time, and identified proposed Edge Server **PR #647**; Android SDK/NDK not found in usual Mac locations | Recheck current upstream requirements, license, ABI, PR status, and whether anything was actually built |
| Native APK / PocketLLM | A minimal APK and PocketLLM integration were requested; the captured session does not prove a successful build | Treat APK, installed app, and Android native inference as **unverified** |
| Physical Realme inference | No verified run, real throughput, thermal trace, or signed receipt available in materials inspected here | Must test directly and clearly label evidence `REAL_DEVICE` |
| Delivery to `main` | Owner later explicitly said to **push and merge tested completed work to main** | Verify current remote before doing anything; report exact commits and whether merge occurred |

**Important:** A fresh repository read was not possible while preparing this handoff. Do not assume any source file, branch, artifact, or download still exists just because a prior transcript mentioned it.

## 6. Required workstreams and acceptance criteria

### A. Basic, real on-phone inference — highest priority

- Verify Android version, `arm64` ABI, Termux support, total/free RAM, storage, binaries, executable flags, and SHA-256 of the model.
- Run 1.7B inference locally and record output, success/error, timing, and configuration.
- Launch authenticated server on localhost, issue one inference API request, and shut down cleanly.
- Keep an actionable **PASS / FAIL / SKIP** trace for every validation stage; no simulated result may count as a real pass.
- The planned entry point is `scripts/day1-smoke-test.sh` and the runbook is `docs/TOMORROW_REALME_RUNBOOK.md`; confirm these paths exist before relying on them.
- Provide USB instructions for transferring source and model files even if the GitHub repo is private. Avoid tokens/credentials in archives.

### B. Edge Flight Recorder — evidence, not control

Capture metadata per actual inference: timestamp, request ID, device name, execution mode, model name and file checksum, CPU/GPU configuration, prompt/generated token counts (if available), time to first token (if available), total latency, generation tokens/sec, free RAM snapshots (if available), optional **battery** temperature, success/failure, and a sanitized error type.

- Write a lightweight JSONL timeline; show recent history in dashboard; enable JSON/CSV evidence exports.
- Support execution modes `REAL_DEVICE`, `MAC_LOCAL`, and `SIMULATED`; never mix or silently relabel them.
- No raw prompts, responses, API keys, personal identifiers, or auth tokens in persisted logs/exports.
- Missing sensors/telemetry are **unknown**, not zero. Battery temperature is not CPU temperature.
- Failing telemetry/log writes must not cause inference failure. An optional hash-linked log is **not independent hardware attestation**.
- Test success, inference failure, missing metrics, unavailable Termux:API, privacy, export correctness, simulated disk faults.

### C. Three-model benchmarks and Auto-Tune

Minimum benchmark matrix:

| Test | Model | Context | Threads | Condition |
| --- | --- | ---: | ---: | --- |
| A | Qwen3 1.7B Q4_K_M | 1024 | 2 | Baseline |
| B | Qwen3 1.7B Q4_K_M | 1024 | 4 | Baseline |
| C | Qwen2.5 3B Q4_K_M | 1024 | 4 | Only if memory safe |
| D | Qwen3 4B Q4_K_M | 512 or 1024 | Conservative | Optional experiment only |

Record first-token time when measurable, throughput, full latency, successes, crashes, pre/post free RAM, and battery temperature when available. Export JSON, CSV, Markdown comparisons. Auto-Tune must not claim an optimal configuration until **real** device measurements exist. Never silently restart an out-of-memory 4B load.

### D. Dashboard and operator interface

Show current model, explicit real/simulated mode, device connection state, live measured inference speed and latency, memory/battery readings where actually available, recent requests, failures, and evidence export. Any mock data must have a prominent simulation label. If actual device readings are unavailable, prefer “Not measured” over an attractive fake number.

### E. Android APK exploration — valuable but secondary

The desired minimal native app would: (1) check device compatibility, (2) obtain/manage a supported model, (3) offer **Start AI Server**, (4) show a private-network API address, (5) show RAM, inference speed, and connection status, (6) offer **Stop Server**. Require authentication for remote clients; default to loopback until safe private-LAN access is explicitly configured.

Investigate **Google AI Edge Gallery** (https://github.com/google-ai-edge/gallery) for UI/model management and benchmarking concepts, plus **Edge Server PR #647** (https://github.com/google-ai-edge/gallery/pull/647) and a relevant **PocketLLM / Android llama.cpp** approach. Gallery's LiteRT implementation is **not drop-in compatible** with Knights' GGUF/`llama.cpp` runtime. Do not replace the functioning Termux baseline or copy third-party code without compatibility/license review. The PR was still **open** when checked on 23 Nov 2026; this is an upstream proposal, not a shipped Knights integration.

An APK build, installation, native model loading, and Realme compatibility must be proven individually. No assumption of an available Android SDK/NDK or root access.

## 7. Constraints that must not be broken

1. **Truthful results:** Only physical-phone tests count as `REAL_DEVICE`; Mac runs are `MAC_LOCAL`, fixtures are `SIMULATED`.
2. **Preserve existing work:** Inspect history, status, branch, and tests before edits. Do not unnecessarily rewrite the repo, drop work-in-progress changes, or fake historical receipts.
3. **Privacy:** Never log prompts/responses/secrets or include credentials in source archives.
4. **Security:** Authenticated API, localhost first. Do not disable Play Protect, Android verification, or bootloader protections; no system-wide Android modifications.
5. **Reliability:** Model preflight and clear fallback to 1.7B; error handling for OOM, missing packages, unsupported flags, corrupt GGUF, storage shortage, port conflicts, startup timeout, and Android background termination.
6. **Non-blocking observability:** Telemetry cannot prevent successful inference.
7. **Local autonomy:** Must have a USB deployment path independent of phone-side GitHub credentials. GitHub Actions must **not** be required for testing or deployment.
8. **Smallest viable implementation:** Hardware readiness and real measurements beat a broad feature list or unverified APK.
9. **Push intent:** Owner explicitly requested to commit and push/merge completed, tested work to the intended `main`, after checking remote state. Incomplete or untested work must not be described as delivered.
10. **No Sernixa security product cloning:** Junkyard is a local AI/edge-compute project, not agent-governance software.

## 8. Handoff checklist for the next engineer or coding agent

**First, establish reality** (do not change files until this is done):

```bash
git status --short --branch
git remote -v
git branch -avv
git log -5 --oneline --decorate
rg --files | head -100
```

Then inspect model manifest, downloader, server scripts, client, `edge/recorder.py`, `edge/gateway.py`, benchmark runner, dashboard, runbook, and test instructions. Find the repo's **actual** test commands in its README/configuration and execute them. Check the intended upstream and branch; identify all uncommitted/unfinished changes.

**In priority order:**

1. Preserve and complete the current Flight Recorder work only if it is not already merged; keep inference independent of telemetry.
2. Audit the new 1.7B/3B/4B profiles across setup, manifest, frontend, client, and tests.
3. Verify both 1.7B and 3B GGUF files on the Mac (actual file presence, size, SHA-256, pinned source revision); record absolute local paths privately in the operator report. Leave 4B undownloaded unless approved.
4. Rehearse an offline source-only USB deployment and model-copy/verification process. Ensure the private-repo fallback works.
5. Complete/validate `scripts/day1-smoke-test.sh` and the Realme runbook; then perform **real 1.7B** phone inference as soon as hardware is available.
6. Test authenticated localhost API; gather first real Flight Recorder event; verify exported receipt.
7. Run 2-thread vs 4-thread benchmarks; optionally test 3B after memory checks; evaluate 4B only if safely justified.
8. Review Auto-Tune and dashboard presentation against the actual measurements; keep missing values explicit.
9. Explore Google Gallery / PocketLLM APK integration without disrupting the Termux runtime. Treat APK as a separate proof milestone.
10. Run regressions, inspect diff, commit completed work, integrate with `main` according to actual repository state, and report hashes/tests/unverified items.

---

### Exact instruction to a new collaborator

> **Continue the existing Junkyard Edge AI project at `Akshatrj/knights-kingdom`. Start by auditing the actual repository, branches, uncommitted work, and tests. Preserve working Termux/llama.cpp functionality and Flight Recorder changes. Prioritize verified Qwen3 1.7B inference on the Realme 6 Pro, authenticated API access, truthful telemetry, and USB deployment; follow with the 3B model, safe benchmarking/Auto-Tune, and only then an optional Android APK. Keep REAL_DEVICE, MAC_LOCAL, and SIMULATED separate; never fabricate hashes, performance, or success. Do not implement Sernixa governance features. Push/merge only completed, tested work to the intended `main` after checking its current state, and report exact evidence plus every remaining unverified item.**
