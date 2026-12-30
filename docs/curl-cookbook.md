# curl Cookbook

Read via curl and reuse the shared Python signer for writes.

## Prerequisites

- `curl` (any recent version)
- `jq` (for pretty-printing JSON responses; optional)
- `python3` with `eth-account`, `eth-keys`, `eth-utils` — **only** for signing writes. Reads don't need it.

Install the Python signing deps once:
```bash
pip install eth-account eth-keys eth-utils 'eth-hash[pycryptodome]'
```

`/info` (reads) works with pure curl. `/exchange` (writes) needs an EIP-712 signature — there is no clean pure-shell way to produce a secp256k1 keccak-signed envelope, so we call a small Python helper from inside the shell script.

## Constants for the examples

```bash
export BASE=https://api.upsidemax.xyz          # Mainnet (default) — real funds, chainId 9788
# export BASE=https://api-dev.upsidemax.xyz    # Devnet — chainId 9767
```

The signing helper picks the EIP-712 chainId from `$BASE` (Mainnet 9788, Devnet 9767).
For any other address, also `export UPSIDE_CHAIN_ID=<id>`. A signature over the wrong
chainId is rejected with `401 SIGNATURE_INVALID`.

## /info — pure curl

### Market state
```bash
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"marketState","asset":"1"}' | jq
```

### Order book
```bash
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"l2Book","asset":"1"}' | jq
```

### Account balance (both layers)
```bash
# mo=0 (DexLedger, chain-level unlocked)
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"userAccount","accountId":"5","marketDeployerId":0}' | jq

# MO=1 (trading margin)
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"userAccount","accountId":"5","marketDeployerId":1}' | jq
```

**Note**: the field is `marketDeployerId`, NOT `marketOwnerId`. Using `marketOwnerId` returns null fields.

### Open orders
```bash
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"userOrders","accountId":"5","marketDeployerId":1,"contractId":0}' | jq
```

### List agents (bot keys) under an account
```bash
curl -sS -X POST $BASE/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"userAgents","accountId":"5"}' | jq
```

## /exchange — signed writes

Run these commands from the repository root. Install dependencies with `./install.sh`. Use a wallet configured locally for the selected network. Keep the key in the gitignored .env and never pass it as a shell argument. [Signing](../skills/upside-onboarding/_shared/signing.md) and [request shapes](../skills/upside-advanced/references/api-index.md) use the same implementation as the examples.

### Register and check balances

```bash
export UPSIDE_BASE_URL="$BASE"
# Mainnet registration also requires UPSIDE_INVITE_CODE in .env.
python3 examples/01_register.py
python3 examples/03_check_balance.py
```

### Sign a confirmed action and pipe it to curl

Set ACTION to one reviewed JSON action. The helper sends the signed envelope directly to curl. This makes a real write. Never retry automatically after a transport error.

```bash
upside_exchange() {
  UPSIDE_BASE_URL="$BASE" PYTHONPATH=examples python3 -c '
import json, sys
from common import require_user_wallet, sign_envelope
action = json.loads(sys.argv[1])
pk, _, _ = require_user_wallet()
envelope = sign_envelope(pk, action)
if action["type"] in ("order", "cancel", "cancelAll", "cancelByCloid", "modify"):
    envelope["sync"] = True
print(json.dumps(envelope, ensure_ascii=False))
' "$1" | curl -sS -H 'Content-Type: application/json' --data-binary @- "$BASE/exchange"
}
upside_exchange "${ACTION:?Set a reviewed action first}"
```

For order and modify use [order instructions](../skills/upside-trading/references/place-order.md). For cancellation use [order identifiers](../skills/upside-trading/references/cancel-order.md). Inspect each response status and [business error](../skills/upside-advanced/references/error-codes.md). The registration, agent and TP/SL examples are in examples/01_register.py, examples/08_agent_delegation.py and examples/09_tpsl.py.

## WebSocket via `websocat` (bonus)

If you have `websocat` installed:

```bash
websocat -H 'User-Agent: websocat' wss://api.upsidemax.xyz/ws     # Devnet: wss://api-dev.upsidemax.xyz/ws
# then paste each subscribe line:
{"method":"subscribe","subscription":{"type":"l2Book","asset":"1"}}
```

See [all channels](../skills/upside-websocket/references/channels.md).

## What next

- Full flow with error handling: [getting-started.md](getting-started.md)
- Error decoder: [faq.md](faq.md)
- Full action reference: [../skills/upside-trading/references/place-order.md](../skills/upside-trading/references/place-order.md)
- WS protocol details: [../skills/upside-websocket/references/websocket-protocol.md](../skills/upside-websocket/references/websocket-protocol.md)
