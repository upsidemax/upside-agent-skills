# Place an order

## Workflow

1. Read configs and [marketState](market-state.md). Require an Active contract, priceReady and positive mark. Use the contract's Market Deployer and check userAccount, marginAvailableForOrder, mode and existing exposure.
2. Convert display values with Decimal. Multiply by 10^priceScale or 10^qtyScale. Require positive integer multiples of tickSize and stepSize. Check maxTicks and minNotionalValue using raw price × raw size × notionalScaleMultiplier. Confirm any rounding.
3. Show the network, account, contract, side, display price bound, size, TIF, leverage and fees. Follow [confirmation](../../upside-onboarding/_shared/confirming-response.md). Use [signing](../../upside-onboarding/_shared/signing.md).
4. For a single Gtc limit order run `python3 examples/05_place_order.py CONTRACT RAW_PRICE RAW_SIZE buy` with confirmed values. The test drive takes display values instead.

```json
{"type":"order","grouping":"na","orders":[{"a":1,"b":true,"p":"100","s":"10","r":false,"c":"1778572951477","t":{"limit":{"tif":"Gtc"}}}]}
```

- `b` is buy when true. `r` selects reduce-only. `c` is an optional unique decimal int64 string for correlation. Record it with the submission. Use at most 100 orders per batch and respect the byte limit.
- Limit TIF supports Gtc, Ioc, Fok and Alo (post-only). **Market orders also require p**. With `"t":{"market":{}}` execution is IOC bounded by p. Confirm a buy ceiling or sell floor. An Alo can fill after resting.
- Optional builderAddress and builderFee belong on each order. Fee units are 1/100000. Confirm the recipient and fee explicitly.
- In HEDGE mode, omit positionSide on order. Buy opens LONG, sell opens SHORT. To close LONG sell with r=true. To close SHORT buy with r=true. Existing close orders consume capacity. Review [HEDGE and self-trade prevention](https://docs.upsidemax.xyz/exchange/order) before placing opposing orders.

## Results

Use `send_exchange(pk, action, sync=True)`. For HTTP 200 inspect **each** response.data.statuses entry. Read resting.oid, filled.oid/totalSz/avgPx or errorCode/error. Zero fills can be rejected as 11000 (Alo), 11001 (Ioc) or 11002 (Fok). HTTP 202 confirms receipt only. For unknown outcomes check orderUpdates, [userOrders](user-orders.md), orderHistory and userFills before retrying. Never cancel by array position.

## Modify

```json
{"type":"modify","a":1,"oid":12345,"p":"150","s":"8"}
```

Supply the matching contract and one of numeric oid or decimal string cloid. Only p and s can change. Omit the unchanged field. Size is the new **total**, including fills. Subtract already filled size to calculate remaining quantity. HEDGE close increases beyond capacity fail with 11060. Inspect statuses[0] and re-read the order. A rejected modify leaves the original unchanged. See [modify](https://docs.upsidemax.xyz/exchange/modify).

## updateLeverage

`{"type":"updateLeverage","a":1,"leverage":20}` changes leverage. Check margin and confirm the requested setting. Margin mode, isolated margin and slippage have separate [actions](../../upside-advanced/references/api-index.md#exchange). Omit sync for settings and inspect response.data.errorCode.
