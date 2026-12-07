# Architecture

`mcp-open-data` is two packages in one distribution:

- `mcpkit`: generic pieces for any MCP server that wraps HTTP APIs, plus an agent eval harness.
- `mcp_open_data`: the World Bank and Eurostat toolsets built on it.

```mermaid
flowchart LR
  subgraph Serve
    C[MCP client] -->|stdio / Streamable HTTP| S[mcpkit.server]
    S --> T[Toolset: wb_* / eurostat_*]
    T --> P[Provider]
    P --> H[mcpkit.http: allowlist, rate limit, retries, cache]
    H --> U[(World Bank / Eurostat)]
    P --> X[mcpkit.search: catalogue index]
    T --> SH[mcpkit.shape: pages, token budget]
  end
  subgraph Evaluate
    K[evals/tasks.yaml] --> A[Agent: scripted / openai_compat]
    A -->|in-process MCP client| S
    A --> R[Checker] --> M[runs/.../summary.md]
  end
```

## Request path

1. The client calls a tool. The SDK validates arguments against the JSON Schema built from the
   function's type hints and rejects bad input before any code runs.
2. The toolset checks rules that span arguments (for example `last_periods` or `since`, not both)
   and calls its provider.
3. The provider checks every identifier that ends up in a URL (`mcpkit.security.check_code`), builds the URL from a fixed base and calls `HttpClient`. The client refuses any host
   outside the toolset's allowlist, waits for the per-host rate limiter (5 requests/s by default),
   retries transport errors and 429/5xx with exponential backoff (honouring `Retry-After`), and
   reads through a SQLite cache. Catalogues are cached for 7 days and data for 1 day.
4. The provider maps upstream error shapes to `InputError` (the model should change its arguments)
   or `UpstreamError` (try later). Both become `isError: true` results with the message intact.
5. The toolset shapes the answer: concise rows, a `page` envelope with `next_offset`, and a token
   budget (6,000 estimated tokens per call by default) with a note when it truncates.

## Modules

| Module | Responsibility |
|---|---|
| `mcpkit.registry` | Name to factory registries (`TOOLSETS`, `AGENTS`, `CHECKERS`); YAML picks implementations |
| `mcpkit.config` | `ServerConfig`, YAML `extends:` with deep merge, `plugins:` imported before validation |
| `mcpkit.http` | `HttpClient` over httpx2 + hishel + stamina + aiolimiter |
| `mcpkit.fixtures` | Record and replay upstream responses for tests and offline evals |
| `mcpkit.shape` | `paginate`, `PageInfo`, token estimates |
| `mcpkit.security` | Identifier validation and cleaning of untrusted upstream text |
| `mcpkit.search` | BM25 keyword index for catalogues without a search endpoint |
| `mcpkit.jsonstat` | JSON-stat 2.0 decoder |
| `mcpkit.server` | `build_server(config)` and `run()` for stdio or Streamable HTTP |
| `mcpkit.payments` | x402 paywall for priced tools, capped buyer wallet, offline facilitator (`payments` extra) |
| `mcpkit.agents` | `ToolSession`, `scripted` agent, `openai_compat` agent |
| `mcpkit.evals` | Checkers, harness, summary and report |
| `mcp_open_data.providers` | API clients for World Bank and Eurostat |
| `mcp_open_data.toolsets` | Tools, resources and prompts registered per source |

## Design decisions

- **Official SDK v2.** `mcp>=2.3,<3` with `MCPServer` speaks protocol revision 2026-07-28 and still
  serves 2025-11-25 clients. Tests use the SDK's in-process `Client`, so no ports or subprocesses
  are needed except in one stdio end-to-end test.
- **httpx2, not httpx.** The SDK already depends on httpx2. hishel, stamina and the fixture
  transport all work with it; respx does not, which is why tests use `MockTransport`.
- **Few workflow tools.** `wb_compare_countries` answers "who is highest" in one call instead of a
  fetch per country. Results default to concise and stay far below Claude Code's 25,000-token
  limit for MCP output.
- **Local search.** Neither API offers full-text search, so providers index their catalogue
  (1,498 WDI indicators and 7,616 Eurostat datasets and tables as of November 2026) with BM25.
- **Errors that say what to do next.** The World Bank returns errors as HTTP 200 bodies and Eurostat
  returns an empty dataset for a filter that matches nothing. Both become messages that name the
  tool to call to find valid values.
- **Untrusted text.** Indicator names and notes are third-party text. They are stripped of markup
  and invisible characters, length-capped, returned in data fields, and never placed in tool
  descriptions.
- **No paid APIs.** CI and `make eval` use the scripted agent on recorded data. The `openai_compat`
  agent targets a local OpenAI-compatible server such as Ollama.
- **Transport defaults.** stdio by default. HTTP binds to 127.0.0.1, where the SDK applies DNS
  rebinding protection; binding anywhere else requires an explicit `--allowed-host`. There is no
  auth yet, so HTTP mode is for local use.
- **Payments wrap the server, not the tools.** `install_paywall` replaces `call_tool` and
  `list_tools` on the built `MCPServer` and leaves toolsets unaware of prices, so any toolset can be
  sold through config alone. Verification and settlement reuse x402's SDK-agnostic MCP wrapper
  (`x402.mcp.server_async`); the x402 `mcp` extra itself pins `mcp<2`, so it is not installed.
  Facilitator initialisation is lazy, because asking a hosted facilitator what it supports is a
  network call. A tool that fails is never settled.
