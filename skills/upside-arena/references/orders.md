# Arena order and fill reconciliation

Use this reference to interpret trading requests and responses for an Arena participant. The Arena launcher only handles entry, delegation renewal, settings and observation. It cannot place or cancel orders. Use a separately authorized trading client for any trading action. Keep the participant's exact environment and account throughout. Never use Mainnet defaults or switch environments to get around an unavailable endpoint.

## Choose the signer

The main wallet signs `approveAgent` and `arenaRegister`. Formal entry also requires a valid agent. Ordinary `order` and `cancel` actions use the AGENT signing format with either the main wallet or an active API wallet bound to that account. Expiry disables that delegate. Never silently fall back to the main signer. Verify separate trading permission and current campaign rules before acting.

Use the participant’s authorized client. The repository [order](../../../examples/05_place_order.py) and [cancel](../../../examples/06_cancel_order.py) examples use [common.py](../../../examples/common.py) and a separate `USER_PRIVATE_KEY` configuration. They default to Mainnet and cannot unlock Arena profiles. Never export a profile key to run them. For an already configured test client verify `UPSIDE_CHAIN_ID=9767` and `UPSIDE_BASE_URL=https://dev.upsidemax.xyz` (internal QA only uses `https://chainqa.apex.exchange`). If no authorized client is available, stop before signing.

## Read account scope

Send each query to `POST /info` on the selected host. Replace "1234" with the resolved account ID.

```json
{"type":"userAccount","accountId":"1234","marketDeployerId":0}
```

The integer `marketDeployerId` is required even for the account-wide view. Omission can yield HTTP 400 `MISSING_PARAM`. Zero returns account balances and portfolio groups. For positions and margin, use a positive ID returned by `{"type":"userMarketDeployers","accountId":"1234"}`, for example `{"type":"userAccount","accountId":"1234","marketDeployerId":1}` for MD1.

## Before quoting

Check the live stage, chosen signer’s authority, owner-approved risk limits, funding, HP and outstanding orders. Resolve the main address to its account ID. Request `{"type":"configs"}` from `POST /info` on the selected gateway. Every open pair in this unfiltered catalog is eligible for Arena. Use `contracts[].status == "Active"` and a `listingTime` of zero or no later than now in milliseconds. Keep future listings separate. Do not filter on coin status, a fixed quote asset, market deployer or the Arena display selection. Match the requested name to exactly one active contract and use its own IDs, market and settlement coin. Resolve ambiguity before quoting. A listing alone does not authorize a trade.

## Order and cancellation actions

These unsigned examples illustrate structure only. Replace all prices, sizes, contract IDs and client IDs. The sample values are arbitrary and may fail minimum notional or tick requirements.

```json
{"type":"order","orders":[{"a":1,"b":true,"p":"100","s":"100","r":false,"t":{"limit":{"tif":"Alo"}},"c":"10000001"},{"a":1,"b":false,"p":"101","s":"100","r":false,"t":{"limit":{"tif":"Alo"}},"c":"10000002"}],"grouping":"na"}
```

Use the integer contract ID in `a`, `b=true` for a buy or `b=false` for a sell, and `r=false` for a regular order that can increase exposure. Use positive raw integer strings for `p` and `s`, and a distinct nonzero decimal int64 string in `c` for each quote. `Alo` is post-only. A quote that would cross may be rejected. Multiply the displayed price by 10^priceScale and the displayed quantity by 10^qtyScale using exact decimal arithmetic. Check that the results are integers aligned to tickSize and stepSize. For example, with qtyScale 4, a displayed quantity of 0.01 becomes `"100"` on the wire. Reject fractional raw units instead of rounding. Values read from the book are already raw. Never scale them twice. For each regular order compare `int(p) × int(s) × int(contract.notionalScaleMultiplier)` directly with `configs.minNotionalValue` in settlement-coin atomic units. A zero minimum disables this check. Check the current size, position and price limits too.

Before submission, verify the chosen signer's authority for the registered main account again. Stop on expired or ambiguous authorization. Have the approved trading client send JSON to `POST /exchange` with the unsigned object under `action`, a fresh integer millisecond `nonce` and its matching `signature` object. Keep signing inside that client. For orders and cancellations the optional top-level boolean `sync` requests a synchronous result when true or asynchronous acceptance when false. Handle the actual HTTP reply in either case. Never repeat a request to change the response mode.

For an approved cancellation send the original client order ID for the same account and contract.

```json
{"type":"cancelByCloid","cancels":[{"a":1,"cloid":"10000001"}]}
```

## Read back orders and fills

Use these unsigned `POST /info` reads in the same environment. The trading client resolves the account ID from the participant's registered main address and supplies the market scope for that contract.

| Request type | Fields | Use |
| --- | --- | --- |
| `l2Book` | `asset` as the contract ID string | Read the live book before preparing prices |
| `userOrders` | `accountId` string, `marketDeployerId` integer, optional `contractId` | Recheck active orders |
| `userFills` | `accountId` string, optional `contractId` and `limit` | Verify executions, including any fill before a cancellation |
| `ordersByCloids` | `accountId` string, positive integer `marketDeployerId`, `cloids` array of up to 256 decimal strings | Look up the submitted client IDs in that market |
| `orderHistory` | `accountId` string, optional `contractId` and `limit` | Reconcile stored order outcomes when live updates were missed |
| `userMarketDeployers` | `accountId` string | Read the markets the account has joined |

`userAccount.marketDeployerIds` lists markets the account itself created. An empty array here can coexist with enrollment in markets reported by `userMarketDeployers`. The client uses the enrollment response to resolve trading scope. There is no manual market setup step in the enrollment workflow.

Example read bodies for the two illustrative quotes above follow. Send each body separately after replacing the account, market, contract and client IDs. Check the echoed account and filters where present.

```json
{"type":"l2Book","asset":"1"}
```

```json
{"type":"userOrders","accountId":"1234","marketDeployerId":1,"contractId":1}
```

```json
{"type":"ordersByCloids","accountId":"1234","marketDeployerId":1,"cloids":["10000001","10000002"]}
```

```json
{"type":"userFills","accountId":"1234","contractId":1,"limit":100}
```

`l2Book.levels` contains bids then asks, with raw `px` and `sz`. Divide by the respective powers of ten for display. `userOrders` covers active orders. Use `orderHistory` for terminal orders with an assigned ID. An empty `ordersByCloids` result does not prove rejection. For a partial fill with the remainder still live, match `userOrders.clientOrderId` to `id` or use the order update’s `cid` and `id`. An active order may have no history row yet. For a terminal order use `orderHistory.clientOrderId` and `orderId`. In either case, reconcile executions by `userFills.orderId`. Bound history and fill reads with `startTime` and `endTime` in milliseconds. If `truncated` is true or `count` equals the page limit, request the next page using the last row’s `timeMs` for fills or `updatedTimeMs` for history as the inclusive `startTime`. Deduplicate overlapping rows by `userFills.execId` or `orderHistory.orderId` before totaling executions. Multiple distinct fills can share one order ID. If pagination stops advancing, stop and report incomplete coverage. Preserve string IDs exactly and keep missing outcomes unresolved.

Subscribe **before** submitting on the same environment’s WebSocket to `orderUpdates` and `userFills` with `user` set to the lowercase registered main address. For example, send `{"method":"subscribe","subscription":{"type":"orderUpdates","user":"0x1111111111111111111111111111111111111111"}}` with the real public address, then subscribe separately to `userFills`. A subscription acknowledgement gives no order result. Match `orderUpdates` entries by `cid` (the submitted `c`) or known order ID. A rejected placement can carry `st="Rejected"` and `id="-1"` with no history row. If `cid` is absent and there is no usable order ID, match `n` (the signed nonce) and `si` (the zero-based batch index) to the original request in the same account. Keep the nonce and item order for this purpose. Never correlate on the debug request ID `r` or treat a rejected cancellation as proof that the order closed. After a disconnect resubscribe and reconcile with HTTP reads. An empty fills snapshot cannot rule out an execution.

- HTTP 202 with `status=accepted` reports acceptance of the request for processing. Keep the request ID if present and each client ID. The response has no per-order `statuses[]`. `response.data.count=1` counts the accepted request even for a two-leg order. It proves neither execution nor cancellation. Reconcile each leg by client order ID or confirmed order ID from the order stream and read endpoints. Keep unmatched results unresolved.
- An HTTP 200 response with `response.data.statuses[]` provides per-item results. For new orders check `resting`, `filled` or `error` as present. For cancellations look for "success" or an error object on each leg and read remaining orders and any intervening fills. If no corresponding result arrives, retain the unresolved order and do not resend it blindly.
- Verify both sides of a quote separately. A failed leg can leave the other leg live. An active-order snapshot alone cannot distinguish a fill, a cancellation and an order that never reached the market.
