# Reusing `mcpkit` for another agent project

`mcpkit` holds everything that is not about open data. Another project, such as
`data-analyst-agent`, depends on this package and adds its own toolsets, agents or checkers through
the registries.

## Generic vs project-specific

| Location | Contents | In a new project |
|---|---|---|
| `src/mcpkit/` | Registry, config, HTTP client, shaping, search, JSON-stat decoder, server, agents, evals, CLI | Keep; depend on a tagged release |
| `src/mcp_open_data/` | World Bank and Eurostat toolsets | Replace with your toolsets |
| `configs/` | Server configs | Rewrite: list your toolsets and `plugins` |
| `evals/tasks.yaml`, `tests/fixtures/` | Tasks and recorded responses | Replace |
| `scripts/record_fixtures.py` | Fixture recorder | Change `SCENARIOS` and `trim` |

The rule: no domain logic in `src/mcpkit/`. If a change helps every project (say, POST support in
`HttpClient`), it belongs in `mcpkit` with tests and a new tag. Otherwise it lives in the project
package and loads through `plugins`.

## Depending on mcpkit

```toml
[project]
dependencies = ["mcp-open-data"]

[tool.uv.sources]
mcp-open-data = { git = "ssh://git@github.com/MAJIIDMN/mcp-open-data", tag = "v0.1.0" }
```

## Adding pieces through the registries

| Registry | Interface | Built in |
|---|---|---|
| `TOOLSETS` | `name`, `hosts`, `register(server, ctx)` | `worldbank`, `eurostat` |
| `AGENTS` | `name`, `async run(task, session) -> Trajectory` | `scripted`, `openai_compat` (set `system_prompt` for your domain) |
| `CHECKERS` | `check(answer, expected) -> bool` | `exact`, `numeric`, `set` |

Register with a params model; YAML passes the params and unknown keys are rejected:

```python
from pydantic import BaseModel

from mcpkit.registry import CHECKERS


class WithinParams(BaseModel):
    abs_tol: float = 0.5


class Within:
    def __init__(self, params: WithinParams):
        self.abs_tol = params.abs_tol

    def check(self, answer, expected) -> bool:
        return answer is not None and abs(float(answer) - float(expected)) <= self.abs_tol


CHECKERS.register("within", params=WithinParams)(Within)
```

A task then uses `checker: {impl: within, abs_tol: 0.1}`. The module must be imported before the
config or tasks load: list it in `plugins:`.

## A new toolset

Start from [`src/mcp_open_data/toolsets/_template.py`](../src/mcp_open_data/toolsets/_template.py)
and follow [adding-a-provider.md](adding-a-provider.md).
