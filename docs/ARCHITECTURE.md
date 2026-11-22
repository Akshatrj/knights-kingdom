# Realme prototype architecture

```mermaid
flowchart LR
  C[Mac CLI or local dashboard] -->|USB forward or opted-in Wi-Fi / private tailnet| A[Authenticated llama-server :8081]
  A --> Q[Qwen3-0.6B Q4_K_M]
  Q --> P[Realme CPU: GPU layers 0]
  F[Read-only phone preflight] --> S[Optional timestamped telemetry snapshot]
  S --> C
```

The dashboard listens on Mac loopback :8090. Browser requests stay same-origin; the Python
process holds the key and calls the phone. No browser key, database, prompt storage, intent
policy or paid inference service is added. Phone API uses OpenAI-compatible chat completions.

Manual lifecycle supervisor → one llama-server process → one inference slot. Startup checks
model SHA256, free RAM gate, private API key and installed flag support. It validates actual
authentication on loopback before any opted-in network bind. Status tracks supervisor PID plus
a unique command identity; stale state never authorizes killing an unrelated process.
Shutdown forwards termination and reaps the child. Android can still kill both processes.
No auto-restart or boot service is installed.

Safe defaults: context 1024, threads 4 (manual retry 2), loopback IPv4, GPU layers 0, optional
batch/ubatch 128, optional metrics/perf, no core affinity. Raw model logs are discarded by default;
private lifecycle JSON records only configuration, timestamps and sanitized errors. Dashboard
uptime is labeled separately from unknown server uptime. RAM/battery snapshots must be supplied
explicitly, so a Mac dashboard never labels its own RAM as Realme RAM.

`edge.mock` is a separate simulated API and performs no inference. Legacy RAG remains inherited
source for regression coverage only, outside the phone setup. See RESEARCH_AND_RISKS.md for the
upstream audit and why S25, security-setting and public-relay instructions were replaced.
