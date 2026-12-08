"""Requests beyond the page cap are refused instead of silently truncated."""

import httpx2
import pytest
from mcpkit.config import HttpConfig
from mcpkit.errors import InputError
from mcpkit.http import HttpClient

from mcp_open_data.providers.worldbank import WorldBank

pytestmark = pytest.mark.anyio


async def test_more_pages_than_the_cap_is_an_input_error():
    transport = httpx2.MockTransport(lambda r: httpx2.Response(200, json=[{"page": 1, "pages": 50}, []]))
    http = HttpClient(HttpConfig(cache=False), {"api.worldbank.org"}, transport=transport)
    with pytest.raises(InputError, match="spans 50 pages"):
        await WorldBank(lambda: http).countries()
