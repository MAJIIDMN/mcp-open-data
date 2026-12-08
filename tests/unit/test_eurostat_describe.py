"""A dataset too large to describe whole can be described through a filter."""

import httpx2
import pytest
from mcp import Client
from mcpkit.config import HttpConfig, ServerConfig
from mcpkit.server import build_server

import mcp_open_data.toolsets  # noqa: F401

pytestmark = pytest.mark.anyio

SMALL = {
    "class": "dataset",
    "label": "GDP",
    "id": ["geo", "time"],
    "size": [1, 1],
    "dimension": {
        "geo": {"label": "Geo", "category": {"index": {"DE": 0}, "label": {"DE": "Germany"}}},
        "time": {"label": "Time", "category": {"index": {"2023": 0}}},
    },
    "value": [1.0],
}


def handler(request: httpx2.Request) -> httpx2.Response:
    if "geo" not in request.url.params:
        return httpx2.Response(413, json={"error": [{"label": "too large"}]})
    return httpx2.Response(200, json=SMALL)


async def test_describe_accepts_filters_for_large_datasets():
    config = ServerConfig(toolsets=[{"impl": "eurostat"}], http=HttpConfig(cache=False))
    server, _ = build_server(config, transport=httpx2.MockTransport(handler))
    async with Client(server) as client:
        whole = await client.call_tool("eurostat_describe_dataset", {"code": "big_ds"})
        narrowed = await client.call_tool(
            "eurostat_describe_dataset", {"code": "big_ds", "filters": {"geo": ["DE"]}}
        )
    assert whole.is_error and "Add filters" in whole.content[0].text
    assert narrowed.structured_content["dimensions"][0]["codes"] == {"DE": "Germany"}
