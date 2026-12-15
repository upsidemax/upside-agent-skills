# Channels

Send `{"method":"subscribe","subscription":{"type":"ticker","asset":"1"}}`. Replace the subscription with the [channel-specific object](../../upside-advanced/references/api-index.md#websocket). Wait for subscriptionResponse and handle errors. Use the same object to unsubscribe.

| Type | Parameters | Use |
|---|---|---|
| l2Book | asset, optional group from configs.digitMerge | Replace the entire book on each snapshot |
| bbo, trades, ticker | asset as contract ID string | Best quotes, executions or contract statistics |
| candle | asset and interval | OHLCV |
| allMarkets, config | none | Cross-market prices or configuration events |
| openOrders, orderUpdates | user | Open orders or lifecycle updates |
| userFills, userVaultUpdates | user | Executions or vault changes |
| userAccount | user and numeric marketDeployerId | Account state for one deployer |

Subscriptions use userFills but pushes use `fills.<address>`. Ticker pushes use `ticker.<asset>`. Candle fields are i, o, h, l, c and v. The userVaultUpdates feed covers ULP only.

Use a registered lowercase wallet address for user. Treat personal feeds as public. After reconnect resubscribe and reconcile account state, active orders, history and fills. The initial orderUpdates history can be empty.

```bash
python3 examples/07_ws_subscribe.py allMarkets
python3 examples/07_ws_subscribe.py ticker --asset 1
python3 examples/07_ws_subscribe.py userAccount --address "$ADDRESS" --md 1
```
