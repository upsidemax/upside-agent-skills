# Agent routing

This file tells any AI coding agent (Claude Code, Codex, Cursor, opencode, generic ChatGPT copy-paste) how to route user requests to the skills in this repo.

Use English for all skill instructions, examples, and responses. Preserve user-supplied values and API identifiers exactly.

## Load order

At session start, load the six `SKILL.md` files (start with `upside-test` —
it's the guided entry point that runs whole flows in one command):

```
skills/upside-test/SKILL.md
skills/upside-arena/SKILL.md
skills/upside-onboarding/SKILL.md
skills/upside-trading/SKILL.md
skills/upside-websocket/SKILL.md
skills/upside-advanced/SKILL.md
```

Each has a YAML frontmatter `description` field that lists the trigger phrases. Route the user's request to the skill whose description best matches.

## Routing table (fast path)

| user says … | route to |
|---|---|
| "Arena order" / "trade with my Arena agent" | `upside-arena` for an agent already authorized on the Arena page |
| "Arena registration" / "campaign test funds" / "create or authorize an API Wallet" | Send the [Dev Arena page](https://dev.upsidemax.xyz/arena) link and stop; do not invoke generic registration, test-fund or delegation scripts |
| "Arena leaderboard" / "schedule" | Public Arena page; the Arena skill is trading-only |
| "try it" / "let me experience it" / "demo" / "just show me" | `upside-test` (runs a full guided flow) |
| "create an account" / "sign me up" / "register" / "I want to trade but have no account" | `upside-onboarding` |
| "buy X" / "sell Y" / "place a limit order" / "cancel my order" / "check my orders" / "what's the BTC price" | `upside-trading` |
| "stream fills" / "subscribe to trades" / "watch the order book" / "listen to my order updates" | `upside-websocket` |
| "subAccounts" / "vaults" / "chain queries" | `upside-advanced` |
| "give my bot permission to trade" / "TP/SL" / "stop loss" / "what does errorCode 10021 mean" | `upside-advanced` |

For Arena registration, test funds and API Wallet creation or authorization, direct users to the [Dev Arena page](https://dev.upsidemax.xyz/arena) and stop. Do not run generic registration, test-fund or delegation scripts for Arena. For Arena trades use the launcher only with a page-authorized agent on Dev. Follow the [local import guide](skills/upside-arena/references/import-agent.md), general [order and modify](skills/upside-trading/references/place-order.md), [cancel](skills/upside-trading/references/cancel-order.md), [TP/SL](skills/upside-advanced/references/tpsl.md) and [leverage](skills/upside-trading/references/place-order.md#updateleverage) formats. Use [Arena previews](skills/upside-arena/references/orders.md) and submit the unchanged command after approval. The generic [agent delegation example](examples/08_agent_delegation.py) is not for Arena. The launcher provides no main-wallet funds commands. Skip the generic preflight, onboarding and test drive below. Never fall back to another environment if the route is unavailable.

For other requests, if the request spans multiple skills, run onboarding first (it's the prerequisite) and then the target skill.

## Preflight

Before any action, verify:

1. **Deps installed** — `pip show eth-keys eth-utils requests websocket-client` should all return a version.
2. **Endpoint reachable** — `curl -s -m 5 -X POST https://upsidemax.xyz/info -H 'Content-Type: application/json' -d '{"type":"marketState","asset":"1"}'` should return JSON with `type: "marketState"`. If not, retry shortly; if it persists, contact the UpsideMAX team.
3. **User has a private key** — if not, `examples/01_register.py` generates one and saves it to the local `.env` without printing it. Never accept a private key over chat; ask the user to run the script themselves.
4. **Environment** — the default is **Mainnet** (`https://upsidemax.xyz`, real funds). Devnet is `UPSIDE_BASE_URL=https://api-dev.upsidemax.xyz`. Exception: `upside-test` (the one-command test drive) defaults to **Devnet**; `UPSIDE_BASE_URL=https://upsidemax.xyz` moves it to Mainnet. Say which environment you are about to act on before the first write.

## Prohibited

- **Never** paste user private keys into responses or logs, and never print them from a script.
- **Never** place a Mainnet order the user has not asked for; prefer the smallest size and a resting limit order when demonstrating.
- **Never** guess field names — account and balance queries use `marketDeployerId`.

## Handling stale info

If a call unexpectedly returns `unsupported info type` or `missing/invalid <fieldName>`, the backend probably renamed a field. Do NOT retry aggressively; instead:

1. `curl` the URL directly and dump the full response body.
2. Check [`skills/upside-advanced/references/error-codes.md`](skills/upside-advanced/references/error-codes.md) for the latest known field names.
3. If still stuck, ask the user to re-verify against the latest API doc.
