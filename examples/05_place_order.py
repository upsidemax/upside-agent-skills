#!/usr/bin/env python3
"""
05_place_order.py — place a limit order.

Order envelope shape:
  {
    "type": "order",
    "grouping": "na",
    "orders": [
      {
        "a": <contractId int>,
        "b": <bool>,             # true=buy, false=sell
        "p": "<price string>",   # limit price (str, backend expects decimal-as-string)
        "s": "<size string>",    # order size
        "r": <bool>,             # reduce-only?
        "c": "<decimal int64>",      # optional client order id
        "t": {"limit": {"tif": "Gtc"}}   # or "Ioc", "Fok", "Alo"
      }
    ]
  }

Inspect each synchronous result, including business rejections under HTTP 200.

The signing key is read from `.env` (USER_PRIVATE_KEY, written by
01_register.py) — never pass a private key on the command line.

Usage:
  python3 examples/05_place_order.py [contractId] [price] [size] [side]

  price / size: raw integers (see configs priceScale / qtyScale)
  side: "buy" (default) or "sell"
"""

import sys

from common import BASE_URL, require_user_wallet, send_exchange, single_status


def main():
    pk, addr, _ = require_user_wallet()
    contract_id = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    price       = sys.argv[2]       if len(sys.argv) > 2 else "100"
    size        = sys.argv[3]       if len(sys.argv) > 3 else "1"
    side        = sys.argv[4]       if len(sys.argv) > 4 else "buy"
    is_buy      = side.lower() in ("buy", "b", "long", "true")

    action = {
        "type": "order",
        "grouping": "na",
        "orders": [{
            "a": contract_id,
            "b": is_buy,
            "p": price,
            "s": size,
            "r": False,
            "t": {"limit": {"tif": "Gtc"}},
        }],
    }
    print(f"→ POST {BASE_URL}/exchange   (signer {addr})")
    print(f"   {'buy' if is_buy else 'sell'} contract={contract_id} price={price} size={size}")
    code, r = send_exchange(pk, action, sync=True)
    print(f"\nhttp {code}")
    print(f"body {r}")

    result = single_status(code, r)
    if isinstance(result, dict) and "errorCode" in result:
        raise SystemExit(f"Order rejected: {result['errorCode']} {result.get('error')}")
    if code == 202:
        print(f"\n✓ order accepted at HTTP layer.")
        print(f"   Now query userOrders to confirm it entered the book:")
        print(f"     python3 examples/06_cancel_order.py list <accountId>")


if __name__ == "__main__":
    main()
