.PHONY: install build test lint check run clean help

PYTHON ?= python3
PIP    ?= pip3
SRC    := src/k8s_triage
TESTS  := tests

# Default test file (override with: make run FILE=path/to/file.jsonl)
FILE   ?= test-cases/02-memory-leak.jsonl

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## Install project + dev dependencies
	$(PIP) install -e ".[dev]" 2>/dev/null || \
	$(PIP) install -e . && \
	$(PIP) install pytest ruff mypy

build: install ## Build (install in editable mode)
	@echo "Build complete (editable install)."

test: ## Run the test suite
	$(PYTHON) -m pytest $(TESTS) -v

lint: ## Run linter (ruff) and type checker (mypy)
	$(PYTHON) -m ruff check $(SRC) $(TESTS)
	$(PYTHON) -m ruff format --check $(SRC) $(TESTS)
	$(PYTHON) -m mypy $(SRC)

fmt: ## Auto-format code with ruff
	$(PYTHON) -m ruff check --fix $(SRC) $(TESTS)
	$(PYTHON) -m ruff format $(SRC) $(TESTS)

check: lint test ## Run all quality checks (lint + test)

run: ## Run the tool (use FILE= to set input, e.g. make run FILE=test-cases/01-healthy.jsonl)
	$(PYTHON) -m k8s_triage $(FILE)

run-json: ## Run with JSON output
	$(PYTHON) -m k8s_triage $(FILE) --json

run-all: ## Run on all six scenarios and save output
	@mkdir -p output
	@for f in test-cases/*.jsonl; do \
		base=$$(basename "$$f" .jsonl); \
		echo "=== $$base ==="; \
		$(PYTHON) -m k8s_triage "$$f" | tee "output/$${base}-output.txt"; \
		$(PYTHON) -m k8s_triage "$$f" --json > "output/$${base}-output.json"; \
		echo; \
	done

clean: ## Remove build artifacts
	rm -rf build/ dist/ *.egg-info src/*.egg-info .mypy_cache .ruff_cache .pytest_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
