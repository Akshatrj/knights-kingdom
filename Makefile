PYTHON ?= python3
DEV_PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,$(PYTHON))

.PHONY: test lint check demo-mock dashboard
test:
	$(DEV_PYTHON) -m pytest

lint:
	$(DEV_PYTHON) -m ruff check edge tools tests/test_edge.py tests/test_lifecycle.py
	$(DEV_PYTHON) -m compileall -q edge tools
	@for f in scripts/*.sh install.sh bin/*.sh boot/*.sh client/llm; do bash -n "$$f" || exit 1; done
	@if command -v shellcheck >/dev/null; then shellcheck scripts/*.sh; else echo 'shellcheck unavailable; bash syntax checks passed'; fi

check: lint test

demo-mock:
	$(PYTHON) -m edge.demo

dashboard:
	$(PYTHON) -m edge.dashboard
