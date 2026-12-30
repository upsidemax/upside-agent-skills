# Preflight checks

Run these before any skill starts real work. Fail fast if something's off.

## 1. Python deps

```bash
python3 -c "import eth_keys, eth_utils, requests, websocket; print('deps ok')"
```

If any import fails:
```bash
./install.sh
```

## 2. Endpoint reachable

Default is Mainnet (`https://api.upsidemax.xyz`, real funds); Devnet is `https://api-dev.upsidemax.xyz`. Tell the user which one you are about to use.

```bash
curl -s -m 5 -X POST https://api.upsidemax.xyz/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"marketState","asset":"1"}'
```

Expected: JSON starting with `{"type":"marketState","asset":"1",…}`.

Failure modes:
- **Timeout / connection refused** → retry shortly; if it persists, contact the UpsideMAX team.
- **HTML response** → the request did not reach the API. Check the URL and that it is a `POST`; retry shortly; if it persists, contact the UpsideMAX team.
- **HTTP 5xx** → backend unavailable; report and wait.

## 3. Contract exists

Once network is up, check that at least contractId=1 exists:

```bash
curl -s -X POST https://api.upsidemax.xyz/info \
  -H 'Content-Type: application/json' \
  -d '{"type":"marketState","asset":"1"}' | grep -q '"asset":"1"' && echo "contract 1 exists"
```

If priceReady is false, wait for a valid mark before placing orders.

## 4. Invitation code

Registration requires an invitation code on Mainnet only, supplied at envelope level as `inviteCode`. Check that it is set before registering:

```bash
[ -n "$UPSIDE_INVITE_CODE" ] && echo "invite code set" || echo "set UPSIDE_INVITE_CODE first"
```

On Mainnet request a single-use code from the team. Skip this step on Devnet.
