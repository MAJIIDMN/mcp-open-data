"""Payment settings for a server. Importing this module does not require the x402 extra."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

ADDRESS = re.compile(r"^0x[0-9a-fA-F]{40}$")
PRICE = re.compile(r"^\$\d+(\.\d{1,6})?$")
BASE_SEPOLIA = "eip155:84532"


class PaymentsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network: str = Field(BASE_SEPOLIA, description="CAIP-2 network id; Base Sepolia testnet by default.")
    pay_to: str | None = Field(None, description="Address that receives payments; defaults to MCPKIT_PAY_TO.")
    facilitator: str = Field(
        "https://x402.org/facilitator",
        description="Facilitator URL, or 'local' to verify signatures offline and settle nothing.",
    )
    prices: dict[str, str] = Field(
        default_factory=dict, description="Tool name to USD price such as '$0.001'. Unlisted tools stay free."
    )
    receipts: str | None = Field(None, description="JSONL file that records every settled payment.")

    @field_validator("pay_to")
    @classmethod
    def _address(cls, value: str | None) -> str | None:
        if value is not None and not ADDRESS.match(value):
            raise ValueError(f"pay_to must be a 0x-prefixed 20-byte address, got {value!r}")
        return value

    @field_validator("prices")
    @classmethod
    def _prices(cls, prices: dict[str, str]) -> dict[str, str]:
        for tool, price in prices.items():
            if not PRICE.match(price):
                raise ValueError(f"Price for {tool!r} must look like '$0.001', got {price!r}")
        return prices
