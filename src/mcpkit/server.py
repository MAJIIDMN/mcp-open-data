"""Build an MCPServer from configured toolsets and run it over stdio or Streamable HTTP."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Literal, Protocol

import httpx2
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

import mcpkit
from mcpkit.config import ServerConfig
from mcpkit.http import HttpClient
from mcpkit.registry import TOOLSETS

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class ToolContext:
    """What toolsets share: one HTTP client (opened on first use) and the output budget."""

    def __init__(self, make_http: Callable[[], HttpClient], budget_tokens: int):
        self._make_http = make_http
        self._http: HttpClient | None = None
        self._sessions = 0
        self.budget_tokens = budget_tokens

    @property
    def http(self) -> HttpClient:
        if self._http is None:
            self._http = self._make_http()
        return self._http

    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[None]:
        # In-process clients run the lifespan once per connection, HTTP once per app.
        self._sessions += 1
        try:
            yield
        finally:
            self._sessions -= 1
            if self._sessions == 0 and self._http is not None:
                await self._http.aclose()
                self._http = None


class ToolSet(Protocol):
    """A group of tools, resources and prompts for one upstream source."""

    name: str
    hosts: frozenset[str]

    def register(self, server: MCPServer, ctx: ToolContext) -> None: ...


def build_server(
    config: ServerConfig, transport: httpx2.AsyncBaseTransport | None = None
) -> tuple[MCPServer, ToolContext]:
    toolsets: list[ToolSet] = [TOOLSETS.create(spec) for spec in config.toolsets]
    names = [t.name for t in toolsets]
    if len(set(names)) != len(names):
        raise ValueError(f"Duplicate toolsets in config: {names}")
    hosts = frozenset().union(*(t.hosts for t in toolsets))
    ctx = ToolContext(lambda: HttpClient(config.http, hosts, transport), config.output_token_budget)

    @contextlib.asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[ToolContext]:
        async with ctx.session():
            yield ctx

    server = MCPServer(
        config.name,
        instructions=config.instructions or None,
        version=mcpkit.__version__,
        lifespan=lifespan,
        log_level=config.log_level,
    )
    for toolset in toolsets:
        toolset.register(server, ctx)
    if config.payments is not None:
        try:
            from mcpkit.payments.server import install_paywall
        except ImportError as e:
            raise ValueError("payments: needs the x402 extra; install mcp-open-data[payments].") from e
        install_paywall(server, config.payments)
    return server, ctx


def run(
    server: MCPServer,
    transport: Literal["stdio", "http"] = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    allowed_hosts: list[str] | None = None,
) -> None:
    if transport == "stdio":
        server.run()
        return
    security = None
    if allowed_hosts:
        origins = [f"{scheme}://{h}" for h in allowed_hosts for scheme in ("https", "http")]
        security = TransportSecuritySettings(allowed_hosts=allowed_hosts, allowed_origins=origins)
    elif host not in LOOPBACK:
        # The SDK only enables DNS-rebinding protection by itself for loopback hosts.
        raise ValueError(
            f"Binding to {host} needs an explicit --allowed-host (the Host header clients will send)."
        )
    server.run("streamable-http", host=host, port=port, transport_security=security)
