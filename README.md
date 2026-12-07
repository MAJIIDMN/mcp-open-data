# 📊 mcp-open-data: an MCP server for open data

<!-- mcp-name: io.github.majiidmn/mcp-open-data -->

[![CI](https://github.com/MAJIIDMN/mcp-open-data/actions/workflows/ci.yml/badge.svg)](https://github.com/MAJIIDMN/mcp-open-data/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

> Give Claude, Cursor or any MCP client direct access to World Bank and Eurostat data: search
> indicators, fetch values by country, and compare countries in one call.

The repository also ships `mcpkit`, the generic half: an HTTP client with caching, retries and
rate limits, response shaping for small tool outputs, an MCP server builder driven by YAML, and an
eval harness that runs agents against the server. Other agent projects reuse it
([docs/REUSE.md](docs/REUSE.md)).

## Demo

TBD: a recording of Claude Desktop answering a comparison question with these tools.

## Problem

Models answer questions like "which grew faster in 2019, Brazil or India?" from memory, with no
source and often with the wrong year. The data is public, but the APIs are awkward for a model:
the World Bank has no search endpoint and reports bad input as HTTP 200, Eurostat answers in
JSON-stat and returns an empty dataset when a filter matches nothing, and raw responses run to
thousands of tokens. This server wraps both APIs in seven tools that return small, typed results
with the license attached, and error messages that tell the model what to call next.

## Install

Not on PyPI yet. Run it from the repository with [uv](https://docs.astral.sh/uv/):

```bash
uvx --from git+https://github.com/MAJIIDMN/mcp-open-data mcp-open-data
```

**Claude Code:**

```bash
claude mcp add open-data -- uvx --from git+https://github.com/MAJIIDMN/mcp-open-data mcp-open-data
```

**Claude Desktop** (`claude_desktop_config.json`; fully quit and reopen the app afterwards. If it
cannot find `uvx`, use the absolute path from `which uvx`):

```json
{
  "mcpServers": {
    "open-data": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/MAJIIDMN/mcp-open-data", "mcp-open-data"]
    }
  }
}
```

**Streamable HTTP** on `http://127.0.0.1:8000/mcp`, locally or in Docker:

```bash
uvx --from git+https://github.com/MAJIIDMN/mcp-open-data mcp-open-data --transport http
docker compose up --build
```

## Tools

| Tool | Description |
|---|---|
| `wb_search_indicators` | Find World Bank indicator ids by keyword; `response_format="detailed"` adds definitions |
| `wb_get_indicator_data` | Yearly values of one indicator for up to 20 countries, by year range or latest N years |
| `wb_list_countries` | ISO3 codes, region and income level, filtered by region, income group or name |
| `wb_compare_countries` | Rank countries on one indicator, for a given year or each country's latest value |
| `eurostat_search_datasets` | Find Eurostat dataset codes by keyword |
| `eurostat_describe_dataset` | Dimensions of a dataset and their codes, for building filters |
| `eurostat_get_data` | Observations filtered by dimension codes, with labels and status flags |

All tools are read-only. Lists are paged (`page.next_offset`) and every result is capped at about
6,000 estimated tokens, with a note when it was cut. The server also exposes the resource template
`worldbank://indicator/{indicator_id}` and two prompts, `compare_countries` and `indicator_trend`.

## Example

A call and its result (recorded World Bank data, trimmed):

```json
{"tool": "wb_compare_countries",
 "arguments": {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN", "VNM", "THA"], "year": 2020}}
```

```json
{
  "indicator_name": "GDP per capita (current US$)",
  "rows": [
    {"rank": 1, "country_iso3": "THA", "country": "Thailand", "year": 2020, "value": 6983.03412836245},
    {"rank": 2, "country_iso3": "IDN", "country": "Indonesia", "year": 2020, "value": 3853.70288774146},
    {"rank": 3, "country_iso3": "VNM", "country": "Viet Nam", "year": 2020, "value": 3534.03953482647}
  ],
  "countries_without_data": [],
  "license": "CC BY 4.0 (https://datacatalog.worldbank.org/public-licenses#cc-by)"
}
```

A bad argument comes back as an error the model can act on:

```text
Unknown country codes: XYZ. Use ISO3 (IDN) or ISO2 (ID) codes; wb_list_countries lists them.
```

## Results

12 analytical tasks from [`evals/tasks.yaml`](evals/tasks.yaml), each checked against an answer read
from the World Bank or Eurostat response. Model runs use the `openai_compat` agent on the
[NVIDIA NIM](https://build.nvidia.com) free tier, temperature 0, live APIs, one run per model
(2026-11-30). The scripted baseline replays a fixed plan on recorded data: it shows the tools
return the right answers, not that a model picks the right tool.

| Agent | Success rate | Tool calls per task | Tool error rate | Output tokens per call (est.) | Task latency p50 |
|---|---|---|---|---|---|
| Scripted baseline (recorded data) | 100.0% (12/12) | 1.08 | 0.0% | 326.5 | n/a (replay) |
| `nvidia/nemotron-3-ultra-550b-a55b` | 100.0% (12/12) | 2.0 | 0.0% | 445.3 | 11.5 s |
| `minimaxai/minimax-m3.1-flash` | 91.7% (11/12) | 2.5 | 0.0% | 446.0 | 24.1 s |

The one MiniMax failure was a 429 from the free tier, not a wrong answer. Latency is mostly model
time.

The first Nemotron run scored 91.7% with a 16.7% tool error rate: it sent years as integers
(`"since": 2022`), `eurostat_get_data` rejected them, and the model repeated the call until it ran
out of steps. Accepting integer periods fixed it. Twelve tasks are a smoke test, not a benchmark;
growing the set to 30 to 50 tasks is on the roadmap.

## Architecture

```mermaid
flowchart LR
  C[MCP client] -->|stdio / Streamable HTTP| S[mcpkit.server]
  S --> T[Toolsets: wb_* / eurostat_*]
  T --> P[Providers]
  P --> H[mcpkit.http: allowlist, rate limit, retries, SQLite cache]
  H --> U[(World Bank / Eurostat APIs)]
  P --> X[mcpkit.search: BM25 catalogue index]
  T --> SH[mcpkit.shape: pages, token budget]
```

- **Server** (`mcpkit.server`): builds an `MCPServer` from the toolsets listed in the config.
- **Toolsets** (`mcp_open_data.toolsets`): the tools, resources and prompts for one source.
- **Providers** (`mcp_open_data.providers`): build URLs, parse responses, and turn upstream errors
  into actionable messages.
- **HTTP client** (`mcpkit.http`): host allowlist, 5 requests/s per host, retries on 429/5xx with
  backoff, catalogues cached for 7 days and data for 1 day.
- **Search** (`mcpkit.search`): ranks the World Bank and Eurostat catalogues locally, since neither
  API has full-text search.
- **Shaping** (`mcpkit.shape`): paging and the per-call token budget.

Design decisions and the request path are in [docs/architecture.md](docs/architecture.md).

## Quickstart (development)

Requires Python 3.11+ and uv; Docker and Node.js are optional.

```bash
git clone https://github.com/MAJIIDMN/mcp-open-data && cd mcp-open-data
cp .env.example .env
make setup        # uv sync with dev tools and the llm extra
make lint test    # offline: replays tests/fixtures
make eval         # scripted agent on evals/tasks.yaml, writes runs/<stamp>_scripted/
make tools        # list tools, resources and prompts
make inspect      # MCP Inspector against the stdio server (needs Node.js)
```

`make test` output:

```text
86 passed in 5.05s
```

## Configuration

| File or variable | Purpose |
|---|---|
| `configs/default.yaml` | Toolsets, server instructions, output token budget |
| `configs/offline.yaml` | Extends the default and replays `tests/fixtures` instead of calling the APIs |
| `MCPKIT_CACHE_DIR` | HTTP cache location (default: the user cache dir) |
| `configs/paid.yaml`, `configs/paid-offline.yaml` | Pay-per-call mode on Base Sepolia, and the same with recorded data and the offline facilitator |
| `MCPKIT_PAY_TO`, `MCPKIT_WALLET_KEY` | Address that receives payments; testnet key that `mcpkit pay` pays from |
| `MCPKIT_LLM_BASE_URL`, `MCPKIT_LLM_MODEL`, `MCPKIT_LLM_API_KEY` | OpenAI-compatible endpoint for the `openai_compat` agent: Ollama locally, or NVIDIA NIM with an `nvapi-` key |

`uvx mcp-open-data` uses `default_config()` in `src/mcp_open_data/config.py`, which a test keeps
equal to `configs/default.yaml`; pass `--config` to use a YAML file instead. Toolsets, agents and checkers are chosen by name in YAML (`{impl: worldbank}`), and `plugins:`
imports project modules that register more of them.

## Pay per call (x402)

Paid mode charges AI agents per data call in testnet USDC with [x402](https://docs.x402.org), the
protocol that revives HTTP 402. Discovery tools (`wb_search_indicators`, `wb_list_countries`,
`eurostat_search_datasets`, `eurostat_describe_dataset`) stay free; `wb_get_indicator_data`,
`wb_compare_countries` and `eurostat_get_data` cost $0.001 each ([`configs/paid.yaml`](configs/paid.yaml)).
Base Sepolia testnet only.

```bash
uv sync --extra payments
make demo-paid      # offline: recorded data, a throwaway key, signatures checked, nothing settles
```

The flow follows the x402 MCP transport. An unpaid call to a paid tool returns `isError` with the
price as structured content. The client signs an EIP-3009 USDC authorization, sends it in the
request's `_meta["x402/payment"]`, and the server verifies it with a facilitator, runs the tool, and
settles only if the tool succeeded. The receipt comes back in `_meta["x402/payment-response"]`.
Paid tools also advertise their price in `tools/list` under `_meta["x402/price"]`.

`mcpkit.payments.wallet.Wallet` is the buying side for other agents: it pays only allow-listed
payees, on allowed networks and assets, under per-call, total and daily caps that code enforces
whatever the model asks for, and reserves spend under a lock so parallel agents cannot overspend.

| Check (tests/integration/test_payments.py) | Result |
|---|---|
| Unpaid call to a paid tool | Payment requirements, no data |
| Paid call | Data plus a settlement receipt |
| Replayed payment (same signed authorization) | Rejected: `nonce_already_used` |
| Tampered amount | Rejected, nothing settled |
| Tool fails after a valid payment | Not settled, wallet not charged |
| Price above the per-call cap, total or daily cap reached, unknown payee or network | Refused before signing |

On testnet with real settlement:

```bash
# server: MCPKIT_PAY_TO=<your address> in .env
make serve-paid
# client: MCPKIT_WALLET_KEY=<testnet key funded at faucet.circle.com>
uv run mcpkit pay wb_compare_countries --url http://127.0.0.1:8000/mcp \
  -a '{"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN", "VNM", "THA"], "year": 2020}'
```

The public facilitator at `x402.org/facilitator` pays the settlement gas, so neither wallet needs
ETH. The `local` facilitator used in tests checks signature, payee, amount, validity window and
nonce reuse, but not the payer's balance.

## Data

| Source | Key | License |
|---|---|---|
| [World Bank Indicators API v2](https://datahelpdesk.worldbank.org/knowledgebase/articles/889392) | none | CC BY 4.0 for most series ([terms](https://datacatalog.worldbank.org/public-licenses)) |
| [Eurostat dissemination API](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-getting-started/api) | none | Free reuse with acknowledgement ([copyright notice](https://ec.europa.eu/eurostat/help/copyright-notice)) |

Every data result includes `license` and `attribution`. Recorded responses for tests live in
`tests/fixtures/` (about 700 KB, catalogues trimmed); `make data` re-records them from the live
APIs. See [data/README.md](data/README.md).

## Evaluation

| Metric | Definition |
|---|---|
| Task success rate | Tasks whose final answer passes the task's checker (`exact`, `numeric` with relative tolerance, or `set`) |
| Tool calls per task | Mean number of tool calls, failed ones included |
| Tool error rate | Calls that returned `isError: true` divided by all calls |
| Task latency p50 / p95 | Wall-clock time per task |
| Output tokens per call | Characters of tool output divided by 4, overall and per tool |

```bash
make eval                                     # scripted baseline, offline
uv run mcpkit eval -c configs/default.yaml -t evals/tasks.yaml \
  --agent openai_compat --model nvidia/nemotron-3-ultra-550b-a55b   # live APIs
```

Each run writes `summary.md`, `summary.json` and `results.jsonl` (one line per task with every
call) under `runs/`. `--min-success 0.9` makes the command exit 1 below that rate, for CI gates.
Expected answers in `evals/tasks.yaml` were read from the recorded API responses.

## Repo structure

```text
src/mcpkit/            generic: registry, config, http, shape, search, jsonstat, server, agents, evals, cli
src/mcp_open_data/     World Bank and Eurostat providers and toolsets, packaged config, mcp-open-data CLI
configs/               default.yaml (live), offline.yaml (replay)
evals/tasks.yaml       12 tasks with plans for the scripted agent
scripts/               record_fixtures.py (make data)
tests/                 unit/, integration/, fixtures/ (recorded responses)
docs/                  architecture, reuse guide, adding a data source
```

## Development

```bash
uv run pre-commit install
make format lint test eval
```

To add a data source, copy `src/mcp_open_data/toolsets/_template.py` and follow
[docs/adding-a-provider.md](docs/adding-a-provider.md). Contribution rules are in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Limitations

- Model results come from 12 tasks and one run per model, so a single task moves the rate by 8 points.
- Search is keyword-based (BM25), so synonyms the catalogue does not use are missed. For example,
  "co2 emissions" ranks a firm-level indicator (`IC.FRM.CO2.ZS`) above total emissions.
- `eurostat_describe_dataset` reads codes from the latest period only, and very large Eurostat
  selections are refused with a request to add filters.
- HTTP mode has no authentication. It is meant for localhost; do not expose it publicly.
- Upstream text (indicator names and notes) is cleaned and length-capped, but it is still
  third-party content that a client should treat as data, not instructions.
- The `openai_compat` agent sends prompts and tool results to whatever `MCPKIT_LLM_BASE_URL` names.
  The default is a local Ollama server; pointing it at a hosted API sends the data there and may cost money.
- Rate limits of both APIs are undocumented; the client stays at 5 requests/s per host.

## Roadmap

- [x] Tools tested in-process, over stdio and HTTP, and with the MCP Inspector CLI (2.17.0)
- [ ] Tried in Claude Desktop
- [x] Seven tools, caching, retries, actionable errors, tests, documentation
- [x] Streamable HTTP transport and Docker image
- [x] Eval with hosted models through `openai_compat` (NVIDIA NIM free tier)
- [ ] Grow the eval set to 30 to 50 tasks; run a local model through Ollama
- [ ] Compare granular and coarse tool designs on success rate
- [ ] Publish to PyPI and list in the MCP Registry
- [x] Pay-per-call mode with x402 (testnet USDC) and a capped buyer wallet
- [ ] OAuth for remote mode; demo video

## Related projects

- `agents/data-analyst-agent` will use this server as its open-data tool.

## License

MIT for the code. Data returned by the tools stays under the source's terms: CC BY 4.0 for most
World Bank series and Eurostat's reuse policy, both requiring attribution.
