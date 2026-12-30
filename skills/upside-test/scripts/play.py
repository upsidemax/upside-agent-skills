#!/usr/bin/env python3
"""
play.py — UpsideMAX one-command experience launcher.

A thin orchestration layer over examples/common.py. Each subcommand runs one
self-contained flow end-to-end and prints a friendly, plain-language summary.
Output is written for a person trying the product, not a debug log.

Targets Devnet (https://api-dev.upsidemax.xyz, chainId 9767) by default. Set
UPSIDE_BASE_URL=https://api.upsidemax.xyz to run it on Mainnet (real funds). The
other skills and examples default to Mainnet; this launcher alone defaults to
Devnet. Registration needs an invitation code (UPSIDE_INVITE_CODE) on Mainnet; a
new account starts with a zero balance and must be funded before it can trade.

A session wallet is persisted per environment to ~/.upside_test.<host>.json
(mode 600) so flows chain together: run `register` once, then `order` /
`positions` / `cancel` reuse it. The private key is never printed.

Common commands:
  menu | register | full | order | close | positions | orders | cancel
  status | ws <channel> | ticker | explain <topic> | tour | export | reset
"""

import argparse
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

# Reuse the helpers in examples/ (common.py imports eip712 by name,
# so the examples dir must be on sys.path).
_EXAMPLES = Path(__file__).resolve().parents[3] / "examples"
sys.path.insert(0, str(_EXAMPLES))

# The test drive runs on Devnet unless UPSIDE_BASE_URL says otherwise. Set before
# importing common, which reads it once.
os.environ.setdefault("UPSIDE_BASE_URL", "https://api-dev.upsidemax.xyz")

_DEPS = ["eth-account", "eth-keys", "eth-utils", "eth-hash[pycryptodome]", "requests", "websocket-client"]

def _ensure_deps():
    """Self-bootstrap: install the Python dependencies on first run so the skill
    works from a single command (Claude Code plugins don't run setup scripts)."""
    try:
        import eth_account, eth_keys, requests  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    print("Installing Python dependencies (first run, ~20s)…", flush=True)
    import subprocess
    # Try a normal install (works inside a venv); fall back to --user for system Python.
    for extra in ([], ["--user"]):
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *extra, *_DEPS])
        if r.returncode == 0:
            return

_ensure_deps()
try:
    import requests
    from eth_keys import keys
    from common import (
        BASE_URL, DEVNET_BASE_URL, WS_URL, INVITE_CODE, FUNDING_HINT, api_url,
        new_wallet, send_exchange, single_status, info, register_account,
        get_balance, get_all_balances, format_amount, get_contract, configs,
    )
except ModuleNotFoundError as e:
    print(f"! Could not import '{e.name}' even after installing dependencies.")
    print("  Install manually, then retry:  pip install " + " ".join(f"'{d}'" for d in _DEPS))
    sys.exit(1)

_HOST = BASE_URL.split("://", 1)[-1].split("/", 1)[0]
SESSION = Path.home() / f".upside_test.{_HOST}.json"
# Reuse existing Devnet wallets in place, including pre-Mainnet sessions.
if BASE_URL == DEVNET_BASE_URL and not SESSION.exists():
    for legacy_name in (".upside_test.dev.upsidemax.xyz.json", ".upside_test.json"):
        legacy = Path.home() / legacy_name
        if legacy.exists():
            SESSION = legacy
            break
# Reuse a Mainnet wallet saved before the API moved to api.upsidemax.xyz.
if _HOST == "api.upsidemax.xyz" and not SESSION.exists():
    legacy = Path.home() / ".upside_test.upsidemax.xyz.json"
    if legacy.exists():
        SESSION = legacy
MD = 1  # market deployer used for trading


# ── session wallet ───────────────────────────────────────────

def load_session():
    if SESSION.exists():
        try:
            return json.loads(SESSION.read_text())
        except ValueError:
            return None
    return None


def save_session(data):
    SESSION.write_text(json.dumps(data, indent=2))
    SESSION.chmod(0o600)   # holds the private key


def _new_session(pk, addr, aid):
    save_session({"private_key": pk.to_hex(), "address": addr, "account_id": str(aid),
                  "base_url": BASE_URL})


def _update_session(**kw):
    s = load_session() or {}
    s.update(kw)
    save_session(s)


def _pk_from(sess):
    h = sess["private_key"]
    return keys.PrivateKey(bytes.fromhex(h[2:] if h.startswith("0x") else h))


def _short(addr):
    return f"{addr[:6]}…{addr[-4:]}" if addr and len(addr) > 12 else addr


# ── contract picker ──────────────────────────────────────────

_PICKED = None

def pick_contract():
    """Choose a live, USDC-settled contract to demo with — prefer BTC/ETH/SOL that
    are priceReady — instead of blindly hardcoding an id that may be dormant."""
    global _PICKED
    if _PICKED:
        return _PICKED
    cts = [c for c in (configs().get("contracts") or [])
           if c.get("quoteCoinId") == 1 and c.get("status") == "Active"]
    by_name = {c["name"]: c for c in cts}
    for name in ("BTC-USDC", "ETH-USDC", "SOL-USDC"):
        c = by_name.get(name)
        if c and info({"type": "marketState", "asset": str(c["contractId"])}).get("priceReady"):
            _PICKED = (c["contractId"], c["name"])
            return _PICKED
    # fall back to the first named major, else the first active USDC contract, else id 1
    for name in ("BTC-USDC", "ETH-USDC", "SOL-USDC"):
        if name in by_name:
            _PICKED = (by_name[name]["contractId"], name)
            return _PICKED
    _PICKED = (cts[0]["contractId"], cts[0]["name"]) if cts else (1, "#1")
    return _PICKED


def _contract_name(cid):
    c = get_contract(cid)
    return c["name"] if c else f"#{cid}"


def _mark(cid):
    return int(info({"type": "marketState", "asset": str(cid)}).get("markPx") or 0)


def _best(cid):
    """Best bid / ask (raw price strings) from the REST order book, or (None, None)."""
    lb = info({"type": "l2Book", "asset": str(cid)})
    levels = lb.get("levels") or (lb.get("data") or {}).get("levels") or [[], []]
    bids, asks = (list(levels) + [[], []])[:2]
    return (bids[0]["px"] if bids else None), (asks[0]["px"] if asks else None)


# ── precision (read scales from configs; never hardcode) ─────
#
# The wire protocol is integer-only. A contract carries its own scales:
#   price_raw = display_price × 10^priceScale   (snapped to tickSize)
#   size_raw  = display_size  × 10^qtyScale     (snapped to stepSize)
# and coin amounts use the coin's own szDecimals (handled by format_amount).
# Sending a display value as-if-raw is the classic precision bug — e.g. a BTC
# "sell @ 70000" must go out as p=7000000 (priceScale=2), not 70000. Decimal
# keeps the ×10^n exact (float would drift on values like 0.1).

def _scales(cid):
    """(priceScale, qtyScale, tickSize, stepSize) for a contract, from configs.
    Missing or invalid precision must stop submission."""
    c = get_contract(cid) or {}
    if any(c.get(k) is None for k in ("priceScale", "qtyScale", "tickSize", "stepSize")):
        raise SystemExit(f"Missing configs for contract {cid}")
    return int(c["priceScale"]), int(c["qtyScale"]), int(c["tickSize"]), int(c["stepSize"])


def _to_raw(display, scale, increment):
    raw = Decimal(str(display)) * (10 ** scale)
    if not raw.is_finite() or raw <= 0 or increment <= 0 or raw % increment:
        raise SystemExit(f"Expected a positive multiple of {Decimal(increment) / (10 ** scale)}")
    return int(raw)


def _px_to_raw(display, cid):
    ps, _, tick, _ = _scales(cid)
    return _to_raw(display, ps, tick)


def _sz_to_raw(display, cid):
    _, qs, _, step = _scales(cid)
    return _to_raw(display, qs, step)


def _px_from_raw(raw, cid):
    if raw in (None, "", "—"):
        return "—"
    ps = _scales(cid)[0]
    return f"{Decimal(int(raw)) / (10 ** ps):,.{ps}f}"


def _sz_from_raw(raw, cid):
    if raw in (None, "", "—"):
        return "—"
    qs = _scales(cid)[1]
    s = format(Decimal(int(raw)) / (10 ** qs), 'f')
    return s.rstrip('0').rstrip('.') if '.' in s else s


def do_register():
    if BASE_URL != DEVNET_BASE_URL and not INVITE_CODE:
        print("✗ No invitation code set. Request one from the UpsideMAX team, then set it and retry:")
        print("    export UPSIDE_INVITE_CODE=<your-code>")
        sys.exit(1)
    pk, addr = new_wallet()
    aid = register_account(pk)
    if not aid:
        print(f"✗ Registration failed. Check that {BASE_URL} is reachable, then retry.")
        sys.exit(1)
    _new_session(pk, addr, aid)
    print(f"🎉 Account created   (wallet {_short(addr)}, accountId {aid})")
    print(f"   The private key is saved in {SESSION} (readable only by you) — back it up; it is not shown here.")
    _funding_status(aid)
    return pk, addr, aid


def _funding_status(aid):
    """Report whether the account can trade. Returns the tradeable (MO=1) balance."""
    mo0, mo1 = get_balance(aid)
    if mo1 > 0:
        print(f"💰 {format_amount(mo1)} available to trade.")
    elif mo0 > 0:
        print(f"💰 {format_amount(mo0)} is at the chain level and not tradeable yet — move it in as margin "
                "(enrollUserToMarketDeployer + lockCollateral).")
    else:
        print("⚠  " + FUNDING_HINT)
    return mo1


def ensure_account(auto=True):
    sess = load_session()
    if sess and sess.get("account_id"):
        return _pk_from(sess), sess["address"], sess["account_id"]
    if not auto:
        return None, None, None
    return do_register()


# ── read helpers ─────────────────────────────────────────────

def _open_orders(aid):
    return info({"type": "userOrders", "accountId": str(aid),
                 "marketDeployerId": MD, "contractId": 0}).get("orders") or []


def _positions(aid):
    return info({"type": "userAccount", "accountId": str(aid),
                 "marketDeployerId": MD}).get("positions") or []


def _print_positions(aid):
    positions = _positions(aid)
    if not positions:
        print("Positions none open.")
        return
    print(f"Positions {len(positions)} open:")
    for p in positions:
        side = "Long" if p.get("isLongPosition") else "Short"
        sz = _sz_from_raw(p.get("size"), p.get("contractId"))
        print(f"   {side} {sz} {_contract_name(p.get('contractId'))}"
                f"  at {p.get('leverage')}x  (unrealized PnL {p.get('unrealizedPnl')})")


def _snapshot(aid):
    """Compact account snapshot shown after a state-changing action."""
    mo0, mo1 = get_balance(aid)
    orders = _open_orders(aid)
    positions = _positions(aid)
    print(f"   Account: {format_amount(mo1)} to trade · {len(orders)} open order(s) · {len(positions)} position(s)")


# ── flows ────────────────────────────────────────────────────

# Numbered menu — the number is the selector (`play.py 1` == `play.py full`).
_MENU = [
    ("full", "The whole trading lifecycle in ~30s   ← recommended first"),
    ("order", "Place a trade"),
    ("status", "Balance + open positions at a glance"),
    ("positions", "Your positions + all balances"),
    ("orders", "List your open orders"),
    ("close", "Close your open position(s)"),
    ("cancel", "Cancel one or all open orders"),
    ("ws", "Watch a live feed (l2Book / bbo / trades / candle)"),
    ("ticker", "A compact live price ticker"),
    ("explain", "Plain explanation of a concept"),
    ("tour", "Guided, narrated walkthrough"),
    ("register", "Create a new account"),
    ("reset", "Start over with a brand-new wallet"),
]


def cmd_menu():
    sess = load_session()
    print("=" * 62)
    environment = {"api.upsidemax.xyz": "Mainnet — real funds", "api-dev.upsidemax.xyz": "Devnet"}.get(_HOST, _HOST)
    print(f"UpsideMAX — Test Drive   ({environment})")
    print("=" * 62)
    print("A decentralized perpetual-futures exchange — try the whole flow in single")
    print("steps. Reply with a number below (or the flow name).")
    if sess and sess.get("account_id"):
        aid = sess["account_id"]
        _, mo1 = get_balance(aid)
        print(f"\nSigned in as {_short(sess['address'])} · {format_amount(mo1)} to trade"
                f" · {len(_open_orders(aid))} open order(s) · {len(_positions(aid))} position(s)")
    else:
        print("\nNo account yet — pick 1 (full) and it will register one for you.")
    print()
    for i, (name, description) in enumerate(_MENU, 1):
        print(f"  {i:>2}. {name:<9} {description}")
    print("=" * 62)


_CONCEPTS = {
    "perp": ("Perpetual future", "A futures contract with no expiry — you hold a long/short as long as you keep margin. Price tracks the spot market via funding payments."),
    "leverage": ("Leverage", "Trade a position larger than your collateral. 10x means $100 margin controls a $1,000 position — amplifies both gains and losses."),
    "limit": ("Limit order", "An order at a price you choose. It rests in the book until the market reaches it (or you cancel)."),
    "market": ("Market order", "Fills immediately at the best available price. Fast, but you don't control the exact price."),
    "margin": ("Margin", "Collateral locked to back a position. Cross margin shares one pool; isolated margin fences off a fixed amount per position."),
    "funding": ("Funding", "Periodic payments between longs and shorts that keep the perp price near spot. Paid roughly hourly on UpsideMAX."),
    "mark": ("Mark price", "A manipulation-resistant reference price used for PnL and liquidations — not the last trade price."),
    "tif": ("Time-in-force", "How long an order lives: Gtc (rests until filled/cancelled), Ioc (fill now, cancel the rest), Alo (post-only)."),
}

def cmd_explain(topic=None):
    if not topic or topic not in _CONCEPTS:
        print("Explain a concept — try one of:")
        print("  " + " · ".join(_CONCEPTS))
        return
    title, description = _CONCEPTS[topic]
    print(f"{title} — {description}")


def cmd_status():
    _, addr, aid = ensure_account(auto=False)
    if not aid:
        print("No account yet. Say “try it” or run `register` to start.")
        return
    mo0, mo1 = get_balance(aid)
    print(f"Wallet    {_short(addr)}")
    print(f"Balance   {format_amount(mo1)} available to trade")
    if mo0 > 0:
        print(f"          {format_amount(mo0)} in the ledger layer (not yet tradeable)")
    _print_positions(aid)


def cmd_orders():
    _, _, aid = ensure_account(auto=False)
    if not aid:
        print("No account yet — run `register` or `order` first.")
        return []
    orders = _open_orders(aid)
    if not orders:
        print("You have no open orders.")
        return []
    print(f"You have {len(orders)} open order(s):")
    for o in orders:
        verb = "Buy" if o.get("orderSide") == "B" else "Sell"
        cid = o.get("contractId")
        print(f"   #{o.get('id')}  {verb} {_sz_from_raw(o.get('size'), cid)} {_contract_name(cid)}"
              f" @ {_px_from_raw(o.get('price'), cid)}  ({o.get('status')})")
    return orders


def cmd_positions():
    _, _, aid = ensure_account(auto=False)
    if not aid:
        print("No account yet — run `register` first.")
        return
    _print_positions(aid)
    tradeable = get_all_balances(aid).get(f"MO={MD}", [])
    if tradeable:
        print("Balances  " + ", ".join(format_amount(r["raw"], r) for r in tradeable))


def cmd_order(side="buy", price=None, size="1", contract=None, tif="Gtc",
              show_code=False, again=False):
    pk, _, aid = ensure_account()
    if again:
        last = (load_session() or {}).get("last_order")
        if last:
            side, price, size, contract, tif = (last["side"], last["price"], last["size"],
                                                last["contract"], last["tif"])
    if contract is None:
        contract, _ = pick_contract()
    cname = _contract_name(contract)
    verb = "Buy" if side == "buy" else "Sell"
    is_market = price is None
    state = info({"type": "marketState", "asset": str(contract)})
    if not state.get("priceReady") or (get_contract(contract) or {}).get("status") != "Active":
        print("Market unavailable.")
        return
    if is_market:
        # Zero extra slippage beyond the mark, rounded inward to a valid tick.
        tick = _scales(contract)[2]
        mark = int(state["markPx"])
        cap = mark // tick * tick if side == "buy" else -(-mark // tick) * tick
        if cap <= 0:
            return
        order_obj = {"a": contract, "b": side == "buy", "s": str(_sz_to_raw(size, contract)),
                     "p": str(cap), "r": False, "t": {"market": {}}}
        pricetxt = "at market, bounded by mark"
    else:
        order_obj = {"a": contract, "b": side == "buy",
                     "p": str(_px_to_raw(price, contract)), "s": str(_sz_to_raw(size, contract)),
                     "r": False, "t": {"limit": {"tif": tif}}}
        pricetxt = f"@ {price}"
    action = {"type": "order", "grouping": "na", "orders": [order_obj]}
    if show_code:
        print(json.dumps({"action": action, "sync": True}))
    code, body = send_exchange(pk, action, sync=True)
    result = single_status(code, body)
    if not isinstance(result, dict) or not ("resting" in result or "filled" in result):
        reason = result or body.get("message") or body.get("requestId") or code
        print(f"Order unconfirmed or rejected: {reason}")
        return
    _update_session(last_order={"side": side, "price": price, "size": str(size),
                                "contract": contract, "tif": tif})
    oid = result.get("resting", {}).get("oid")
    if oid:
        print(f"Resting #{oid}: {verb} {size} {cname} {pricetxt}")
    else:
        print("Fill reported", result["filled"])
    _snapshot(aid)
    return oid


def cmd_close():
    _, _, aid = ensure_account(auto=False)
    if not aid:
        print("No account yet.")
        return
    positions = _positions(aid)
    if not positions:
        print("You have no open positions to close.")
        return
    pk = _pk_from(load_session())
    for p in positions:
        cid = p.get("contractId")
        is_long = p.get("isLongPosition")
        mark = _mark(cid)
        tick = _scales(cid)[2]
        bound = -(-mark // tick) * tick if is_long else mark // tick * tick
        if bound <= 0 or not isinstance(is_long, bool):
            print("Cannot determine close price or side.")
            continue
        close_price = str(bound)
        code, r = send_exchange(pk, {"type": "order", "grouping": "na",
                               "orders": [{"a": cid, "b": not is_long, "p": close_price,
                                           "s": str(p.get("size")), "r": True,
                                           "t": {"limit": {"tif": "Ioc"}}}]}, sync=True)
        status = single_status(code, r)
        ok = isinstance(status, dict) and "filled" in status
        print(f"{'✓ Sent close for' if ok else '✗ Could not close'} your {_contract_name(cid)} position")
    time.sleep(2)
    remaining = _positions(aid)
    print(f"Positions now open: {len(remaining)}"
          + ("  (if the book is thin, a close may not fill — check again shortly)" if remaining else ""))
    _snapshot(aid)


def cmd_cancel(oid=None, cancel_all=False):
    _, _, aid = ensure_account(auto=False)
    if not aid:
        print("No account yet.")
        return
    pk = _pk_from(load_session())
    orders = _open_orders(aid)
    if not orders:
        print("Nothing to cancel — you have no open orders.")
        return
    if cancel_all:
        targets = orders
    elif oid is not None:
        targets = [o for o in orders if str(o.get("id")) == str(oid)]
    else:
        print("Specify --oid or --all.")
        return
    if not targets:
        print(f"No open order #{oid}.")
        return
    for o in targets:
        order_id = int(o["id"])
        if o.get("isConditional"):
            code, r = send_exchange(pk, {"type": "cancelConditional", "oid": order_id})
            data = r.get("response", {}).get("data", {})
            ok = (code == 200 and r.get("status") == "ok" and not data.get("errorCode")
                  and data.get("cancelledCount") == 1)
        else:
            action = {"type": "cancel", "cancels": [{"a": o["contractId"], "o": order_id}]}
            code, r = send_exchange(pk, action, sync=True)
            ok = single_status(code, r) == "success"
        print(f"{'✓ Cancelled' if ok else 'Cancellation unconfirmed for'} order #{o.get('id')}")
    _snapshot(aid)


# ── live market (pretty-printed) ─────────────────────────────

_WS_CID = None   # contract being streamed — lets _fmt_ws scale px/sz for display

def _fmt_ws(msg):
    try:
        d = json.loads(msg)
    except ValueError:
        return f"  • {msg[:220]}"
    ch, data = d.get("channel"), d.get("data")
    if ch == "subscriptionResponse":
        return "  ✓ subscription confirmed, waiting for updates…"
    if ch == "error":
        return f"  ✗ {data}"
    if ch == "l2Book" and isinstance(data, dict):
        bids, asks = (data.get("levels") or [[], []])[:2] if len(data.get("levels") or []) == 2 else ([], [])
        bb = f"{_px_from_raw(bids[0]['px'], _WS_CID)}×{_sz_from_raw(bids[0]['sz'], _WS_CID)}" if bids else "—"
        ba = f"{_px_from_raw(asks[0]['px'], _WS_CID)}×{_sz_from_raw(asks[0]['sz'], _WS_CID)}" if asks else "—"
        return f"  📖 mark {_px_from_raw(data.get('markPx'), _WS_CID)} | bid {bb} / ask {ba} | {len(bids)} bid / {len(asks)} ask levels"
    if ch == "trades" and isinstance(data, list):
        out = []
        for t in data:
            arrow = "🟢" + "BUY" if t.get("side") == "B" else "🔴" + "SELL"
            out.append(f"  {arrow} {_sz_from_raw(t.get('sz'), _WS_CID)} @ {_px_from_raw(t.get('px'), _WS_CID)}")
        return "\n".join(out) if out else "  • (no trades)"
    if ch == "candle" and isinstance(data, dict):
        return (f"  🕯 {data.get('i')}  O{_px_from_raw(data.get('o'), _WS_CID)} "
                f"H{_px_from_raw(data.get('h'), _WS_CID)} L{_px_from_raw(data.get('l'), _WS_CID)} "
                f"C{_px_from_raw(data.get('c'), _WS_CID)}  vol {_sz_from_raw(data.get('v'), _WS_CID)}")
    if ch == "bbo" and isinstance(data, dict):
        quotes = [_px_from_raw((level or {}).get("px"), _WS_CID) for level in data.get("bbo", [])]
        return "  bid / ask  " + " / ".join(quotes)
    if ch == "config" and isinstance(data, list):
        configs(force_refresh=True)
        return f"  ⚙ {data}"
    if ch == "allMarkets" and isinstance(data, dict):
        return "  " + json.dumps(data.get("markets", []))
    if str(ch).startswith("ticker.") and isinstance(data, dict):
        return f"  {ch}  last {_px_from_raw(data.get('lastPx'), _WS_CID)}"
    return f"  • {ch}: {json.dumps(data)[:200]}"


def _stream(sub, duration, on_msg):
    import websocket
    try:
        ws = websocket.create_connection(
            WS_URL, timeout=8,
            header=["User-Agent: Mozilla/5.0 (upside-upside-test)"],
            origin=BASE_URL)
    except Exception as e:
        print(f"✗ Couldn't open the live feed: {type(e).__name__}: {str(e)[:120]}")
        print("  Retry in a moment; the handshake must carry a User-Agent header.")
        return 0
    n = 0
    try:
        ws.send(json.dumps({"method": "subscribe", "subscription": sub}))
        ws.settimeout(1.0)
        end = time.time() + duration
        while time.time() < end:
            try:
                n += on_msg(ws.recv())
            except websocket.WebSocketTimeoutException:
                continue
    finally:
        ws.close()
    return n


def cmd_ws(channel, asset="1", interval="1m", duration=15):
    global _WS_CID
    _WS_CID = int(asset) if str(asset).isdigit() else None
    sub = {"type": channel}
    if channel in ("l2Book", "bbo", "trades", "candle", "ticker"):
        sub["asset"] = str(asset)
    if channel == "candle":
        sub["interval"] = interval
    who = _contract_name(int(asset)) if str(asset).isdigit() else asset
    print(f"Connecting to the live {channel} feed for {who}…")

    def on_msg(msg):
        line = _fmt_ws(msg)
        print(line)
        return 0 if ("✓" in line or "•" in line and channel not in ("trades",)) else 1
    print(f"Streaming for {duration}s (Ctrl-C to stop):")
    n = _stream(sub, duration, on_msg)
    print(f"Done — {n} update(s) in {duration}s"
          + ("  (quiet market — try again during active trading)" if n == 0 else ""))


def cmd_ticker(contract=None, duration=15):
    if contract is None:
        contract, _ = pick_contract()
    cname = _contract_name(contract)
    print(f"Live price for {cname} ({duration}s):")

    def on_msg(msg):
        try:
            d = json.loads(msg).get("data") or {}
        except ValueError:
            return 0
        if "markPx" not in d:
            return 0
        levels = d.get("levels") or [[], []]
        bids, asks = (levels + [[], []])[:2]
        mark = _px_from_raw(d.get("markPx"), contract)
        bb = _px_from_raw(bids[0]["px"], contract) if bids else "—"
        ba = _px_from_raw(asks[0]["px"], contract) if asks else "—"
        print(f"  {cname}  mark {mark}  bid {bb} / ask {ba}")
        return 1
    _stream({"type": "l2Book", "asset": str(contract)}, duration, on_msg)


def cmd_tour():
    print("Guided tour — I'll narrate each step of a real trading session.\n")
    steps = [
        ("1) Your identity is a wallet. No email, no password — a keypair signs every request."),
        ("2) Registering (invite on Mainnet only) creates your account. It starts empty — fund it to trade"
           " (Devnet: ask the UpsideMAX team; Mainnet: deposit)."),
        ("3) An order says: buy/sell how much, at what price. It rests until the market meets it."),
        ("4) A fill opens a position; its value moves with the mark price (your PnL)."),
        ("5) You close by trading the opposite side. Cancel removes an unfilled order."),
    ]
    for s in steps:
        print(s)
    print("\nNow running it for real:\n")
    cmd_full()


def cmd_full(contract=None, price=None, size=None):
    print("Running the full experience: account → balance → place a resting order → cancel it.\n")
    pk, _, aid = ensure_account()
    if _funding_status(aid) == 0:
        return
    if contract is None:
        contract, _ = pick_contract()
    print()
    # Post-only avoids crossing at submission. Resting orders can still fill.
    if price is None:
        ps, _, tick, _ = _scales(contract)
        raw = (int(_mark(contract) or 0) * 80 // 100) // tick * tick
        if raw <= 0:
            print("No usable price.")
            return
        price = str(Decimal(raw) / (10 ** ps))
    if size is None:
        c = get_contract(contract) or {}
        raw_px = _px_to_raw(price, contract)
        need = -(-int(configs().get("minNotionalValue", 1)) // (raw_px * int(c.get("notionalScaleMultiplier", 1)))) or 1
        step = int(c.get("stepSize", 1))
        size = _sz_from_raw(-(-need // step) * step, contract)
    oid = cmd_order(side="buy", price=price, size=size, contract=contract, tif="Alo")
    if oid:
        cmd_cancel(oid=oid)


def cmd_export(path=None):
    sess = load_session()
    if not sess or not sess.get("account_id"):
        print("No session to export — run `register` first.")
        return
    dest = Path(path) if path else (_EXAMPLES.parent / ".env")
    dest.write_text(
        f"USER_PRIVATE_KEY={sess['private_key']}\n"
        f"USER_ACCOUNT_ID={sess['account_id']}\n"
        f"UPSIDE_BASE_URL={api_url(sess.get('base_url', BASE_URL))}\n")
    dest.chmod(0o600)
    print(f"✓ Wrote {dest}")
    print("  The examples/ scripts now load this account via common.load_user_wallet().")
    print("  Try: python3 examples/03_check_balance.py")


def cmd_reset():
    if SESSION.exists():
        # Never delete a key: on Mainnet it may hold real funds. Move it aside instead.
        backup = SESSION.with_name(f"{SESSION.stem}.{int(time.time())}.json")
        SESSION.rename(backup)
        print(f"Done — the saved wallet was moved to {backup}. The next flow starts fresh.")
    else:
        print("Nothing to reset — no saved wallet.")


# ── next-step nudges ─────────────────────────────────────────

_NUDGES = {
    "register": "fund the account, then place your first trade with `order` or run `full`.",
    "order": "`orders` to review it, `close`/`cancel` to exit, or `positions` to see your account.",
    "close": "`order` to trade again, or `status` to confirm you're flat.",
    "cancel": "`order` to trade again, or `ws trades` to watch the live market.",
    "status": "`order` to place a trade, or `ticker` for a live price.",
    "reset": "`register` or `full` to start a fresh run.",
    "full": "`ws trades` for a live feed, `explain leverage` to learn more, or `order` to trade again.",
}


# ── dispatch ─────────────────────────────────────────────────

def main():
    argv = sys.argv[1:]

    # Menu-number selection: `play.py 1` -> the 1st menu flow, etc.
    if argv and argv[0].isdigit():
        n = int(argv[0])
        if 1 <= n <= len(_MENU):
            argv[0] = _MENU[n - 1][0]
    sys.argv = [sys.argv[0]] + argv

    ap = argparse.ArgumentParser(description="UpsideMAX experience test drive")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("menu")
    sub.add_parser("register")
    sub.add_parser("status")
    sub.add_parser("positions")
    sub.add_parser("orders")
    sub.add_parser("close")
    sub.add_parser("reset")

    p_order = sub.add_parser("order")
    p_order.add_argument("--side", choices=["buy", "sell"], default="buy")
    p_order.add_argument("--price", default=None)
    p_order.add_argument("--size", default="1")
    p_order.add_argument("--contract", type=int, default=None)
    p_order.add_argument("--tif", default="Gtc")
    p_order.add_argument("--show-code", action="store_true")
    p_order.add_argument("--again", action="store_true")

    p_cancel = sub.add_parser("cancel")
    p_cancel.add_argument("--oid", default=None)
    p_cancel.add_argument("--all", action="store_true")

    p_ws = sub.add_parser("ws")
    p_ws.add_argument("channel", choices=("l2Book", "bbo", "trades", "candle", "config", "allMarkets", "ticker"))
    p_ws.add_argument("--asset", default="1")
    p_ws.add_argument("--interval", default="1m")
    p_ws.add_argument("--duration", type=int, default=15)

    p_tick = sub.add_parser("ticker")
    p_tick.add_argument("--contract", type=int, default=None)
    p_tick.add_argument("--duration", type=int, default=15)

    p_exp = sub.add_parser("explain"); p_exp.add_argument("topic", nargs="?")
    sub.add_parser("tour")

    p_full = sub.add_parser("full")
    p_full.add_argument("--contract", type=int, default=None)
    p_full.add_argument("--price", default=None)
    p_full.add_argument("--size", default=None)

    p_export = sub.add_parser("export"); p_export.add_argument("--path", default=None)

    args = ap.parse_args()
    cmd = args.cmd or "menu"

    if cmd == "menu":
        cmd_menu()
    elif cmd == "register":
        do_register()
    elif cmd == "status":
        cmd_status()
    elif cmd == "positions":
        cmd_positions()
    elif cmd == "orders":
        cmd_orders()
    elif cmd == "close":
        cmd_close()
    elif cmd == "reset":
        cmd_reset()
    elif cmd == "order":
        cmd_order(args.side, args.price, args.size, args.contract, args.tif,
                  show_code=args.show_code, again=args.again)
    elif cmd == "cancel":
        cmd_cancel(oid=args.oid, cancel_all=args.all)
    elif cmd == "ws":
        cmd_ws(args.channel, args.asset, args.interval, args.duration)
    elif cmd == "ticker":
        cmd_ticker(args.contract, args.duration)
    elif cmd == "explain":
        cmd_explain(args.topic)
    elif cmd == "tour":
        cmd_tour()
    elif cmd == "full":
        cmd_full(args.contract, args.price, args.size)
    elif cmd == "export":
        cmd_export(args.path)

    if cmd in _NUDGES:
        print("\n→ " + "Next: " + _NUDGES[cmd])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n(stopped)")
    except requests.exceptions.RequestException as e:
        print(f"\n✗ Couldn't reach {BASE_URL}. Check your connection and retry." + f"  ({type(e).__name__})")
        sys.exit(1)
