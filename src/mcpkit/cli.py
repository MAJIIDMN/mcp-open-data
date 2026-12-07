"""`mcpkit`: serve any configured toolsets, list their tools, and run evals."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import anyio
import typer

from mcpkit.config import ServerConfig, load_config

app = typer.Typer(no_args_is_help=True, add_completion=False)
ConfigOpt = Annotated[Path, typer.Option("--config", "-c", exists=True, dir_okay=False, help="YAML config.")]


def quiet_http_logs() -> None:
    for name in ("httpx2", "httpcore2", "hishel"):
        logging.getLogger(name).setLevel(logging.WARNING)


def serve_config(
    config: ServerConfig,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    allowed_host: list[str] | None = None,
) -> None:
    from mcpkit.server import build_server, run

    quiet_http_logs()
    server, _ = build_server(config)
    try:
        run(server, "http" if transport == "http" else "stdio", host, port, allowed_host or None)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e


@app.command()
def serve(
    config: ConfigOpt,
    transport: Annotated[str, typer.Option(help="stdio or http (Streamable HTTP at /mcp).")] = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    allowed_host: Annotated[
        list[str] | None, typer.Option(help="Host header to accept off loopback.")
    ] = None,
) -> None:
    """Run the MCP server described by CONFIG."""
    serve_config(load_config(config), transport, host, port, allowed_host)


@app.command()
def tools(config: ConfigOpt) -> None:
    """Print the tools, resources and prompts CONFIG exposes."""
    from mcp import Client

    from mcpkit.server import build_server

    async def main() -> None:
        server, _ = build_server(load_config(config))
        async with Client(server) as client:
            for tool in (await client.list_tools()).tools:
                summary = (tool.description or "").strip().splitlines()[0]
                typer.echo(f"tool      {tool.name:28} {summary}")
            for template in (await client.list_resource_templates()).resource_templates:
                typer.echo(f"resource  {template.uri_template}")
            for prompt in (await client.list_prompts()).prompts:
                typer.echo(f"prompt    {prompt.name:28} {prompt.description or ''}")

    anyio.run(main)


@app.command("eval")
def run_eval(
    config: ConfigOpt,
    tasks: Annotated[Path, typer.Option("--tasks", "-t", exists=True, dir_okay=False)],
    agent: Annotated[str, typer.Option(help="Registered agent: scripted or openai_compat.")] = "scripted",
    model: Annotated[str | None, typer.Option(help="openai_compat: model name.")] = None,
    base_url: Annotated[str | None, typer.Option(help="openai_compat: endpoint URL.")] = None,
    out: Annotated[Path, typer.Option(help="Folder for run outputs.")] = Path("runs"),
    min_success: Annotated[float, typer.Option(help="Exit 1 below this success rate.")] = 0.0,
) -> None:
    """Run TASKS through AGENT against CONFIG's server and write runs/<stamp>_<agent>/."""
    from mcpkit.evals.harness import load_tasks, render_markdown, run_tasks, summarise, write_run
    from mcpkit.registry import AGENTS
    from mcpkit.server import build_server

    quiet_http_logs()
    spec: dict = {"impl": agent}
    if agent == "openai_compat":
        spec |= {k: v for k, v in {"model": model, "base_url": base_url}.items() if v}
    server, _ = build_server(load_config(config))
    results = anyio.run(run_tasks, server, AGENTS.create(spec), load_tasks(tasks))
    summary = summarise(agent, results)
    path = write_run(out, summary, results)
    typer.echo(render_markdown(summary, results))
    typer.echo(f"Wrote {path}")
    if summary.success_rate < min_success:
        raise typer.Exit(1)


@app.command()
def pay(
    tool: Annotated[str, typer.Argument(help="Paid tool to call.")],
    arguments: Annotated[str, typer.Option("--args", "-a", help="Tool arguments as JSON.")] = "{}",
    url: Annotated[str | None, typer.Option(help="Streamable HTTP endpoint of a paid server.")] = None,
    config: Annotated[
        Path | None,
        typer.Option("--config", "-c", exists=True, dir_okay=False, help="Serve in-process instead."),
    ] = None,
    payee: Annotated[str | None, typer.Option(help="Allowed payee; defaults to MCPKIT_PAY_TO.")] = None,
    max_usd: Annotated[str, typer.Option(help="Per-call and total cap in USD.")] = "0.01",
) -> None:
    """Call TOOL and pay for it with a capped x402 wallet (key from MCPKIT_WALLET_KEY)."""
    import json
    from decimal import Decimal

    from mcp import Client

    from mcpkit.config import Environment
    from mcpkit.payments import PAYMENT_RESPONSE_META_KEY
    from mcpkit.payments.wallet import PaymentFailed, PaymentRefused, SpendPolicy, Wallet

    if (url is None) == (config is None):
        raise typer.BadParameter("Pass exactly one of --url or --config.")
    env = Environment()
    target = url
    if config is not None:
        from mcpkit.server import build_server

        loaded = load_config(config)
        payee = payee or (loaded.payments.pay_to if loaded.payments else None)
        target, _ = build_server(loaded)
    payee = payee or env.pay_to
    if not payee:
        raise typer.BadParameter("No payee: pass --payee or set MCPKIT_PAY_TO.")
    key = env.wallet_key.get_secret_value() if env.wallet_key else None
    if key is None:
        if url is not None:
            raise typer.BadParameter("Set MCPKIT_WALLET_KEY to a funded testnet key to pay a remote server.")
        from eth_account import Account

        key = Account.create().key.hex()  # offline facilitator: an unfunded throwaway key is enough
    cap = Decimal(max_usd)
    wallet = Wallet(key, SpendPolicy(payees=[payee], max_per_call_usd=cap, max_total_usd=cap))

    async def main() -> int:
        async with Client(target) as client:

            async def call(name: str, args: dict, meta: dict | None):
                return await client.call_tool(name, args, meta=meta)

            try:
                result = await wallet.call_tool(call, tool, json.loads(arguments))
            except (PaymentRefused, PaymentFailed) as e:
                typer.echo(f"Not paid: {e}", err=True)
                return 1
        typer.echo(json.dumps(result.structured_content, indent=2)[:4000])
        receipt = (result.meta or {}).get(PAYMENT_RESPONSE_META_KEY)
        if receipt:
            typer.echo(f"\npaid ${wallet.spent_usd} from {wallet.address}, tx {receipt.get('transaction')}")
            if receipt.get("network") == "eip155:84532" and config is None:
                typer.echo(f"https://sepolia.basescan.org/tx/{receipt.get('transaction')}")
        return 1 if result.is_error else 0

    if anyio.run(main):
        raise typer.Exit(1)


@app.command("cache-clear")
def cache_clear(config: ConfigOpt) -> None:
    """Delete the HTTP cache used by CONFIG."""
    directory = load_config(config).http.resolved_cache_dir()
    db = directory / "http-cache.db" if directory else None
    if db and db.exists():
        db.unlink()
        typer.echo(f"Removed {db}")
    else:
        typer.echo("No cache to remove.")
