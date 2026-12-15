#!/usr/bin/env python3
"""
07_ws_subscribe.py — subscribe to WebSocket channels.

The WebSocket uses a JSON subscribe protocol. Send:
    {"method":"subscribe","subscription":{"type":"<channel>","<param>":"<value>"}}

Backend replies with a subscription ACK on channel "subscriptionResponse":
    {"channel":"subscriptionResponse","data":{"method":"subscribe","subscription":{…}}}

Then subsequent messages arrive on `channel: "<channel>"` with `data: {…}`.

Run with --help for all channels. Personal channels take a wallet address.

Usage:
  python3 examples/07_ws_subscribe.py <channel_type> [--asset 1] [--duration 30]

Examples:
  python3 examples/07_ws_subscribe.py l2Book --asset 1
  python3 examples/07_ws_subscribe.py trades --asset 1 --duration 60
  python3 examples/07_ws_subscribe.py config
"""

import argparse
import json
import time

import websocket

from common import BASE_URL, WS_URL


MARKET = ("l2Book", "bbo", "trades", "ticker", "candle")
PERSONAL = ("openOrders", "orderUpdates", "userAccount", "userFills", "userVaultUpdates")


def build_subscription(chan, asset, interval, address=None, md=1):
    sub = {"type": chan}
    if chan in MARKET:
        sub["asset"] = str(asset)
    if chan == "candle":
        sub["interval"] = interval
    if chan in PERSONAL:
        if not address:
            raise ValueError(f"{chan} requires --address")
        sub["user"] = address
    if chan == "userAccount":
        sub["marketDeployerId"] = md
    return sub


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("channel", choices=MARKET + PERSONAL + ("config", "allMarkets"))
    ap.add_argument("--asset", default="1", help="contractId as string (l2Book/bbo/trades/ticker/candle only)")
    ap.add_argument("--interval", default="1m", help="candle interval, e.g. 1m/5m/1h")
    ap.add_argument("--address", default=None, help="wallet address for personal channels")
    ap.add_argument("--md", type=int, default=1, help="userAccount marketDeployerId")
    ap.add_argument("--duration", type=int, default=15, help="how many seconds to listen")
    args = ap.parse_args()

    try:
        sub = build_subscription(args.channel, args.asset, args.interval, args.address, args.md)
    except ValueError as exc:
        ap.error(str(exc))

    print(f"→ WS connect  {WS_URL}")
    # Send a User-Agent: handshakes without one are refused with 403.
    ws = websocket.create_connection(
        WS_URL, timeout=8,
        header=["User-Agent: Mozilla/5.0 (upside-dex-skills)"],
        origin=BASE_URL,
    )
    payload = {"method": "subscribe", "subscription": sub}
    print(f"→ send  {json.dumps(payload)}")
    ws.send(json.dumps(payload))

    ws.settimeout(1.0)
    print(f"← listening for {args.duration}s…")
    end = time.time() + args.duration
    count = 0
    while time.time() < end:
        try:
            msg = ws.recv()
            print(f"  [{count}] {msg[:400]}")
            count += 1
        except websocket.WebSocketTimeoutException:
            continue
    ws.close()
    print(f"\n✓ received {count} message(s)")


if __name__ == "__main__":
    main()
