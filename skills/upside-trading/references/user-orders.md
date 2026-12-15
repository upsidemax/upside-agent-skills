# User orders and history

Use `python3 examples/06_cancel_order.py list ACCOUNT_ID` for Market Deployer 1 or post to /info.

```json
{"type":"userOrders","accountId":"5","marketDeployerId":1,"contractId":0}
```

Market Deployer 0 spans all joined deployers. Contract 0 spans all contracts. Check for errors before interpreting orders[]. Include resting and untriggered conditional orders. Show id, clientOrderId, contractId, orderSide, status, price and remaining size. Use originalSize minus size for filled quantity. Convert raw units with configs.

## Reconcile an order

1. Find a resting order by exchange ID via ordersByIds or client ID via ordersByCloids. These omit unmatched, terminal and untriggered orders. Use userOrders for all active orders.
2. Check orderHistory and userFills for terminated orders and executions. An empty list alone cannot establish the outcome. Subscribe to orderUpdates before new writes.
3. Query userAccount for positions. In HEDGE mode preserve separate L and S rows per contract. A position count cannot confirm any individual fill.

See [query bodies](../../upside-advanced/references/api-index.md#info), [modify](place-order.md#modify) and [cancel](cancel-order.md).
