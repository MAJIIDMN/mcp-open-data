"""Pay for MCP tool calls under a spending policy that code enforces, whatever the model asks for.

`Wallet.call_tool` calls a tool once. If the result asks for an x402 payment, the wallet picks the
first offer the policy allows (network, asset, allow-listed payee, per-call, total and daily caps),
reserves the amount, signs an EIP-3009 authorization and retries with it in `_meta`. Spend is
committed only when the server returns a successful settlement receipt; otherwise the reservation is
released. Reservations are taken under a lock, so parallel agents sharing one wallet cannot
overspend between them. A refused payment raises `PaymentRefused` and nothing is signed.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from eth_account import Account
from pydantic import BaseModel, ConfigDict, Field, field_validator
from x402 import x402Client
from x402.mechanisms.evm.exact.register import register_exact_evm_client
from x402.schemas import PaymentRequired, PaymentRequirements

from mcpkit.payments import PAYMENT_META_KEY, PAYMENT_RESPONSE_META_KEY
from mcpkit.payments.config import ADDRESS, BASE_SEPOLIA

BASE_SEPOLIA_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"


class SpendPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payees: list[str] = Field(..., min_length=1, description="Addresses the wallet may pay; nothing else.")
    max_per_call_usd: Decimal = Field(Decimal("0.01"), gt=0)
    max_total_usd: Decimal = Field(Decimal("0.10"), gt=0, description="Cap for this wallet's lifetime.")
    max_daily_usd: Decimal | None = Field(
        Decimal("1.00"), gt=0, description="Cap per UTC day, from the ledger."
    )
    networks: list[str] = Field(default_factory=lambda: [BASE_SEPOLIA])
    assets: dict[str, int] = Field(
        default_factory=lambda: {BASE_SEPOLIA_USDC: 6},
        validate_default=True,
        description="Stablecoin address to decimals.",
    )

    @field_validator("payees")
    @classmethod
    def _addresses(cls, payees: list[str]) -> list[str]:
        for payee in payees:
            if not ADDRESS.match(payee):
                raise ValueError(f"Payee must be a 0x-prefixed 20-byte address, got {payee!r}")
        return [p.lower() for p in payees]

    @field_validator("assets")
    @classmethod
    def _assets(cls, assets: dict[str, int]) -> dict[str, int]:
        return {address.lower(): decimals for address, decimals in assets.items()}


class PaymentRefused(Exception):
    """The policy allowed none of the offers. Nothing was signed."""


class PaymentFailed(Exception):
    """A payment was signed and sent, but the server did not return a successful settlement."""


class ToolResult(Protocol):
    is_error: bool | None
    structured_content: dict[str, Any] | None
    meta: dict[str, Any] | None


ToolCaller = Callable[[str, dict[str, Any], dict[str, Any] | None], Awaitable[Any]]


@dataclass
class Payment:
    tool: str
    payee: str
    amount_usd: Decimal
    network: str
    transaction: str | None
    timestamp: float = field(default_factory=time.time)


class Wallet:
    def __init__(
        self,
        private_key: str,
        policy: SpendPolicy,
        ledger: str | Path | None = None,
        now: Callable[[], float] = time.time,
    ):
        self.policy = policy
        self.account = Account.from_key(private_key)
        self._client = register_exact_evm_client(x402Client(), self.account, policy.networks)
        self._ledger = Path(ledger) if ledger else None
        self._now = now
        self._lock = asyncio.Lock()
        self._reserved = Decimal(0)
        self.payments: list[Payment] = []
        self.refusals: list[str] = []
        self._daily_before = self._ledger_spend_today()

    @property
    def address(self) -> str:
        return self.account.address

    @property
    def spent_usd(self) -> Decimal:
        return sum((p.amount_usd for p in self.payments), Decimal(0))

    async def call_tool(self, call: ToolCaller, name: str, arguments: dict[str, Any]) -> Any:
        """Call `name`; pay once if the server asks and the policy allows. Returns the tool result."""
        result = await call(name, arguments, None)
        offer = _payment_required(result)
        if offer is None:
            return result
        requirement, usd = await self._reserve(name, offer)
        try:
            payload = await self._client.create_payment_payload(
                offer.model_copy(update={"accepts": [requirement]})
            )
            paid = await call(
                name, arguments, {PAYMENT_META_KEY: payload.model_dump(by_alias=True, exclude_none=True)}
            )
        except BaseException:
            await self._release(usd)
            raise
        settled = (getattr(paid, "meta", None) or {}).get(PAYMENT_RESPONSE_META_KEY)
        if getattr(paid, "is_error", False) or not isinstance(settled, dict) or not settled.get("success"):
            await self._release(usd)
            again = _payment_required(paid)
            if again is not None:
                raise PaymentFailed(
                    f"{name}: server rejected the payment ({again.error or 'no reason given'})"
                )
            return paid  # the tool itself failed; x402 does not settle failed calls
        await self._commit(
            Payment(name, requirement.pay_to.lower(), usd, requirement.network, settled.get("transaction"))
        )
        return paid

    async def _reserve(self, tool: str, offer: PaymentRequired) -> tuple[PaymentRequirements, Decimal]:
        reasons: list[str] = []
        async with self._lock:
            for req in offer.accepts:
                usd, reason = self._judge(req)
                if reason is None:
                    self._reserved += usd
                    return req, usd
                reasons.append(reason)
        message = f"{tool}: no acceptable payment offer ({'; '.join(reasons) or 'no offers'})"
        self.refusals.append(message)
        raise PaymentRefused(message)

    def _judge(self, req: PaymentRequirements) -> tuple[Decimal, str | None]:
        p = self.policy
        if req.scheme != "exact":
            return Decimal(0), f"scheme {req.scheme} not supported"
        if req.network not in p.networks:
            return Decimal(0), f"network {req.network} not allowed"
        decimals = p.assets.get(req.asset.lower())
        if decimals is None:
            return Decimal(0), f"asset {req.asset} not allowed"
        if req.pay_to.lower() not in p.payees:
            return Decimal(0), f"payee {req.pay_to} not allow-listed"
        usd = Decimal(int(req.amount)) / (Decimal(10) ** decimals)
        if usd > p.max_per_call_usd:
            return usd, f"price ${usd} above per-call cap ${p.max_per_call_usd}"
        committed = self.spent_usd + self._reserved
        if committed + usd > p.max_total_usd:
            return usd, f"total cap ${p.max_total_usd} would be exceeded"
        if p.max_daily_usd is not None and self._daily_before + committed + usd > p.max_daily_usd:
            return usd, f"daily cap ${p.max_daily_usd} would be exceeded"
        return usd, None

    async def _release(self, usd: Decimal) -> None:
        async with self._lock:
            self._reserved -= usd

    async def _commit(self, payment: Payment) -> None:
        async with self._lock:
            self._reserved -= payment.amount_usd
            self.payments.append(payment)
        if self._ledger:
            self._ledger.parent.mkdir(parents=True, exist_ok=True)
            with self._ledger.open("a") as fh:
                fh.write(json.dumps({**payment.__dict__, "amount_usd": str(payment.amount_usd)}) + "\n")

    def _ledger_spend_today(self) -> Decimal:
        if not self._ledger or not self._ledger.exists():
            return Decimal(0)
        today = datetime.fromtimestamp(self._now(), UTC).date()
        total = Decimal(0)
        for line in self._ledger.read_text().splitlines():
            entry = json.loads(line)
            if datetime.fromtimestamp(entry["timestamp"], UTC).date() == today:
                total += Decimal(entry["amount_usd"])
        return total


def _payment_required(result: Any) -> PaymentRequired | None:
    if not getattr(result, "is_error", False):
        return None
    data = getattr(result, "structured_content", None)
    if not isinstance(data, dict) or "accepts" not in data or data.get("x402Version") != 2:
        return None
    try:
        return PaymentRequired.model_validate(data)
    except ValueError:
        return None
