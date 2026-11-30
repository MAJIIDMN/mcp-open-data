import pytest
from mcp import Client

from mcpkit.config import HttpConfig, ServerConfig
from mcpkit.server import build_server, run
from tests.echo_toolset import echo_transport

pytestmark = pytest.mark.anyio


def config(**kw) -> ServerConfig:
    return ServerConfig(name="t", toolsets=[{"impl": "echo"}], http=HttpConfig(cache=False), **kw)


async def test_tool_is_listed_read_only_and_callable():
    server, _ = build_server(config(), transport=echo_transport())
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        assert [t.name for t in tools] == ["echo_fetch"]
        assert tools[0].annotations.read_only_hint is True
        result = await client.call_tool("echo_fetch", {"word": "hi"})
    assert not result.is_error
    assert result.structured_content == {"value": "hi", "requests": 1}


async def test_input_error_reaches_the_model_as_is_error():
    server, _ = build_server(config(), transport=echo_transport())
    async with Client(server) as client:
        result = await client.call_tool("echo_fetch", {"word": ""})
    assert result.is_error
    assert "pass e.g. 'hello'" in result.content[0].text


async def test_http_client_is_closed_after_last_session_and_reopened():
    server, ctx = build_server(config(), transport=echo_transport())
    async with Client(server) as client:
        await client.call_tool("echo_fetch", {"word": "a"})
    assert ctx._http is None
    async with Client(server) as client:
        result = await client.call_tool("echo_fetch", {"word": "b"})
    assert result.structured_content["value"] == "b"


def test_duplicate_toolsets_are_rejected():
    with pytest.raises(ValueError, match="Duplicate"):
        build_server(ServerConfig(toolsets=[{"impl": "echo"}, {"impl": "echo"}]))


def test_public_bind_requires_allowed_hosts():
    server, _ = build_server(config())
    with pytest.raises(ValueError, match="allowed-host"):
        run(server, "http", host="0.0.0.0")
