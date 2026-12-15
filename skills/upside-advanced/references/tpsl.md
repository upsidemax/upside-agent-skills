# Position TP/SL

Read userAccount for the target Market Deployer and confirm contract, position side, size and trigger source. Use positionSide **0 ONE_WAY, 1 LONG, 2 SHORT**. For a long, TP is above and SL below the reference price. Reverse for a short. Follow [confirmation](../../upside-onboarding/_shared/confirming-response.md).

```json
{"type":"tpSl","a":1,"positionSide":0,"isPositionTpsl":true,"tpPrice":"90000","tpLimitPrice":"90000","tpOrderType":1,"tpTriggerType":0,"slPrice":"80000","slLimitPrice":"80000","slOrderType":1,"slTriggerType":0}
```

- For each active leg provide raw trigger and positive execution prices and an integer OrderType (1 limit GTC, 2 market IOC with a price bound). TriggerType is 0 mark or 1 oracle. Last price is invalid. Omit unused legs. Position-level TP/SL excludes openTp/openSl fields.
- `python3 examples/09_tpsl.py CONTRACT TP_RAW [SL_RAW]` uses ONE_WAY, mark triggers and limit execution at each trigger price. A trigger never guarantees a fill. For partial size or other execution limits see [tpSl](https://docs.upsidemax.xyz/exchange/tp-sl).
- Omit sync. Check response.data.errorCode before recording tpOrderId and slOrderId. Confirm via userOrders and orderUpdates.
- `{"type":"cancelTpSl","a":1,"positionSide":0}` removes position TP/SL. Use [cancelConditional](https://docs.upsidemax.xyz/exchange/cancel-conditional) for a single leg. Verify remaining orders.
