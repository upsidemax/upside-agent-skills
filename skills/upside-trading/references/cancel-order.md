# Cancel orders

Look up [active orders](user-orders.md), match account, contract and exact order ID. Show the affected scope. Follow [confirmation](../../upside-onboarding/_shared/confirming-response.md) before bulk cancellation.

```json
{"type":"cancel","cancels":[{"a":1,"o":3},{"a":1,"c":"1778763737044"}]}
```

Use one identifier per item. The exchange ID o is numeric. For an explicit cancelByCloid use the longer field name.

```json
{"type":"cancelByCloid","cancels":[{"a":1,"cloid":"1778763737044"}]}
```

Use `python3 examples/06_cancel_order.py cancel 1 3` only for that confirmed target. For synchronous cancel inspect each response.data.statuses entry for the string "success" or an error object (11051 means order ID missing). Reconcile missing orders against orderHistory and userFills.

## cancelAll

Use `{"type":"cancelAll","a":1}` for one contract or `{"type":"cancelAll","contracts":[1,2]}` for several. Never combine the fields. Inspect limitCancelled and conditionalCancelled plus per-contract statuses for multiple contracts. Review [cancelAll](https://docs.upsidemax.xyz/exchange/cancel-all) for filters.

All three actions support envelope sync. HTTP 202 only acknowledges receipt. Reconcile via orderUpdates and userOrders. For a specific conditional leg see [TP/SL](../../upside-advanced/references/tpsl.md).
