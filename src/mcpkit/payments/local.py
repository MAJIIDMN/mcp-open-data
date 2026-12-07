"""An offline facilitator: checks exact-scheme EIP-3009 payments and settles them in memory.

It verifies what a real facilitator verifies before touching the chain (signature, payee, amount,
asset, validity window, nonce reuse) but never submits a transaction, so tests, CI and demos run
without funds or network. It does not check the payer's balance.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from eth_account import Account
from eth_account.messages import encode_typed_data
from x402.schemas import PaymentPayload, PaymentRequirements
from x402.schemas.responses import SettleResponse, SupportedKind, SupportedResponse, VerifyResponse

TRANSFER_WITH_AUTHORIZATION = [
    {"name": "from", "type": "address"},
    {"name": "to", "type": "address"},
    {"name": "value", "type": "uint256"},
    {"name": "validAfter", "type": "uint256"},
    {"name": "validBefore", "type": "uint256"},
    {"name": "nonce", "type": "bytes32"},
]
DOMAIN = [
    {"name": "name", "type": "string"},
    {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"},
    {"name": "verifyingContract", "type": "address"},
]


@dataclass
class LocalFacilitator:
    network: str = "eip155:84532"
    now: Callable[[], float] = time.time
    settled: list[SettleResponse] = field(default_factory=list)
    _used_nonces: set[tuple[str, str]] = field(default_factory=set)

    def get_supported(self) -> SupportedResponse:
        return SupportedResponse(kinds=[SupportedKind(x402_version=2, scheme="exact", network=self.network)])

    async def verify(self, payload: PaymentPayload, requirements: PaymentRequirements) -> VerifyResponse:
        reason, payer = self._check(payload, requirements)
        return VerifyResponse(is_valid=reason is None, invalid_reason=reason, payer=payer)

    async def settle(self, payload: PaymentPayload, requirements: PaymentRequirements) -> SettleResponse:
        reason, payer = self._check(payload, requirements)
        if reason is not None:
            return SettleResponse(
                success=False, error_reason=reason, payer=payer, transaction="", network=requirements.network
            )
        auth = payload.payload["authorization"]
        self._used_nonces.add((auth["from"].lower(), auth["nonce"].lower()))
        tx = "0x" + hashlib.sha256(payload.payload["signature"].encode()).hexdigest()
        response = SettleResponse(
            success=True, payer=payer, transaction=tx, network=requirements.network, amount=auth["value"]
        )
        self.settled.append(response)
        return response

    def _check(self, payload: PaymentPayload, req: PaymentRequirements) -> tuple[str | None, str | None]:
        if req.scheme != "exact" or req.network != self.network:
            return "unsupported_scheme", None
        body: dict[str, Any] = payload.payload if isinstance(payload.payload, dict) else {}
        auth, signature = body.get("authorization"), body.get("signature")
        if not isinstance(auth, dict) or not isinstance(signature, str):
            return "invalid_payload", None
        payer = str(auth.get("from", ""))
        try:
            recovered = Account.recover_message(self._typed(auth, req), signature=signature)
        except Exception:
            return "invalid_signature", payer
        if recovered.lower() != payer.lower():
            return "invalid_signature", payer
        if str(auth["to"]).lower() != req.pay_to.lower():
            return "invalid_recipient", payer
        if int(auth["value"]) != int(req.amount):
            return "invalid_amount", payer
        now = int(self.now())
        if not int(auth["validAfter"]) <= now < int(auth["validBefore"]):
            return "authorization_expired", payer
        if (payer.lower(), str(auth["nonce"]).lower()) in self._used_nonces:
            return "nonce_already_used", payer
        return None, payer

    def _typed(self, auth: dict[str, Any], req: PaymentRequirements) -> Any:
        extra = req.extra or {}
        return encode_typed_data(
            full_message={
                "types": {"EIP712Domain": DOMAIN, "TransferWithAuthorization": TRANSFER_WITH_AUTHORIZATION},
                "primaryType": "TransferWithAuthorization",
                "domain": {
                    "name": extra.get("name", "USDC"),
                    "version": extra.get("version", "2"),
                    "chainId": int(req.network.split(":")[1]),
                    "verifyingContract": req.asset,
                },
                "message": {
                    "from": auth["from"],
                    "to": auth["to"],
                    "value": int(auth["value"]),
                    "validAfter": int(auth["validAfter"]),
                    "validBefore": int(auth["validBefore"]),
                    "nonce": bytes.fromhex(str(auth["nonce"]).removeprefix("0x")),
                },
            }
        )
