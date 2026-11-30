"""The shipped task set passes with the scripted agent on recorded data."""

from pathlib import Path

import pytest

from mcpkit.config import load_config
from mcpkit.evals.harness import load_tasks, run_tasks, summarise, write_run
from mcpkit.registry import AGENTS
from mcpkit.server import build_server

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[2]


async def test_scripted_agent_solves_every_task(tmp_path):
    config = load_config(ROOT / "configs" / "offline.yaml")
    config.http.fixtures_dir = str(ROOT / "tests" / "fixtures")
    server, _ = build_server(config)
    tasks = load_tasks(ROOT / "evals" / "tasks.yaml")
    results = await run_tasks(server, AGENTS.create("scripted"), tasks)
    failed = [(r.task_id, r.answer, r.expected, r.error) for r in results if not r.success]
    assert failed == []
    summary = summarise("scripted", results)
    assert summary.tasks == len(tasks) >= 10 and summary.tool_error_rate == 0
    out = write_run(tmp_path, summary, results)
    assert {p.name for p in out.iterdir()} == {"summary.json", "summary.md", "results.jsonl"}
