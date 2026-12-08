"""`mcp-open-data`: the server entry point used by `uvx mcp-open-data` and MCP host configs."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from mcpkit.cli import serve_config
from mcpkit.config import load_config

from mcp_open_data.config import default_config

app = typer.Typer(add_completion=False)


@app.command()
def serve(
    transport: Annotated[str, typer.Option(help="stdio (default, for desktop hosts) or http.")] = "stdio",
    host: Annotated[str, typer.Option(help="HTTP bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="HTTP port; the endpoint is /mcp.")] = 8000,
    allowed_host: Annotated[
        list[str] | None, typer.Option(help="Host header to accept when binding off loopback.")
    ] = None,
    config: Annotated[Path | None, typer.Option(exists=True, dir_okay=False, help="Override config.")] = None,
) -> None:
    """MCP server for World Bank and Eurostat open data."""
    serve_config(load_config(config) if config else default_config(), transport, host, port, allowed_host)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
