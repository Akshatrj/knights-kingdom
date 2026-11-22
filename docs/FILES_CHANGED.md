# Exact file inventory

Changes relative to upstream `2a858ab4c02300091cdb92a6fd6b0e39bafa27da`.

All paths below are relative to the shared repository root. M = adapted upstream file; A = added.

| Status | File | Purpose |
|---|---|---|
| M | [.github/workflows/ci.yml](../.github/workflows/ci.yml) | Optional manual-only CI; no automatic dependency |
| M | [.gitignore](../.gitignore) | Exclude credentials, models and local artifacts |
| A | [Makefile](../Makefile) | Local test/lint/check/demo commands |
| M | [README.md](../README.md) | Project overview and launch commands |
| M | [bin/fetch-model.sh](../bin/fetch-model.sh) | Delegate to verified downloader |
| M | [bin/llm-server.sh](../bin/llm-server.sh) | Delegate to safe manual lifecycle |
| M | [boot/start-lab.sh](../boot/start-lab.sh) | Disable boot startup |
| M | [client/llm](../client/llm) | Delegate to new cross-device client |
| A | [dashboard/app.js](../dashboard/app.js) | Local demonstration interface |
| A | [dashboard/index.html](../dashboard/index.html) | Local demonstration interface |
| A | [dashboard/style.css](../dashboard/style.css) | Local demonstration interface |
| M | [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | Architecture |
| A | [docs/EVIDENCE.md](../docs/EVIDENCE.md) | Evidence |
| A | [docs/FILES_CHANGED.md](../docs/FILES_CHANGED.md) | Files Changed |
| A | [docs/IMPLEMENTATION_PLAN.md](../docs/IMPLEMENTATION_PLAN.md) | Implementation Plan |
| M | [docs/MAINTENANCE.md](../docs/MAINTENANCE.md) | Maintenance |
| M | [docs/NETWORKING.md](../docs/NETWORKING.md) | Networking |
| A | [docs/REMOTE_ACCESS.md](../docs/REMOTE_ACCESS.md) | Remote Access |
| A | [docs/RESEARCH_AND_RISKS.md](../docs/RESEARCH_AND_RISKS.md) | Research And Risks |
| M | [docs/SETUP.md](../docs/SETUP.md) | Setup |
| A | [docs/TOMORROW_REALME_RUNBOOK.md](../docs/TOMORROW_REALME_RUNBOOK.md) | Tomorrow Realme Runbook |
| A | [edge/__init__.py](../edge/__init__.py) | Standard-library runtime:   init   |
| A | [edge/benchmark.py](../edge/benchmark.py) | Standard-library runtime: benchmark |
| A | [edge/client.py](../edge/client.py) | Standard-library runtime: client |
| A | [edge/config.py](../edge/config.py) | Standard-library runtime: config |
| A | [edge/dashboard.py](../edge/dashboard.py) | Standard-library runtime: dashboard |
| A | [edge/demo.py](../edge/demo.py) | Standard-library runtime: demo |
| A | [edge/local_generate.py](../edge/local_generate.py) | Standard-library runtime: local generate |
| A | [edge/mock.py](../edge/mock.py) | Standard-library runtime: mock |
| A | [edge/models.py](../edge/models.py) | Standard-library runtime: models |
| A | [edge/preflight.py](../edge/preflight.py) | Standard-library runtime: preflight |
| A | [edge/server.py](../edge/server.py) | Standard-library runtime: server |
| M | [install.sh](../install.sh) | Delegate to safe manual installer |
| A | [models/manifest.json](../models/manifest.json) | Pinned verified model metadata |
| A | [requirements-dev.txt](../requirements-dev.txt) | Virtualenv-only test tools |
| A | [scripts/download-model.sh](../scripts/download-model.sh) | Manual phone entry point: download-model |
| A | [scripts/install-termux.sh](../scripts/install-termux.sh) | Manual phone entry point: install-termux |
| A | [scripts/local-generate.sh](../scripts/local-generate.sh) | Manual phone entry point: local-generate |
| A | [scripts/preflight-termux.sh](../scripts/preflight-termux.sh) | Manual phone entry point: preflight-termux |
| A | [scripts/start-server.sh](../scripts/start-server.sh) | Manual phone entry point: start-server |
| A | [scripts/status-server.sh](../scripts/status-server.sh) | Manual phone entry point: status-server |
| A | [scripts/stop-server.sh](../scripts/stop-server.sh) | Manual phone entry point: stop-server |
| A | [tests/fake_llama.py](../tests/fake_llama.py) | Mac fixtures and regression coverage |
| A | [tests/fixtures/realme.json](../tests/fixtures/realme.json) | Mac fixtures and regression coverage |
| A | [tests/test_edge.py](../tests/test_edge.py) | Mac fixtures and regression coverage |
| A | [tests/test_lifecycle.py](../tests/test_lifecycle.py) | Mac fixtures and regression coverage |
| A | [tools/benchmark.py](../tools/benchmark.py) | Benchmark, prompt set or source packaging |
| A | [tools/package_phone.py](../tools/package_phone.py) | Benchmark, prompt set or source packaging |
| A | [tools/prompts.json](../tools/prompts.json) | Benchmark, prompt set or source packaging |

The upstream MIT LICENSE is unchanged. Inherited RAG source/tests and historical S25
benchmark files are retained, but are not installed or started by the Realme profile.

Local outputs (excluded from Git): `output/make-check.log`, `output/mock-benchmark/{results.csv,results.json,SUMMARY.md}`,
`output/mock-dashboard.jpg`, and `output/junkyard-edge-ai.tar.gz`. Keys are stored outside the repository.

The separate `../junkyard-edge-ai` directory is the unchanged reference clone of the chosen upstream.
