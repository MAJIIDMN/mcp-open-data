"""The provider template stays a working starting point."""

import httpx2
import pytest
from mcp import Client

import mcp_open_data.toolsets._template  # noqa: F401
from mcpkit.config import HttpConfig, ServerConfig
from mcpkit.server import build_server

pytestmark = pytest.mark.anyio


async def test_template_toolset_serves_its_tool():
    transport = httpx2.MockTransport(
        lambda r: httpx2.Response(200, json={"items": [{"id": 1, "name": "Rain <b>fall</b>"}]})
    )
    config = ServerConfig(toolsets=[{"impl": "template", "page_size": 5}], http=HttpConfig(cache=False))
    server, _ = build_server(config, transport=transport)
    async with Client(server) as client:
        ok = await client.call_tool("template_search_items", {"query": "rain"})
        bad = await client.call_tool("template_search_items", {"query": "rain; DROP"})
    assert ok.structured_content["items"] == [{"id": "1", "name": "Rain fall"}]
    assert bad.is_error
