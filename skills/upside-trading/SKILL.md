---
name: upside-trading
description: "UpsideMAX trading — the single skill for market data, order placement, order management, orderHistory, userFills, ticker, candleSnapshot, funding flows, 成交历史 and cancellation. Trigger when the user says: buy X / sell X / place order / limit order / market order / IOC / GTC / post-only / cancel order / cancel all / modify order / change my order / what's the price of / show BTC price / order book / bid / ask / market state / my open orders / my orders / what orders do I have / update leverage / change leverage / 下单 / 挂单 / 撤单 / 取消订单 / 查订单 / 行情 / 盘口 / 修改订单 / 改杠杆."
license: MIT
metadata:
  author: upside-agent-skills
  version: "0.2.0"
  homepage: "https://upsidemax.xyz"
  agent:
    requires:
      python: ">=3.9"
      packages: ["eth-account", "eth-keys", "eth-utils", "eth-hash[pycryptodome]", "requests"]
    install:
      - id: pip
        kind: python
        packages: ["eth-account", "eth-keys", "eth-utils", "eth-hash[pycryptodome]", "requests"]
        label: "Install Python dependencies"
---

# UpsideMAX Trading

Query market state, place/cancel/modify orders on UpsideMAX — **Mainnet** (`https://upsidemax.xyz`, real funds) by default, or Devnet (`https://dev.upsidemax.xyz`) via `UPSIDE_BASE_URL`. State the environment before the first order. Assumes the user already has MO=1 balance (see [`../upside-onboarding/SKILL.md`](../upside-onboarding/SKILL.md) if not).

## Intent Routing

Match the intent, open **one** reference, execute its Workflow. Never guess field names or values not documented in the linked file.

| User Intent | Reference |
| --- | --- |
| what's the price / show market / mark price / index price / oracle price / 行情 | [market-state](references/market-state.md) |
| order book / bids / asks / depth / 盘口 / 挂单深度 | [market-state](references/market-state.md) (l2Book section) |
| place order / buy / sell / limit / IOC / GTC / market / 下单 / 挂单 | [place-order](references/place-order.md) |
| ticker / candleSnapshot / orderHistory / ordersByIds / ordersByCloids / userFills / userFundingFlows / 成交历史 / 资金流水 | [API index](../upside-advanced/references/api-index.md#info) |
| modify order / change price/size / 修改订单 | [place-order](references/place-order.md) (modify section) |
| cancel one order / cancel by cloid / 撤单 | [cancel-order](references/cancel-order.md) |
| cancel all / cancel every order on a contract / 一键撤 | [cancel-order](references/cancel-order.md) (cancelAll section) |
| show my open orders / list orders / 查订单 / 我的订单 | [user-orders](references/user-orders.md) |
| update leverage / change leverage / isolate a position / 改杠杆 | [place-order](references/place-order.md) (updateLeverage section) |

## Pre-flight

Read [`../upside-onboarding/_shared/preflight.md`](../upside-onboarding/_shared/preflight.md) once per session. Then, before placing any order, run these two checks:

1. Use configs and `python3 examples/04_market_info.py <contractId>`. Stop if inactive or priceReady is false.
2. Verify marginAvailableForOrder against required margin and fees in the target Market Deployer. Check leverage, position mode and existing exposure.

## Confirming Response

Every state-changing trade action passes through [`../upside-onboarding/_shared/confirming-response.md`](../upside-onboarding/_shared/confirming-response.md). Show the confirmation template BEFORE calling any script.

Requires confirmation:
- `place-order` (any variant)
- `cancel-order cancel-all`
- `place-order` `modify` sub-action
- `updateLeverage`

Does NOT require confirmation:
- All `/info` reads (market-state, l2Book, userOrders)
- Cancel a single order the user just explicitly pointed at (their oid, spelled out)

## Amount Display Rules

Follow [`../upside-onboarding/_shared/amount-display.md`](../upside-onboarding/_shared/amount-display.md). Trading-specific:

- **Prices**: divide by `10**priceScale` (usually 2). Show 2 decimals for ≥100, 4 for 1-100, 8 for <1.
- **Sizes**: divide by `10**qtyScale` (usually 4).
- **Notional**: `size * price` for margin estimates before order placement.
- `priceReady: false` → render mark price as `— (no oracle price)`, not "0".

## Security & Global Notes

Read [`../upside-onboarding/_shared/security.md`](../upside-onboarding/_shared/security.md). Trading-specific rules:

- **Never** compute notional in raw units in messages to the user — always convert to display units of the configured settle coin.
- **Never** re-use a cloid across orders — use a distinct decimal int64 for correlation.
- **Never** modify an order that has already partially filled without warning the user (new size includes earlier fills).
- Before placing a **reduce-only** order (`r: true`), verify the user has a matching position..

## Failure decoder

Read [order results](references/place-order.md#results) and [business codes](../upside-advanced/references/error-codes.md). HTTP 202 is pending. HTTP 200 may include per-item rejections. Reconcile unknown outcomes before retrying.

## Live data

If the user wants real-time updates instead of polling, route to [`../upside-websocket/SKILL.md`](../upside-websocket/SKILL.md).
