"""Agent interface and the recording tool session agents call tools through."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Protocol

from mcp import Client

from mcpkit.schemas import Task, ToolCallRecord, Trajectory
from mcpkit.shape import estimate_tokens


class ToolSession:
    """Calls tools on a connected MCP client and records each call for the metrics."""

    def __init__(self, client: Client):
        self.client = client
        self.calls: list[ToolCallRecord] = []

    async def list_tools(self) -> list[Any]:
        return list((await self.client.list_tools()).tools)

    async def call(self, tool: str, args: dict[str, Any]) -> ToolCallRecord:
        start = time.perf_counter()
        result = await self.client.call_tool(tool, args)
        latency = (time.perf_counter() - start) * 1000
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        record = ToolCallRecord(
            tool=tool,
            args=args,
            is_error=bool(result.is_error),
            latency_ms=round(latency, 2),
            output_tokens=estimate_tokens(text) if text else 0,
            text=text,
            structured=result.structured_content,
        )
        self.calls.append(record)
        return record


class Agent(Protocol):
    name: str

    async def run(self, task: Task, session: ToolSession) -> Trajectory: ...


_STEP_REF = re.compile(r"^\$(\d+)\.(.+)$")


def resolve_path(data: Any, path: str) -> Any:
    """Follow a dotted path ('rows.0.country_iso3', 'rows.*.iso3') through dicts and lists."""
    current = data
    parts = path.split(".")
    for i, part in enumerate(parts):
        if part == "*":
            rest = ".".join(parts[i + 1 :])
            return [resolve_path(item, rest) if rest else item for item in current]
        if isinstance(current, list):
            current = current[int(part)]
        elif isinstance(current, dict):
            current = current[part]
        else:
            raise KeyError(f"Cannot follow {part!r} in {path!r}")
    return current


def fill_refs(value: Any, results: list[dict[str, Any] | None]) -> Any:
    """Replace '$<step>.<path>' strings with values from earlier structured results."""
    if isinstance(value, str) and (match := _STEP_REF.match(value)):
        source = results[int(match.group(1))]
        if source is None:
            raise KeyError(f"Step {match.group(1)} returned no structured result")
        return resolve_path(source, match.group(2))
    if isinstance(value, dict):
        return {k: fill_refs(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [fill_refs(v, results) for v in value]
    return value


def short_json(value: Any) -> str:
    return json.dumps(value, default=str)[:200]
