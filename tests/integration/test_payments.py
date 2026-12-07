"""x402 pay-per-call: the paywall on the server and the capped wallet on the client, end to end."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("x402")

from eth_account import Account
from mcp import Client

from mcpkit.config import load_config
from mcpkit.payments import PAYMENT_META_KEY, PAYMENT_RESPONSE_META_KEY, PRICE_META_KEY
from mcpkit.payments.local import LocalFacilitator
from mcpkit.payments.server import install_paywall
from mcpkit.payments.wallet import PaymentFailed, PaymentRefused, SpendPolicy, Wallet
from mcpkit.server import build_server

ROOT = Path(__file__).resolve().parents[2]
PAID = ROOT / "configs" / "paid-offline.yaml"
PAY_TO = "0x000000000000000000000000000000000000dEaD"
COMPARE = (
    "wb_compare_countries",
    {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["IDN", "VNM", "THA"], "year": 2020},
)


def paid_server(**overrides):
    """A server with recorded data whose paywall uses a facilitator the test can inspect."""
    config = load_config(PAID)
    payments = config.payments.model_copy(update=overrides)
    server, _ = build_server(config.model_copy(update={"payments": None}))
    facilitator = LocalFacilitator()
    paywall = install_paywall(server, payments, facilitator)
    return server, paywall, facilitator


def caller(client):
    async def call(name, arguments, meta):
        return await client.call_tool(name, arguments, meta=meta)

    return call


def wallet(**policy):
    return Wallet(Account.create().key.hex(), SpendPolicy(payees=[PAY_TO], **policy))


@pytest.mark.anyio
async def test_unpaid_call_returns_payment_requirements_and_free_tools_stay_free():
    server, _, facilitator = paid_server()
    async with Client(server) as client:
        unpaid = await client.call_tool(*COMPARE)
        free = await client.call_tool("wb_search_indicators", {"query": "gdp per capita"})
    assert unpaid.is_error
    offer = unpaid.structured_content["accepts"][0]
    assert offer["amount"] == "1000" and offer["payTo"] == PAY_TO and offer["network"] == "eip155:84532"
    assert not free.is_error and free.structured_content["indicators"]
    assert facilitator.settled == []


@pytest.mark.anyio
async def test_paid_tools_advertise_their_price():
    server, _, _ = paid_server()
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
    assert tools["wb_compare_countries"].meta[PRICE_META_KEY]["price"] == "$0.001"
    assert PRICE_META_KEY not in (tools["wb_search_indicators"].meta or {})


@pytest.mark.anyio
async def test_wallet_pays_once_and_gets_data_with_a_receipt():
    server, paywall, facilitator = paid_server()
    buyer = wallet()
    async with Client(server) as client:
        result = await buyer.call_tool(caller(client), *COMPARE)
    assert not result.is_error
    assert result.structured_content["rows"][0]["country_iso3"] == "THA"
    receipt = result.meta[PAYMENT_RESPONSE_META_KEY]
    assert receipt["success"] and receipt["payer"] == buyer.address
    assert buyer.spent_usd == Decimal("0.001") and len(facilitator.settled) == 1
    assert paywall.receipts[0].tool == "wb_compare_countries"


@pytest.mark.anyio
async def test_replayed_payment_is_rejected():
    server, _, facilitator = paid_server()
    captured = {}

    async with Client(server) as client:

        async def capture(name, arguments, meta):
            if meta:
                captured["meta"] = meta
            return await client.call_tool(name, arguments, meta=meta)

        await wallet().call_tool(capture, *COMPARE)
        replay = await client.call_tool(*COMPARE, meta=captured["meta"])
    assert replay.is_error and "nonce_already_used" in replay.content[0].text
    assert len(facilitator.settled) == 1


@pytest.mark.anyio
async def test_tampered_payment_is_rejected():
    server, _, facilitator = paid_server()
    async with Client(server) as client:

        async def tamper(name, arguments, meta):
            if meta:
                meta[PAYMENT_META_KEY]["payload"]["authorization"]["value"] = "1"
            return await client.call_tool(name, arguments, meta=meta)

        with pytest.raises(PaymentFailed):
            await wallet().call_tool(tamper, *COMPARE)
    assert facilitator.settled == []


@pytest.mark.anyio
async def test_failed_tool_call_is_not_charged():
    server, _, facilitator = paid_server()
    buyer = wallet()
    async with Client(server) as client:
        result = await buyer.call_tool(
            caller(client), "wb_compare_countries", {"indicator_id": "NY.GDP.PCAP.CD", "countries": ["XYZ"]}
        )
    assert result.is_error
    assert facilitator.settled == [] and buyer.spent_usd == 0


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("policy", "reason"),
    [
        ({"max_per_call_usd": Decimal("0.0005")}, "per-call cap"),
        ({"max_total_usd": Decimal("0.0005")}, "total cap"),
        ({"networks": ["eip155:8453"]}, "network"),
        ({"payees": ["0x" + "11" * 20]}, "not allow-listed"),
    ],
)
async def test_policy_refuses_before_signing(policy, reason):
    server, _, facilitator = paid_server()
    buyer = Wallet(Account.create().key.hex(), SpendPolicy(**{"payees": [PAY_TO], **policy}))
    async with Client(server) as client:
        with pytest.raises(PaymentRefused, match=reason):
            await buyer.call_tool(caller(client), *COMPARE)
    assert facilitator.settled == [] and buyer.spent_usd == 0


@pytest.mark.anyio
async def test_total_cap_holds_across_calls():
    server, _, facilitator = paid_server()
    buyer = wallet(max_total_usd=Decimal("0.002"))
    async with Client(server) as client:
        await buyer.call_tool(caller(client), *COMPARE)
        await buyer.call_tool(caller(client), *COMPARE)
        with pytest.raises(PaymentRefused, match="total cap"):
            await buyer.call_tool(caller(client), *COMPARE)
    assert len(facilitator.settled) == 2 and buyer.spent_usd == Decimal("0.002")


@pytest.mark.anyio
async def test_daily_cap_counts_the_ledger(tmp_path):
    server, _, _ = paid_server()
    ledger = tmp_path / "ledger.jsonl"
    key = Account.create().key.hex()
    policy = SpendPolicy(payees=[PAY_TO], max_daily_usd=Decimal("0.001"))
    async with Client(server) as client:
        await Wallet(key, policy, ledger).call_tool(caller(client), *COMPARE)
        with pytest.raises(PaymentRefused, match="daily cap"):
            await Wallet(key, policy, ledger).call_tool(caller(client), *COMPARE)


def test_config_rejects_prices_for_unknown_tools():
    config = load_config(PAID)
    server, _ = build_server(config.model_copy(update={"payments": None}))
    bad = config.payments.model_copy(update={"prices": {"wb_nope": "$0.001"}})
    with pytest.raises(ValueError, match="wb_nope"):
        install_paywall(server, bad, LocalFacilitator())


def test_paid_offline_config_builds_with_the_local_facilitator():
    server, _ = build_server(load_config(PAID))
    assert server is not None


def test_pay_command_pays_offline_and_refuses_above_the_cap(monkeypatch):
    from typer.testing import CliRunner

    from mcpkit.cli import app

    monkeypatch.delenv("MCPKIT_WALLET_KEY", raising=False)
    runner = CliRunner(env={"FORCE_COLOR": None, "GITHUB_ACTIONS": None, "NO_COLOR": "1", "COLUMNS": "200"})
    args = ["pay", COMPARE[0], "-c", str(PAID), "-a", json.dumps(COMPARE[1])]
    paid = runner.invoke(app, args)
    refused = runner.invoke(app, [*args, "--max-usd", "0.0001"])
    assert paid.exit_code == 0, paid.output
    assert "paid $0.001" in paid.output and "Thailand" in paid.output
    assert refused.exit_code == 1 and "per-call cap" in refused.output
