# FAQ / Troubleshooting

This page lists common errors and their resolutions. If your issue is not listed here, consult the per-topic references linked at the bottom.

## Install / setup

### `ModuleNotFoundError: No module named 'eth_keys'`
Run `./install.sh` or `pip install eth-keys eth-utils requests websocket-client eth-hash[pycryptodome]`.

### `pip install --user ... permission denied`
You're in a restricted environment (Docker/CI). Use a venv:
```bash
python3 -m venv .venv
source .venv/bin/activate
./install.sh
```

### `NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+`
On macOS with LibreSSL. Just a warning — ignore. If it bothers you: `pip install urllib3==1.26.18` to pin an older version.

### `install.sh: /bin/bash: bad interpreter`
On Windows, use Git Bash or WSL. Or run the pip commands manually.

## Connectivity

### Timeout hitting `https://api.upsidemax.xyz/info` (or `https://api-dev.upsidemax.xyz/info`)
The endpoint may be temporarily unavailable, or your network may be blocking the request.
1. Run `curl -v -X POST https://api.upsidemax.xyz/info -H 'Content-Type: application/json' -d '{"type":"configs"}'` (Devnet: `https://api-dev.upsidemax.xyz/info`) to see what fails.
2. Retry shortly; if it persists, contact the UpsideMAX team.

### `POST /info` returns HTML (not JSON)
The endpoint is not currently proxying `/info`. Retry shortly; if it persists, contact the UpsideMAX team.

### WebSocket connects but no messages
You are using an unsupported subscription format. The server uses a JSON subscribe protocol with `{"method":"subscribe","subscription":{...}}` frames. Change:
```json
✗ {"msg":"Subscribe", "channels":["l2Book.1"]}
✓ {"method":"subscribe", "subscription":{"type":"l2Book", "asset":"1"}}
```
See [../skills/upside-websocket/references/websocket-protocol.md](../skills/upside-websocket/references/websocket-protocol.md).

## Registration and signing

Only Mainnet requires top-level inviteCode. Resolve existing wallets via accountByAddress. For a 401 check [signing](../skills/upside-onboarding/_shared/signing.md), including the typed upsideChain label Mainnet (9788) or Testnet (9767). Omit it for Agent actions.

## Funds

Query userAccount with marketDeployerId 0 for chain balances and a positive ID for the deployer's available margin. Check [funding](../skills/upside-onboarding/references/funding.md) before transferring collateral.

## Trading

Inspect response.data.statuses and errorCode even for HTTP 200. HTTP 202 only acknowledges submission. Check orderHistory and userFills before retrying. See [five-digit codes](../skills/upside-advanced/references/error-codes.md).

## WebSocket

Reply to server Ping with Pong. After reconnect resubscribe and reconcile account state and orders. See [channel parameters](../skills/upside-websocket/references/channels.md).

## Environment / config

### Which environment do the scripts use? How do I switch?
Mainnet (`https://api.upsidemax.xyz`, chainId 9788) by default — real funds. For Devnet set
`UPSIDE_BASE_URL=https://api-dev.upsidemax.xyz` in `.env` (or as an env var); the WebSocket URL
and chainId (9767) follow it. For any other address, also set `UPSIDE_CHAIN_ID`.
Use a separate key per environment.

### How do I persist my private key across script runs?
`01_register.py` and `quick_start.py` save it to `.env` (mode 600) for you without printing it; or copy `.env.example` to `.env` and fill in `USER_PRIVATE_KEY`. `common.py` reads it via the `load_user_wallet()` helper. See [.env.example](../.env.example).

### Can I use TypeScript / Rust / Go instead of Python?
Yes. Port `examples/common.py` (signing + HTTP wrapper). The wire format is language-agnostic — see [../skills/upside-onboarding/_shared/signing.md](../skills/upside-onboarding/_shared/signing.md) for the exact algorithm.

## Getting help

- Full error code table: [../skills/upside-advanced/references/error-codes.md](../skills/upside-advanced/references/error-codes.md)
- API concept guide: [getting-started.md](getting-started.md)
- Skill index: [../skills/README.md](../skills/README.md)
- If your AI coding assistant appears confused, the skill files (`skills/*/SKILL.md`) are intended to be read top to bottom by AI assistants; direct it to read those.
