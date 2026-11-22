# Setup

Use [TOMORROW_REALME_RUNBOOK.md](TOMORROW_REALME_RUNBOOK.md).
This Realme profile does not use the upstream S25 setup log. In particular, do not disable
Play Protect, package verification or background process safeguards. No root, flashing,
custom ROM, system-app removal, SSH, boot persistence, RAG or GPU backend is required.

Mac: `make demo-mock`. Development: create `.venv`, install `requirements-dev.txt`, `make check`.
Only Python's standard library is required at runtime. Clone/transfer instructions are in the runbook.
