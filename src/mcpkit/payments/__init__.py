"""Pay-per-call MCP tools with x402.

`config` has no x402 import, so servers without the `payments` extra still load configs.
`server` charges for tools, `wallet` pays for them under a spending policy, and `local` verifies
payments offline for tests and demos. The wire format follows the x402 MCP transport: the payment
travels in the request `_meta["x402/payment"]`, the receipt in the result
`_meta["x402/payment-response"]`, and an unpaid call returns `isError` with the payment
requirements as structured content.
"""

PAYMENT_META_KEY = "x402/payment"
PAYMENT_RESPONSE_META_KEY = "x402/payment-response"
PRICE_META_KEY = "x402/price"
