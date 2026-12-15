# WebSocket response examples

Illustrative frames from the API guide. Match the returned channel and inspect the data shape before decoding. See [subscriptions](channels.md).

## all-markets

[`allMarkets`](https://docs.upsidemax.xyz/websocket/all-markets)

```json
{
  "msg": "AllMarkets",
  "channel": "allMarkets",
  "data": {
    "ts": 1754453600000,
    "markets": [
      {
        "asset": "1",
        "oraclePx": "1012",
        "markPx": "1010",
        "vol24h": "30000",
        "priceChangePct": "-5.1234"
      },
      {
        "asset": "2",
        "oraclePx": "500",
        "markPx": "500",
        "vol24h": "0",
        "priceChangePct": "0.0000"
      }
    ]
  }
}
```

## bbo

[`bbo`](https://docs.upsidemax.xyz/websocket/bbo)

```json
{
  "channel": "bbo",
  "ts": 1782279307885,
  "data": {
    "asset": "1",
    "time": 1782279300000,
    "bbo": [
      {
        "px": "1133770",
        "sz": "5",
        "n": 3
      },
      {
        "px": "1133780",
        "sz": "2",
        "n": 1
      }
    ]
  }
}
```

## candle

[`candle`](https://docs.upsidemax.xyz/websocket/candle)

```json
{
  "channel": "candle",
  "ts": 1782279307885,
  "data": {
    "s": "1",
    "i": "1m",
    "t": 1782279300000,
    "T": 1782279360000,
    "o": "110",
    "c": "70",
    "h": "110",
    "l": "70",
    "v": "15",
    "n": 6,
    "closed": false
  }
}
```

## config

[`config`](https://docs.upsidemax.xyz/websocket/config)

```json
{
  "msg": "ConfigChanged",
  "channel": "config",
  "data": [
    {
      "entityType": 3,
      "entityId": "10000001",
      "version": 42,
      "operation": 3
    }
  ],
  "ts": 1782279307885
}
```

## l2-book

[`l2Book`](https://docs.upsidemax.xyz/websocket/l2-book)

```json
{
  "channel": "l2Book",
  "ts": 1782270780000,
  "data": {
    "asset": "1",
    "time": 0,
    "markPx": "0",
    "oraclePx": "0",
    "group": 0,
    "depthTruncated": false,
    "levels": [
      [
        {
          "px": "200",
          "sz": "20",
          "n": 2
        },
        {
          "px": "100",
          "sz": "10",
          "n": 1
        }
      ],
      []
    ]
  }
}
```

## open-orders

[`openOrders.0xabc...123`](https://docs.upsidemax.xyz/websocket/open-orders)

```json
{
  "msg": "OpenOrdersSnapshot",
  "channel": "openOrders.0xabc...123",
  "data": {
    "type": "userOrders",
    "accountId": "5",
    "marketDeployerId": 1,
    "contractIdFilter": 0,
    "truncated": false,
    "orders": [
      {
        "id": "6",
        "clientOrderId": "0",
        "accountId": "5",
        "contractId": 1,
        "marginMode": "C",
        "positionSide": "OneWay",
        "orderSide": "B",
        "orderType": "L",
        "timeInForce": "Gtc",
        "price": "50",
        "size": "10",
        "originalSize": "10",
        "leverage": "10",
        "status": "Open",
        "reduceOnly": false
      }
    ]
  },
  "ts": 1782279307885
}
```

## order-updates

[`orderUpdates.0xabc...123`](https://docs.upsidemax.xyz/websocket/order-updates)

```json
{
  "msg": "OrderHistorySnapshot",
  "channel": "orderUpdates.0xabc...123",
  "data": {
    "rows": [],
    "count": 0
  },
  "ts": 1782279307885
}
```

## ticker

[`ticker.1`](https://docs.upsidemax.xyz/websocket/ticker)

```json
{
  "msg": "Ticker",
  "channel": "ticker.1",
  "data": {
    "asset": "1",
    "lastPx": "1010",
    "openPx": "1000",
    "priceChange": "10",
    "priceChangePct": "1.0000",
    "highPx": "1010",
    "lowPx": "990",
    "volume": "30000",
    "count": 3,
    "windowStartMs": 1754367200000,
    "fundingRate": "125",
    "fundingTime": 1754450000000,
    "markPx": "1010",
    "oraclePx": "1012"
  },
  "ts": 1754453600000
}
```

## trades

[`trades`](https://docs.upsidemax.xyz/websocket/trades)

```json
{
  "channel": "trades",
  "ts": 1782279307885,
  "data": [
    {
      "asset": "1",
      "px": "1133770",
      "sz": "5",
      "time": 0,
      "side": "B",
      "tid": 8842931,
      "height": 1832004,
      "txIndex": 2
    }
  ]
}
```

## user-account

[`userAccount.0xabc...123`](https://docs.upsidemax.xyz/websocket/user-account)

```json
{
  "msg": "UserAccount",
  "channel": "userAccount.0xabc...123",
  "data": {
    "type": "userAccount",
    "accountId": "1",
    "marketDeployerId": 1,
    "crossEquity": "1000000000000",
    "marginAvailable": "1000000000000",
    "totalPositionIM": "643246",
    "crossPositionMM": "0",
    "crossCollaterals": [
      {
        "coinId": 1,
        "amount": "1000000000000"
      }
    ],
    "positions": [
      {
        "contractId": 1,
        "size": "5",
        "leverage": "10",
        "unrealizedPnl": "0",
        "mm": "0"
      }
    ]
  },
  "ts": 1782279307885
}
```

## user-fills

[`fills.0xabc...123`](https://docs.upsidemax.xyz/websocket/user-fills)

```json
{
  "msg": "TradeFill",
  "channel": "fills.0xabc...123",
  "data": [
    {
      "c": 1,
      "aid": "15",
      "rid": "12",
      "b": "B",
      "p": "1133770",
      "s": "5",
      "e": "8842931",
      "sp": "-5",
      "ps": 0
    }
  ],
  "ts": 1782279307885
}
```

## user-vault-updates

[`userVaultUpdates.0x7a1c000000000000000000000000000000000002`](https://docs.upsidemax.xyz/websocket/user-vault-updates)

```json
{
  "msg": "UserVaultUpdates",
  "channel": "userVaultUpdates.0x7a1c000000000000000000000000000000000002",
  "data": {
    "isSnapshot": true,
    "user": "0x7a1c000000000000000000000000000000000002",
    "updates": [],
    "count": 0
  },
  "ts": 1778889000000
}
```
