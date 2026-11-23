# Junkyard Edge AI

Turn an unrooted Realme 6 Pro into a private, CPU-first language-model server.
**Current evidence: Mac software flow and simulation only. No Realme inference has been validated.**

Adapted from [android-llm-server](https://github.com/ankamteja/android-llm-server) by
Charan Teja Ankam, upstream commit `2a858ab4c02300091cdb92a6fd6b0e39bafa27da`.
The original [MIT LICENSE](LICENSE) is preserved. The shared target repository is
[Akshatrj/knights-kingdom](https://github.com/Akshatrj/knights-kingdom), branch
`codex/realme6pro-mvp`. The remote was empty when cloned; this prototype is its first implementation.

## Run the Mac demo now

Python 3.11+; no Docker, model download or runtime dependencies:

```sh
cd /Users/abhishekdhull/Documents/ChatGPT/Knights/knights-kingdom
make demo-mock
```

Open **http://127.0.0.1:8090**. This is a clearly marked simulated server, not an LLM.
Ctrl-C stops both demo services. In a second terminal in this repository:

```sh
python3 -m edge.client --health
python3 -m edge.client --auth-check
python3 -m edge.client 'Explain local inference.'
python3 tools/benchmark.py --context 1024 --threads 4 --trials 3 --device SIMULATED-Mac --output output/mock-benchmark
```

The key is generated outside Git at `~/.config/junkyard-edge/api-key`, mode 600.
It is never printed. Client settings: `LLM_BASE_URL` or `LLM_HOST`/`LLM_PORT`,
`LLM_KEYFILE` or `LLM_API_KEY`, and `LLM_TIMEOUT`. Proxies and credential forwarding
through redirects are disabled. Do not paste keys into chat or screenshots.

## Phone day

Start with [the phone runbook](docs/TOMORROW_REALME_RUNBOOK.md).
Qwen3 1.7B Q4_K_M, context 1024, 4 threads (retry 2), GPU layers 0, localhost port 8081,
one inference slot. No SSH, boot persistence, RAG, debloating or Android safeguard changes.
Initial estimated RAM gates are 2560 MiB for 1.7B, 3584 MiB for 3B and 4608 MiB for experimental 4B.

| Deliverable | Entry point |
|---|---|
| Read-only preflight | `bash scripts/preflight-termux.sh` |
| Minimal Termux setup | `bash scripts/install-termux.sh` |
| Verified resumable download | `bash scripts/download-model.sh --model qwen3-1.7b` |
| Phone smoke test | `bash scripts/day1-smoke-test.sh` |
| First local token generation | `bash scripts/local-generate.sh` |
| Manual server lifecycle | `bash scripts/{start,stop,status}-server.sh` |
| Client | `python3 -m edge.client --health` / `--models` / `--auth-check` / `'prompt'` |
| Local dashboard against phone | `make dashboard` |
| Benchmark and prompts | `tools/benchmark.py`, `tools/prompts.json` |
| Mock faults | `python3 -m edge.mock --mode timeout` (see `--help`) |
| USB source transfer archive | `python3 tools/package_phone.py` |

## Development

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
make check
```

Runtime uses only Python's standard library. Tests also retain the inherited RAG regression
suite; RAG is outside the Realme demo and is never installed or started by this profile.
Old installer/server/client entry points redirect to the safe profile; the boot script does nothing.
Upstream S25 throughput in `bench/RESULTS.md` is historical, **not evidence about this phone**.

Read [research and risks](docs/RESEARCH_AND_RISKS.md), [five-day plan](docs/IMPLEMENTATION_PLAN.md),
[remote access](docs/REMOTE_ACCESS.md), [evidence](docs/EVIDENCE.md), and [file inventory](docs/FILES_CHANGED.md).

## Flight Recorder and Auto-Tune

Open the dashboard and scroll to **Edge Flight Recorder**. The recent timeline includes
simulated runs, while **Export Evidence** downloads observed phone or Mac requests.
The private JSONL timeline contains request metadata only. The optional `EDGE_FLIGHT_LOG`
sets its path. Model SHA256 comes from the verified managed model. RAM is sampled around
inference on the phone and the optional battery reading is sampled in the background.

Run `python3 -m edge.autotune --fixture tests/fixtures/realme.json` on Mac to try the
recommendation flow. On Android omit the fixture to compare two and four CPU threads.
Inspect the isolated [APK feasibility module](android-app/README.md) separately.
