# The shell on some machines injects a system PYTHONPATH (e.g. ROS) that shadows the venv.
unexport PYTHONPATH
RUN := uv run --no-sync
CONFIG ?= configs/default.yaml
OFFLINE ?= configs/offline.yaml
TASKS ?= evals/tasks.yaml
AGENT ?= scripted

.PHONY: help setup lint format test test-live data eval serve inspect tools

help:             ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/'

setup:            ## install the package, dev tools and the llm extra
	uv sync --all-extras

lint:             ## ruff lint and format check
	$(RUN) ruff check .
	$(RUN) ruff format --check .

format:           ## apply ruff fixes and formatting
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

test:             ## offline test suite (recorded fixtures, no network)
	$(RUN) pytest

test-live:        ## tests that call the real World Bank and Eurostat APIs
	$(RUN) pytest -m live

data:             ## re-record the upstream fixtures used by tests and the offline eval
	$(RUN) python scripts/record_fixtures.py

eval:             ## run TASKS with AGENT against the offline config, write runs/<stamp>/
	$(RUN) mcpkit eval -c $(OFFLINE) -t $(TASKS) --agent $(AGENT)

tools:            ## print the tools CONFIG exposes
	$(RUN) mcpkit tools -c $(CONFIG)

serve:            ## streamable HTTP on http://127.0.0.1:8000/mcp
	$(RUN) mcp-open-data --transport http

inspect:          ## open MCP Inspector on the stdio server (needs node)
	npx -y @modelcontextprotocol/inspector@2.17.0 uv run --no-sync mcp-open-data
