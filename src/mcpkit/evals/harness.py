"""Run tasks through an agent against an MCP server and summarise the metrics."""

from __future__ import annotations

import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from mcp import Client
from mcp.server import MCPServer
from pydantic import BaseModel

from mcpkit.agents.base import Agent, ToolSession
from mcpkit.registry import CHECKERS
from mcpkit.schemas import Task, TaskResult, Trajectory


class Summary(BaseModel):
    agent: str
    tasks: int
    success_rate: float
    tool_calls_per_task: float
    tool_error_rate: float
    latency_p50_ms: float
    latency_p95_ms: float
    output_tokens_per_call: float
    per_tool: dict[str, dict[str, float]]


def load_tasks(path: str | Path) -> list[Task]:
    tasks = [Task.model_validate(t) for t in yaml.safe_load(Path(path).read_text()) or []]
    ids = [t.id for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate task ids in {path}")
    return tasks


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


async def run_tasks(server: MCPServer, agent: Agent, tasks: list[Task]) -> list[TaskResult]:
    results = []
    async with Client(server) as client:
        for task in tasks:
            session = ToolSession(client)
            start = time.perf_counter()
            try:
                trajectory = await agent.run(task, session)
            except Exception as e:  # an agent crash fails the task, not the run
                trajectory = Trajectory(calls=session.calls, error=f"{type(e).__name__}: {e}")
            latency = (time.perf_counter() - start) * 1000
            checker = CHECKERS.create(task.checker)
            success = trajectory.error is None and checker.check(trajectory.answer, task.expected)
            results.append(
                TaskResult(
                    task_id=task.id,
                    success=success,
                    answer=trajectory.answer,
                    expected=task.expected,
                    calls=len(trajectory.calls),
                    tool_errors=sum(c.is_error for c in trajectory.calls),
                    latency_ms=round(latency, 2),
                    output_tokens=sum(c.output_tokens for c in trajectory.calls),
                    error=trajectory.error,
                    trace=trajectory.calls,
                )
            )
    return results


def summarise(agent: str, results: list[TaskResult]) -> Summary:
    calls = [c for r in results for c in r.trace]
    per_tool: dict[str, dict[str, float]] = {}
    for name in sorted({c.tool for c in calls}):
        mine = [c for c in calls if c.tool == name]
        per_tool[name] = {
            "calls": len(mine),
            "error_rate": round(sum(c.is_error for c in mine) / len(mine), 3),
            "latency_p50_ms": round(_percentile([c.latency_ms for c in mine], 0.5), 2),
            "output_tokens_mean": round(statistics.mean(c.output_tokens for c in mine), 1),
        }
    n = len(results) or 1
    return Summary(
        agent=agent,
        tasks=len(results),
        success_rate=round(sum(r.success for r in results) / n, 3),
        tool_calls_per_task=round(sum(r.calls for r in results) / n, 2),
        tool_error_rate=round(sum(c.is_error for c in calls) / len(calls), 3) if calls else 0.0,
        latency_p50_ms=round(_percentile([r.latency_ms for r in results], 0.5), 2),
        latency_p95_ms=round(_percentile([r.latency_ms for r in results], 0.95), 2),
        output_tokens_per_call=round(statistics.mean(c.output_tokens for c in calls), 1) if calls else 0.0,
        per_tool=per_tool,
    )


def render_markdown(summary: Summary, results: list[TaskResult]) -> str:
    lines = [
        f"# Eval: {summary.agent} agent, {summary.tasks} tasks",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Task success rate | {summary.success_rate:.1%} |",
        f"| Tool calls per task | {summary.tool_calls_per_task} |",
        f"| Tool error rate | {summary.tool_error_rate:.1%} |",
        f"| Task latency p50 / p95 (ms) | {summary.latency_p50_ms} / {summary.latency_p95_ms} |",
        f"| Output tokens per call (est.) | {summary.output_tokens_per_call} |",
        "",
        "| Tool | Calls | Error rate | Latency p50 (ms) | Output tokens (mean) |",
        "|---|---|---|---|---|",
    ]
    for name, m in summary.per_tool.items():
        cells = [
            f"`{name}`",
            f"{m['calls']:.0f}",
            f"{m['error_rate']:.1%}",
            m["latency_p50_ms"],
            m["output_tokens_mean"],
        ]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    failed = [r for r in results if not r.success]
    if failed:
        lines += ["", "## Failed tasks", ""]
        for r in failed:
            lines.append(
                f"- `{r.task_id}`: answer {r.answer!r}, expected {r.expected!r}. {r.error or ''}".rstrip()
            )
    return "\n".join(lines) + "\n"


def write_run(out_root: str | Path, summary: Summary, results: list[TaskResult]) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = Path(out_root) / f"{stamp}_{summary.agent}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(summary.model_dump_json(indent=2) + "\n")
    (out / "summary.md").write_text(render_markdown(summary, results))
    with (out / "results.jsonl").open("w") as f:
        for r in results:
            row: dict[str, Any] = r.model_dump()
            row["calls_detail"] = [c.model_dump(exclude={"text", "structured"}) for c in r.trace]
            f.write(json.dumps(row, default=str) + "\n")
    return out
