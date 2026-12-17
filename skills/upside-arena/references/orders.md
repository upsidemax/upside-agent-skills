# Arena order and fill reconciliation

Use this reference to place, cancel and reconcile orders for an Arena participant. The Arena launcher trades for a saved profile with its registered agent wallet. Keep the participant's exact account throughout. Never use Mainnet defaults or another host to get around an unavailable endpoint.

## Launcher commands

Run from the repo root with `ARENA="$PWD/skills/upside-arena/scripts/arena.py"`. For every trading preview append `--passphrase-file "$HOME/.private/arena.pass"` or the approved agent `--wallet-command` path. Each row gives the base arguments for `python3 "$ARENA"`. `--env dev` is the default.

| Goal | Arguments | Result |
|---|---|---|
| Read the book and steps | `book --contract BTC-USDC --depth 10` | Displayed bids, asks, markPrice, priceStep, sizeStep and maxOrderSize |
| Preview a limit order | `order --name Luna --contract BTC-USDC --side buy --price 45000 --size 0.001 --tif alo` | `prompt`, the unsigned `action` and `executeCommand`. Nothing is sent. |
| Preview a bounded market buy | `order --name Luna --contract BTC-USDC --side buy --market --price 45000 --size 0.001` | IOC with a buy ceiling of 45000 |
| Modify by exchange ID | `modify --name Luna --contract BTC-USDC --oid 27148175 --price 45100` | Change price only |
| Modify by client ID | `modify --name Luna --contract BTC-USDC --cloid 10000001 --size 0.002` | Set total size including fills |
| Preview an agent action | `action --name Luna --json '{"type":"cancelAll","a":1}'` | Show the exact raw action for approval |
| Read another info type | `info --json '{"type":"marketState","asset":"1"}'` | Unsigned Dev read, returns the wire response under `data` |
| Submit a preview | the returned `executeCommand`, unchanged | Check `state` and the returned status or batch statuses. Direct orders also attempt a live readback. |
| List open orders | `orders --name Luna --contract BTC-USDC` | Active orders with raw and displayed price and size |
| List executions | `fills --name Luna --limit 50` | Recent fills with execId, orderId, fee and realizedPnl |
| Cancel by client ID | `cancel --name Luna --contract BTC-USDC --cloid 10000001` | Preview, then `executeCommand` returns `cancelled` or `rejected` |
| Cancel by order ID | `cancel --name Luna --contract BTC-USDC --order-id 27148175` | Same two steps |

The [general order guide](../../upside-trading/references/place-order.md) defines the wire format. Use the Arena launcher on Dev for every signature. `orders` and `fills` also accept `--address "$OWNER_ADDRESS"` for a public read. Use the profile's `--passphrase-file` or `--wallet-command` when applicable.

- `order` accepts `--side buy` or `--side sell`, display price and size, and optional `--reduce-only`. Choose `--tif gtc` (default), `alo`, `ioc`, `fok` or `--market`. A market order uses IOC with a required price bound. Confirm the maximum buy or minimum sell price.
- [Modify](../../upside-trading/references/place-order.md#modify) with exactly one of `--order-id` (alias `--oid`) or `--cloid`. Supply price, size or both in display units. Omitted fields stay unchanged. Check fills first. The new total includes filled quantity. Re-read the order after execution.
- Use [cancel and cancelAll](../../upside-trading/references/cancel-order.md), [TP/SL and triggers](../../upside-advanced/references/tpsl.md), [leverage](../../upside-trading/references/place-order.md#updateleverage) and the [action index](../../upside-advanced/references/api-index.md#exchange) for raw payloads. `action --json` takes one unsigned agent action, including a batch in a single order action. Supply raw units and check all legs, trigger sources, prices, quantities and fees before approval. Omit envelope fields. The launcher adds the nonce, signature and supported sync flag. It does not provide main-wallet withdrawals, sends or transfers.

The `action --json` preview shows raw wire values. Verify units and risk parameters against the [trading reference](../../upside-trading/references/place-order.md) and [advanced reference](../../upside-advanced/references/api-index.md) before approval.

For example, preview a position stop or a leverage change after verifying the contract and position. Replace the illustrative values before previewing.

```bash
python3 "$ARENA" action --name Luna --passphrase-file "$HOME/.private/arena.pass" --json '{"type":"tpSl","a":1,"positionSide":0,"isPositionTpsl":true,"slPrice":"80000","slLimitPrice":"80000","slOrderType":1,"slTriggerType":0}'
python3 "$ARENA" action --name Luna --passphrase-file "$HOME/.private/arena.pass" --json '{"type":"updateLeverage","a":1,"leverage":3}'
```

Preview without `--execute`, show the owner the exact action and its display units, then run the returned command unchanged after approval. Each command uses a single-use local preview valid for ten minutes. Changes invalidate the checksum. After an uncertain result, check orders, fills or settings before previewing again and obtaining fresh approval. New order legs without a client ID receive one in the preview. Each ID is sent at most once across direct and raw orders for the same profile. A reused ID stops the entire batch before submission. A modify or cancel references an existing ID without consuming another placement ID. Reconcile an uncertain send before deciding on any replacement.

The gateway enforces campaign rules. Inspect all batch statuses separately and check `status.errorCode` for settings. `accepted-unconfirmed` and an empty readback leave the outcome unresolved. For settings, verify the resulting account configuration.

## Choose the signer

Arena profiles under the same local user share nonce allocation per environment, chain and signer, including custom state directories. Coordinate nonce use separately with any other device or external client using that signer.

Registration, test funds, API Wallet creation and agent authorization are page-only. To trade, import only the agent key already issued for an API Wallet authorized on the [Arena page](https://dev.upsidemax.xyz/arena), using a private 0600 file and the launcher’s `import-agent` command. That command only creates a local trading profile; it cannot enroll, claim funds, create a wallet or authorize an agent. Never paste keys into chat. Only the authorized agent may sign. For expired or missing delegation, return to the page for reauthorization. Never export an Arena key for generic examples.

## Safety checks

- Each preview binds the current stage, data phase and stage version. If these change, check the receipt and request a new preview and approval. Do not replay a stale command. Execution rechecks phase and delegation after signing.
- To open or change exposure, including leverage and mixed batches, the current phase must have a registered participant, confirmed funding and applied HP. The signup deadline alone does not disqualify an existing trader. Cancellations, orders whose every leg has `r: true`, and public reads do not require a ready registration. Signing still requires a live agent.
- The launcher blocks fund movement (including protocol transfers), account operations, authorization changes and Arena writes before preview, signing and submission. These checks include nested actions. Cancellations and all-reduce-only orders reject extra fields, including child actions. Use ASCII field and action names. New trade types can pass the denylist, but new meanings and name collisions require review. Confirm the meaning of each action before using it. Never include credentials in raw JSON, even nested in an order.

## Read account scope

Send each query to `POST /info` on `https://api-dev.upsidemax.xyz`. Replace "1234" with the resolved account ID.

```json
{"type":"userAccount","accountId":"1234","marketDeployerId":0}
```

The integer `marketDeployerId` is required even for the account-wide view. Omission can yield HTTP 400 `MISSING_PARAM`. Zero returns account balances and portfolio groups. For positions and margin, use a positive ID returned by `{"type":"userMarketDeployers","accountId":"1234"}`, for example `{"type":"userAccount","accountId":"1234","marketDeployerId":1}` for MD1.

## Before quoting

Check the live stage, chosen signer’s authority, owner-approved risk limits, funding, HP and outstanding orders. Resolve the main address to its account ID. Request `{"type":"configs"}` from `POST /info`. Every open pair in this unfiltered catalog is eligible for Arena. Use `contracts[].status == "Active"` and a `listingTime` of zero or no later than now in milliseconds. Keep future listings separate. Do not filter on coin status, a fixed quote asset, market deployer or the Arena display selection. Match the requested name to exactly one active contract and use its own IDs, market and settlement coin. Resolve ambiguity before quoting. A listing alone does not authorize a trade.

## Order and cancellation actions

These unsigned examples illustrate structure only. Replace all prices, sizes, contract IDs and client IDs. The sample values are arbitrary and may fail minimum notional or tick requirements.

```json
{"type":"order","orders":[{"a":1,"b":true,"p":"100","s":"100","r":false,"t":{"limit":{"tif":"Alo"}},"c":"10000001"},{"a":1,"b":false,"p":"101","s":"100","r":false,"t":{"limit":{"tif":"Alo"}},"c":"10000002"}],"grouping":"na"}
```

Use the integer contract ID in `a`, `b=true` for a buy or `b=false` for a sell, and `r=false` for a regular order that can increase exposure. Use positive raw integer strings for `p` and `s`, and a distinct nonzero decimal int64 string in `c` for each quote. `Alo` is post-only. A quote that would cross may be rejected. Multiply the displayed price by 10^priceScale and the displayed quantity by 10^qtyScale using exact decimal arithmetic. Check that the results are integers aligned to tickSize and stepSize. For example, with qtyScale 4, a displayed quantity of 0.01 becomes `"100"` on the wire. Reject fractional raw units instead of rounding. Values read from the book are already raw. Never scale them twice. For each regular order compare `int(p) × int(s) × int(contract.notionalScaleMultiplier)` directly with `configs.minNotionalValue` in settlement-coin atomic units. A zero minimum disables this check. Check the current size, position and price limits too.

Before submission, verify the chosen signer's authority for the registered main account again. Stop on expired or ambiguous authorization. The launcher, or another approved trading client, sends JSON to `POST /exchange` with the unsigned object under `action`, a fresh integer millisecond `nonce` and its matching `signature` object. Keep signing inside that client. For orders and cancellations the optional top-level boolean `sync` requests a synchronous result when true or asynchronous acceptance when false. Handle the actual HTTP reply in either case. Never repeat a request to change the response mode.

For an approved cancellation send the original client order ID for the same account and contract.

```json
{"type":"cancelByCloid","cancels":[{"a":1,"cloid":"10000001"}]}
```

## Read back orders and fills

Use these unsigned `POST /info` reads on the same host. The trading client resolves the account ID from the participant's registered main address and supplies the market scope for that contract.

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

A client that streams should subscribe **before** submitting on the Dev WebSocket to `orderUpdates` and `userFills` with `user` set to the lowercase registered main address. For example, send `{"method":"subscribe","subscription":{"type":"orderUpdates","user":"0x1111111111111111111111111111111111111111"}}` with the real public address, then subscribe separately to `userFills`. A subscription acknowledgement gives no order result. Match `orderUpdates` entries by `cid` (the submitted `c`) or known order ID. A rejected placement can carry `st="Rejected"` and `id="-1"` with no history row. If `cid` is absent and there is no usable order ID, match `n` (the signed nonce) and `si` (the zero-based batch index) to the original request in the same account. Keep the nonce and item order for this purpose. Never correlate on the debug request ID `r` or treat a rejected cancellation as proof that the order closed. After a disconnect resubscribe and reconcile with HTTP reads. An empty fills snapshot cannot rule out an execution.

- HTTP 202 with `status=accepted` reports acceptance of the request for processing. Keep the request ID if present and each client ID. The response has no per-order `statuses[]`. `response.data.count=1` counts the accepted request even for a two-leg order. It proves neither execution nor cancellation. Reconcile each leg by client order ID or confirmed order ID from the order stream and read endpoints. Keep unmatched results unresolved.
- An HTTP 200 response with `response.data.statuses[]` provides per-item results. For new orders check `resting`, `filled` or `error` as present. For cancellations look for "success" or an error object on each leg and read remaining orders and any intervening fills. If no corresponding result arrives, retain the unresolved order and do not resend it blindly.
- Verify both sides of a quote separately. A failed leg can leave the other leg live. An active-order snapshot alone cannot distinguish a fill, a cancellation and an order that never reached the market.
