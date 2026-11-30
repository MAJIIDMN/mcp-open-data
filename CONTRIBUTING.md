# Contributing

Thanks for helping. Bug reports, new data sources and better tool descriptions are all welcome.

## Setup

```bash
git clone https://github.com/MAJIIDMN/mcp-open-data && cd mcp-open-data
make setup            # uv sync with dev tools and the llm extra
uv run pre-commit install
make lint test eval   # all offline
```

## Pull requests

- One change per pull request, with tests. `make lint test eval` must pass.
- Commit messages follow Conventional Commits: `feat(eurostat): add dataset search filters`.
- New data source: follow [docs/adding-a-provider.md](docs/adding-a-provider.md).
- Tool changes affect how models behave. Say in the description how you checked the new wording or
  schema (for example a run of `mcpkit eval --agent openai_compat` against a local model).
- Do not commit API keys, `.env` files, or recorded responses that contain personal data.

## Reporting a bug

Open an issue with the tool name, the arguments, what you expected, and what came back. For a wrong
number, include the upstream URL so it can be checked against the source.
