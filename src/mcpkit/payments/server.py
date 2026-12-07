"""Charge per tool call: unpaid calls get the price, paid calls are verified, run, then settled.

`install_paywall` wraps an `MCPServer` in place. Only tools listed in `PaymentsConfig.prices`
are gated; every other tool is untouched. Verification and settlement are x402's own MCP payment
wrapper (`x402.mcp.server_async`), which is SDK-agnostic; this module adapts it to SDK v2's
`call_tool` and advertises prices in each paid tool's `_meta`. A tool that fails (an `isError`
result or an exception, including argument validation) is never settled, so the caller is not
charged for it.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp_types import CallToolResult
from x402 import x402ResourceServer
from x402.http import FacilitatorConfig, HTTPFacilitatorClient
from x402.mcp.server_async import PaymentWrapperConfig, create_payment_wrapper
from x402.mcp.types import MCPToolResult
from x402.mechanisms.evm.exact.register import register_exact_evm_server
from x402.schemas import ResourceConfig

from mcpkit.config import Environment
from mcpkit.payments import PAYMENT_META_KEY, PAYMENT_RESPONSE_META_KEY, PRICE_META_KEY
from mcpkit.payments.config import PaymentsConfig

ToolCall = Callable[..., Awaitable[CallToolResult]]


@dataclass
class Receipt:
    tool: str
    payer: str | None
    amount: str | None
    network: str | None
    transaction: str | None
    arguments_sha256: str
    timestamp: float = field(default_factory=time.time)


class Paywall:
    """Payment state for one server: the x402 resource server, per-tool wrappers and receipts."""

    def __init__(self, config: PaymentsConfig, facilitator: Any = None):
        pay_to = config.pay_to or Environment().pay_to
        if not pay_to:
            raise ValueError(
                "Paid tools need payments.pay_to in the config or MCPKIT_PAY_TO in the environment."
            )
        self.config = config.model_copy(update={"pay_to": pay_to})
        if facilitator is None:
            if config.facilitator == "local":
                from mcpkit.payments.local import LocalFacilitator

                facilitator = LocalFacilitator(network=config.network)
            else:
                facilitator = HTTPFacilitatorClient(FacilitatorConfig(url=config.facilitator))
        self.facilitator = facilitator
        self.resource_server = x402ResourceServer(facilitator)
        register_exact_evm_server(self.resource_server, config.network)
        self.receipts: list[Receipt] = []
        self._wrappers: dict[str, Callable[[Callable[..., Any]], Callable[..., Any]]] = {}
        self._ready = asyncio.Lock()
        self._initialized = False

    @property
    def paid_tools(self) -> frozenset[str]:
        return frozenset(self.config.prices)

    async def _ensure_ready(self) -> None:
        # Initialising asks the facilitator what it supports, a network call for a hosted one, so it
        # happens on the first paid call rather than at import or startup.
        async with self._ready:
            if self._initialized:
                return
            started = self.resource_server.initialize()
            if inspect.isawaitable(started):
                await started
            for tool, price in self.config.prices.items():
                accepts = self.resource_server.build_payment_requirements(
                    ResourceConfig(
                        scheme="exact", network=self.config.network, pay_to=self.config.pay_to, price=price
                    )
                )
                if inspect.isawaitable(accepts):
                    accepts = await accepts
                self._wrappers[tool] = create_payment_wrapper(
                    self.resource_server, PaymentWrapperConfig(accepts=accepts)
                )
            self._initialized = True

    async def call(
        self, original: ToolCall, name: str, arguments: dict[str, Any], context: Any
    ) -> CallToolResult:
        await self._ensure_ready()
        meta = _request_meta(context)

        async def handler(args: dict[str, Any], _extra: Any) -> dict[str, Any]:
            result = await original(name, args, context)
            return {
                "content": [block.model_dump(by_alias=True, exclude_none=True) for block in result.content],
                "isError": result.is_error,
                "structuredContent": result.structured_content,
            }

        paid = await self._wrappers[name](handler)(arguments, {"_meta": meta, "toolName": name})
        self._record(name, arguments, paid)
        return _to_call_tool_result(paid)

    def price_meta(self, tool: str) -> dict[str, Any]:
        return {
            PRICE_META_KEY: {
                "price": self.config.prices[tool],
                "network": self.config.network,
                "payTo": self.config.pay_to,
                "scheme": "exact",
            }
        }

    def _record(self, tool: str, arguments: dict[str, Any], result: MCPToolResult) -> None:
        settled = (result.meta or {}).get(PAYMENT_RESPONSE_META_KEY)
        if result.is_error or not isinstance(settled, dict) or not settled.get("success"):
            return
        digest = hashlib.sha256(json.dumps(arguments, sort_keys=True, default=str).encode()).hexdigest()
        receipt = Receipt(
            tool=tool,
            payer=settled.get("payer"),
            amount=settled.get("amount"),
            network=settled.get("network"),
            transaction=settled.get("transaction"),
            arguments_sha256=digest,
        )
        self.receipts.append(receipt)
        if self.config.receipts:
            path = Path(self.config.receipts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as fh:
                fh.write(json.dumps(receipt.__dict__) + "\n")


def install_paywall(server: MCPServer, config: PaymentsConfig, facilitator: Any = None) -> Paywall:
    """Gate the priced tools of `server` behind x402 payments. Returns the paywall for inspection."""
    paywall = Paywall(config, facilitator)
    known = {tool.name for tool in server._tool_manager.list_tools()}  # SDK v2 has no sync public list
    unknown = sorted(paywall.paid_tools - known)
    if unknown:
        raise ValueError(f"payments.prices names unknown tools: {', '.join(unknown)}")

    original_call = server.call_tool
    original_list = server.list_tools

    async def call_tool(name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        if name not in paywall.paid_tools:
            return await original_call(name, arguments, context)
        return await paywall.call(original_call, name, arguments, context)

    async def list_tools() -> list[Any]:
        tools = await original_list()
        return [
            tool.model_copy(update={"meta": {**(tool.meta or {}), **paywall.price_meta(tool.name)}})
            if tool.name in paywall.paid_tools
            else tool
            for tool in tools
        ]

    server.call_tool = call_tool  # type: ignore[method-assign]
    server.list_tools = list_tools  # type: ignore[method-assign]
    return paywall


def _request_meta(context: Any) -> dict[str, Any]:
    try:
        meta = context.request_context.meta
    except (AttributeError, ValueError):
        return {}
    if meta is None:
        return {}
    data = meta if isinstance(meta, dict) else meta.model_dump(by_alias=True)
    return {k: v for k, v in data.items() if k == PAYMENT_META_KEY}


def _to_call_tool_result(result: MCPToolResult) -> CallToolResult:
    return CallToolResult.model_validate(
        {
            "content": result.content,
            "isError": result.is_error,
            "structuredContent": result.structured_content,
            "_meta": result.meta or None,
        }
    )
