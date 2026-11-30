"""Entry points: the stdio server as a real subprocess, and the mcpkit commands."""

import os
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from typer.testing import CliRunner

from mcp_open_data.config import default_config
from mcpkit.cli import app
from mcpkit.config import load_config

ROOT = Path(__file__).resolve().parents[2]
OFFLINE = ROOT / "configs" / "offline.yaml"
# CI sets FORCE_COLOR and GITHUB_ACTIONS; Rich then colours and wraps the error text.
runner = CliRunner(env={"FORCE_COLOR": None, "GITHUB_ACTIONS": None, "NO_COLOR": "1", "COLUMNS": "200"})


def test_packaged_config_matches_configs_default():
    assert load_config(ROOT / "configs" / "default.yaml") == default_config()


@pytest.mark.anyio
async def test_stdio_server_subprocess_answers_tool_calls():
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_open_data.cli", "--config", str(OFFLINE)],
        env=env,
        cwd=str(ROOT),
    )
    async with Client(params) as client:
        names = [t.name for t in (await client.list_tools()).tools]
        result = await client.call_tool(
            "wb_compare_countries",
            {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN", "VNM", "THA"], "year": 2020},
        )
    assert len(names) == 7
    assert result.structured_content["rows"][0]["country_iso3"] == "THA"


def test_tools_command_lists_everything():
    result = runner.invoke(app, ["tools", "-c", str(OFFLINE)])
    assert result.exit_code == 0, result.output
    assert "wb_search_indicators" in result.output and "eurostat_get_data" in result.output
    assert "worldbank://indicator/{indicator_id}" in result.output and "compare_countries" in result.output


def test_eval_command_writes_run_and_gates_on_success(tmp_path):
    args = ["eval", "-c", str(OFFLINE), "-t", str(ROOT / "evals" / "tasks.yaml"), "--out", str(tmp_path)]
    result = runner.invoke(app, [*args, "--min-success", "1.0"])
    assert result.exit_code == 0, result.output
    assert "| Task success rate | 100.0% |" in result.output
    assert len(list(tmp_path.iterdir())) == 1


def test_serve_refuses_public_bind_without_allowlist():
    result = runner.invoke(app, ["serve", "-c", str(OFFLINE), "--transport", "http", "--host", "0.0.0.0"])
    assert result.exit_code != 0 and "allowed-host" in result.output
