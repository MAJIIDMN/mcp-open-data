"""Record the upstream responses that tests and the offline eval replay.

Runs every scenario below plus the scripted plan of every task in evals/tasks.yaml against the live APIs and
stores the responses in tests/fixtures/. Large catalogues are trimmed to a few hundred entries so
the repository stays small.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import anyio
import httpx2
from mcp import Client

from mcpkit.agents.base import ToolSession
from mcpkit.agents.scripted import ScriptedAgent
from mcpkit.config import load_config
from mcpkit.evals.harness import load_tasks
from mcpkit.fixtures import RecordingTransport
from mcpkit.server import build_server

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
TASKS = ROOT / "evals" / "tasks.yaml"

SCENARIOS: list[tuple[str, dict]] = [
    ("wb_search_indicators", {"query": "gdp per capita"}),
    ("wb_list_countries", {}),
    (
        "wb_get_indicator_data",
        {"indicator_id": "SP.POP.TOTL", "countries": ["IDN", "DEU"], "start_year": 2021, "end_year": 2023},
    ),
    ("wb_get_indicator_data", {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN"]}),
    ("wb_get_indicator_data", {"indicator_id": "NOT.REAL", "countries": ["IDN"]}),
    (
        "wb_get_indicator_data",
        {
            "indicator_id": "SI.POV.GINI",
            "countries": ["DEU", "IDN"],
            "start_year": 2023,
            "end_year": 2025,
            "include_missing": True,
        },
    ),
    (
        "wb_compare_countries",
        {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN", "VNM", "THA"], "year": 2020},
    ),
    ("wb_compare_countries", {"indicator_id": "SI.POV.GINI", "countries": ["IDN", "DEU", "BRA"]}),
    ("eurostat_search_datasets", {"query": "gdp per capita"}),
    ("eurostat_describe_dataset", {"code": "nama_10_pc"}),
    (
        "eurostat_get_data",
        {
            "code": "nama_10_pc",
            "filters": {"geo": ["DE", "FR"], "unit": ["CP_EUR_HAB"], "na_item": ["B1GQ"]},
            "since": "2022",
        },
    ),
    ("eurostat_get_data", {"code": "nama_10_pc", "filters": {"geo": ["ZZ"]}, "last_periods": 1}),
    ("eurostat_get_data", {"code": "nama_10_pc", "filters": {"foo": ["bar"]}, "last_periods": 1}),
    ("eurostat_get_data", {"code": "notadataset", "filters": {"geo": ["DE"]}}),
]

RESOURCES = ["worldbank://indicator/NY.GDP.PCAP.CD"]

KEEP_WORDS = (
    "gdp",
    "population",
    "life expectancy",
    "co2",
    "internet",
    "inflation",
    "unemployment",
    "electricity",
    "gini",
    "literacy",
    "poverty",
    "mortality",
    "forest",
    "exports",
)


def trim(request: httpx2.Request, body: bytes) -> bytes:
    if request.url.path.endswith("/indicator") and "source" in request.url.path:
        meta, rows = json.loads(body)
        rows = [r for r in rows if any(w in r["name"].lower() for w in KEEP_WORDS)]
        for r in rows:
            r["sourceNote"] = r.get("sourceNote", "")[:200]
        meta.update(total=len(rows), pages=1)
        return json.dumps([meta, rows]).encode()
    if request.url.path.endswith("/catalogue/toc/txt"):
        lines = body.decode().splitlines()
        datasets = [
            line for line in lines[1:] if '"dataset"' in line and any(w in line.lower() for w in KEEP_WORDS)
        ]
        keep = [lines[0], *datasets[:400]]
        return ("\n".join(keep) + "\n").encode()
    return body


async def main() -> int:
    config = load_config(ROOT / "configs" / "default.yaml")
    if FIXTURES.exists():
        shutil.rmtree(FIXTURES)
    config.http.cache = False
    recorder = RecordingTransport(httpx2.AsyncHTTPTransport(), FIXTURES, trim)
    server, _ = build_server(config, transport=recorder)
    async with Client(server) as client:
        for tool, args in SCENARIOS:
            result = await client.call_tool(tool, args)
            status = "error" if result.is_error else "ok"
            print(f"{status:5} {tool} {json.dumps(args)}")
        agent = ScriptedAgent()
        for task in load_tasks(TASKS):
            trajectory = await agent.run(task, ToolSession(client))
            print(
                f"{'error' if trajectory.error else 'ok':5} task {task.id}: {trajectory.answer!r} {trajectory.error or ''}"
            )
        for uri in RESOURCES:
            await client.read_resource(uri)
            print(f"ok    read {uri}")
    print(f"Saved {len(set(recorder.saved))} responses to {FIXTURES.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(anyio.run(main))
