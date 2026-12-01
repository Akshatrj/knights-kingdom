# Evidence log

Work began November 22, 2026, India time, continuing into November 23. Physical phone absent.
Target: Akshatrj/knights-kingdom. Attribution: ankamteja/android-llm-server at
`2a858ab4c02300091cdb92a6fd6b0e39bafa27da` (MIT unchanged).

## VERIFIED ON MAC

- Inspected the initially empty workspace and cloned the specified upstream to
  `../junkyard-edge-ai`. Read the requested scripts, documentation, tests and tooling config.
- Found shared target via authenticated GitHub access: `Akshatrj/knights-kingdom`, created
  November 22, with collaborator push access. Cloned it to this working directory, confirmed
  it was empty, imported upstream history onto `codex/realme6pro-mvp`, and retained upstream remote.
- Verified publisher metadata via Hugging Face API for both model repos with `?blobs=true`.
  `curl -sSIL --max-time 30` on each pinned resolve URL returned final HTTP 200 and matching
  `x-linked-size`, `x-linked-etag` and Content-Length. See manifest/research for exact values.
  No model weights downloaded; checksum implementation exercised against tiny GGUF fixtures.
- Created a local virtual environment; installed only pytest/ruff there. Runtime is stdlib only.
- `make check`: Ruff across the complete repository passed; Python compileall passed;
  bash syntax checks across new/legacy entry points passed; **106 Python tests passed in 49.01s on the final full run**.
  The suite includes retained upstream RAG regression tests plus new Realme-flow tests.
- `shellcheck` is unavailable on this Mac; its runtime check is explicitly reported as skipped.
  No system-wide install was performed. Optional upstream workflow is now manual-only;
  local checks do not depend on GitHub Actions. No Actions runs were listed after publication.
- Targeted read-only and auth recheck: **2 passed in 0.62s**. Preflight uses Python `-B`;
  isolated-tree comparison verifies that even bytecode caches are not created.
- `python3 tools/package_phone.py` produced a source-only transfer archive in `output/`;
  inspected archive entries for expected runbook/entry point and excluded keys, weights,
  Python caches, virtualenv and logs. The archive is regenerated after documentation updates.
- User clarified twice that code must be pushed. Initial checkpoint `103481f8e31fb9190c117dacb20e744a9cf37012`
  was pushed to `main` and `codex/realme6pro-mvp`; `git ls-remote` verified matching heads.
  Later final validation/runbook updates follow in Git history. No Sernixa files were touched.

### Iterations and fixes

1. Initial new-code run passed, then full regression detected a restart/port-probe failure:
   TCP TIME_WAIT was mistaken for an active listener. Added SO_REUSEADDR to the bind probe;
   real occupied-listener detection remains tested. Lifecycle recheck: 4 passed; full suite:
   97 passed in 47.07s.
2. Ruff found formatting/line-length, unused imports and an unused port-property expression.
   Fixed those; full-repo lint passes.
3. Expanded edge cases: truncated HTTP, refused credential redirects, malformed structures,
   nonfinite measurements, disk-space rejection, actual missing Authorization header,
   occupied ports, optional-model RAM gates and no-write preflight. Suite then passed:
   **106 passed in 48.79s**. Follow-up no-bytecode wrapper test and auth test passed together.

## SIMULATED / MOCKED

These validate software plumbing; they are not model quality or Realme performance evidence.

- `make demo-mock` / `python3 -m edge.demo`: mock API :8081 plus dashboard :8090, loopback only.
- `python3 -m edge.client --health`: `{status: ok, simulated: true}`.
- `python3 -m edge.client --auth-check`: missing key 401, wrong key 401, valid key 200.
- Browser submitted a public synthetic prompt, showed a SIMULATED reply, active mock model,
  request latency, explicitly simulated throughput and unavailable device RAM/battery values.
  Screenshot: local `output/mock-dashboard.jpg`. No prompt retained by the server.
- `python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device SIMULATED-Mac --output output/mock-benchmark`:
  **15/15 successful simulated requests**, CSV/JSON/Markdown emitted. The fixed mock rate
  of 20 tok/s is synthetic fixture data, never an observed Realme speed. TTFT remains null.
- Fault tests cover 401, timeouts, HTTP 500, malformed response, unavailable model,
  metrics available/unavailable, missing timings and connection failures.
- `bash scripts/preflight-termux.sh --fixture tests/fixtures/realme.json`: simulated
  Android 11 / SDK 30 / aarch64 / 2560 MiB available RAM / battery 32.5 C.
  **Those are fixture values, not the user's phone specification readings.**
- Lifecycle starts a fake llama-server process to test required flags, duplicate start,
  private state, auth validation, clean stop/restart, child failure and stale PID handling.
  This does not prove native Android binary behavior or actual network-address binding.

## NOT VERIFIED — REQUIRES REALME

- Installed Android release/SDK, ABI, free RAM/storage, battery health and sensor access.
- Termux install acceptance, mirror/binary availability and actual supported llama flags.
- Full actual model download/SHA verification on phone, model load and generated tokens.
- Actual native llama-server 401/401/200 behavior, API timings and optional metrics.
- Model working set, 0.6B stability, 2 vs 4 thread performance and 1.7B feasibility.
- USB/Wi-Fi routes, real cross-device latency, tailnet inbound behavior and college path.
- Heat, battery temperature, prolonged operation, idle/background survival and recovery.
- Model answer quality and presentation benchmarks. No real-device result CSV exists yet.

Expected first phone commands and failure evidence are in TOMORROW_REALME_RUNBOOK.md.
Capture preflight JSON, binary version/help, exact synthetic failed command, sanitized
status/errors and benchmark output. Never send API keys, GitHub tokens or private prompts.

## Remaining effort estimate (planning, not measured completion time)

If Android/Termux packages and internet access cooperate, budget 2–4 focused hours on phone
day for install, download, local generation and the first real benchmark (network speed can
extend this). Cross-device stabilization and comparison trials: roughly another half day.
Private remote access/background reliability: half to one day, potentially blocked by the
actual network or Android behavior. Presentation polish fits Day 4 after real data exists.
A five-day USB/Wi-Fi 0.6B demo is plausible; 1.7B and remote access remain optional experiments.

Final local check output:

```text
All checks passed!
shellcheck unavailable; bash syntax checks passed
106 passed in 49.01s
```

## November 23 pre-device update

The earlier 0.6B entries above are historical. The active manifest starts at Qwen3 1.7B
Q4_K_M and separately pins a 3B target and an experimental 4B profile. The checked Mac
workflow exercised inference receipts, model validation, RAM gates, CPU tuning selection,
and dashboard history and export. Fake requests were marked simulated and excluded from
actual-evidence exports. The source transfer package was extracted into an empty temporary
directory and its preflight, recorder and tuning entry points ran there. The smoke test
failed at the device gate on Mac and skipped inference as designed.

The Realme still needs Termux installation and package compatibility checks, USB transfer
and post-transfer model verification, real local and authenticated generation, benchmark
and tuning runs, and temperature and background behavior measurements. The Android app
is feasibility source. The Android native build stopped before compiling because the
NDK was unavailable. [Android audit](ANDROID_FEASIBILITY.md).
