# Junkyard Edge AI

Turn an unrooted Realme 6 Pro into a private, CPU-first language-model server.
**Current evidence: Mac software flow and simulation only. No Realme inference has been validated.**

Adapted from [android-llm-server](https://github.com/ankamteja/android-llm-server) by
Charan Teja Ankam, upstream commit `2a858ab4c02300091cdb92a6fd6b0e39bafa27da`.
The original [MIT LICENSE](LICENSE) is preserved. The shared target repository is
[Akshatrj/knights-kingdom](https://github.com/Akshatrj/knights-kingdom), branch
`codex/realme6pro-mvp`. The remote was empty when cloned; the prototype is being published as its first implementation.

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
0.6B Q4_K_M, context 1024, 4 threads (retry 2), GPU layers 0, localhost port 8081,
one inference slot. No SSH, boot persistence, RAG, debloating or Android safeguard changes.
The optional 1.7B requires measured available RAM of at least 3072 MiB.

| Deliverable | Entry point |
|---|---|
| Read-only preflight | `bash scripts/preflight-termux.sh` |
| Minimal Termux setup | `bash scripts/install-termux.sh` |
| Verified resumable download | `bash scripts/download-model.sh [qwen3-1.7b]` |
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
