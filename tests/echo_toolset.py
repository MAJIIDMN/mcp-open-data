"""A one-tool toolset over a mocked upstream, shared by server and agent tests."""

import httpx2
from mcp.server import MCPServer
from pydantic import BaseModel

from mcpkit.errors import InputError
from mcpkit.registry import TOOLSETS, NoParams
from mcpkit.server import READ_ONLY, ToolContext

HOST = "api.example.org"


class Echo(BaseModel):
    value: str
    requests: int


class EchoToolSet:
    name = "echo"
    hosts = frozenset({HOST})

    def register(self, server: MCPServer, ctx: ToolContext) -> None:
        async def echo_fetch(word: str) -> Echo:
            """Fetch a word back from the test upstream."""
            if not word:
                raise InputError("word must not be empty; pass e.g. 'hello'.")
            data = await ctx.http.get_json(f"https://{HOST}/echo", {"w": word})
            return Echo(value=data["w"], requests=ctx.http.requests_sent)

        server.add_tool(echo_fetch, annotations=READ_ONLY)


def echo_transport() -> httpx2.MockTransport:
    return httpx2.MockTransport(lambda r: httpx2.Response(200, json={"w": r.url.params["w"]}))


if "echo" not in TOOLSETS._entries:
    TOOLSETS.register("echo", params=NoParams)(lambda params: EchoToolSet())
