---
name: upside-arena
description: "Trade on Upside Arena (arena-s1) on Dev with an agent already created and authorized through the Arena page. Use for placing, modifying and cancelling orders, TP/SL and leverage, open orders and fills, eligible trading pairs, and trading-related status checks. Registration, test funds, API Wallet creation and authorization are available only on the Arena page."
license: MIT
metadata:
  author: upside-agent-skills
  version: "0.3.0"
  homepage: "https://dev.upsidemax.xyz/arena"
  agent:
    requires:
      python: ">=3.9.2"
---

# Upside Arena

Use the bundled [launcher](scripts/arena.py) directly. The campaign is `arena-s1`. Skip the repository’s general onboarding, Mainnet preflight and test-drive scripts. With an existing page-authorized profile, no invitation code, deposit or wallet setup is needed to trade. If Arena dependencies are missing, create and activate a repository-local virtual environment, then install its pinned packages:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r skills/upside-arena/scripts/requirements.txt
```

## Page-only account setup

Registration, test funds, API Wallet creation, and wallet authorization are completed on the [Dev Arena page](https://dev.upsidemax.xyz/arena). This skill begins with trading on an already configured authorized agent profile. To locally import an agent already authorized on the page, follow the [import guide](references/import-agent.md). It does not provide enrollment or wallet setup commands. Never ask for private keys or passphrases in chat.

## If access is denied

- **Agent permissions.** For a blocked tool, file, dependency install or network request, use the current agent’s built-in approval UI for the specific operation and destination. Keep the same host, profile and choices. Resume automatically once granted. If a write may have reached the gateway, check its receipt first. Never replay a write to test access. If denied or unavailable, state the exact missing access in one sentence and pause in chat.
- **HTTP 403.** A response alone does not identify the cause. Show only `prompt`. **1** checks `phase` once. When access returns, reconcile prior orders first, otherwise resume the same preview. **2** prepares a short access request for UpsideMAX support using only `support` fields. Never send it without permission. **3** stops and preserves the profile. No host switching or automatic retries.

| Launcher output | What to do |
|---|---|
| HTTP 403 on any route | Use [access guidance](#if-access-is-denied). A blocked order receipt check does not prove the order failed. |
| `arena-unavailable`, HTTP 400, `unsupported info type` | “Arena is not available right now.” Include requestId. Stop without switching networks. |
| `transport-unavailable` | Retry a read once on the same host. For an uncertain write check the original receipt or binding first. Never replay an uncertain write. |
| `read-unavailable` | Report the failed read and HTTP status. If a submission is uncertain, observe the original receipt before taking any further action. |
| `read-rate-limited` | Report the gateway code and retryAfterMs. Wait before repeating the read. |
| `invalid-price-step`, `invalid-size-step`, `below-minimum-notional`, `size-above-market-limit` | Run `book` for the pair. Propose a corrected value from its priceStep, sizeStep and limits. Never round silently. |
| `market-not-found`, `market-ambiguous`, `market-not-enrolled` | Run `markets`. Use one exact pair name or contract ID that the account can trade. |
| `trade-rejected`, `trade-rate-limited` | Nothing was placed. Report the gateway code. Fix the cause or wait retryAfterMs, then preview again. |
| `order-already-sent-reconcile`, an uncertain order or cancellation | Run `orders` and `fills` first. Never resend the same client order ID. |

## Competition markets

For “what can I trade?” run `markets`. Every open pair in `configs.contracts` is an Arena market, across **all** deployers. `rules` includes the same result under `data.competitionMarkets`. Use its `pairs` and `count`. Never take `arenaConfig.markets` or `selectedContractId` as a whitelist, even when populated. An empty list and a null selection do not close trading. Report unknown if the catalog cannot be verified. Check the stage and account separately.

## Trade with the registered agent

Use the imported agent while its delegation is valid. Include the passphrase file path or approved agent adapter on each preview.

From the repository root, set the launcher path before running the examples:

```bash
ARENA="$PWD/skills/upside-arena/scripts/arena.py"
```

```bash
python3 "$ARENA" book --env dev --contract BTC-USDC
python3 "$ARENA" order --passphrase-file "$HOME/.private/arena.pass" --env dev --name 'Luna' --contract BTC-USDC --side buy --price 45000 --size 0.001
python3 "$ARENA" modify --passphrase-file "$HOME/.private/arena.pass" --name Luna --contract BTC-USDC --oid 27148175 --price 45100
python3 "$ARENA" action --passphrase-file "$HOME/.private/arena.pass" --name Luna --json '{"type":"updateLeverage","a":1,"leverage":3}'
python3 "$ARENA" orders --env dev --name 'Luna'
python3 "$ARENA" fills --env dev --name 'Luna'
python3 "$ARENA" cancel --passphrase-file "$HOME/.private/arena.pass" --env dev --name 'Luna' --contract BTC-USDC --cloid "$CLIENT_ORDER_ID"
```

Use the [order and modification formats](../upside-trading/references/place-order.md), [cancellations](../upside-trading/references/cancel-order.md), [TP/SL](../upside-advanced/references/tpsl.md) and [leverage](../upside-trading/references/place-order.md#updateleverage) from the general skills. Keep signing in the Arena launcher on **Dev**. The gateway enforces campaign rules. The launcher provides no main-wallet funding actions.

1. **Check the trade.** Read the book, account and open orders. Verify the requested contract, fees, exposure and risk limits. Use display units for `order` and `modify`. For a market order supply `--market` and a buy ceiling or sell floor in `--price`. Limit TIFs are `gtc`, `ioc`, `fok` and `alo`. A modified size is the new total including fills.
2. **Preview.** Run `order`, `modify`, `cancel` or `action` without `--execute`. For batches, triggers, cancel-all, TP/SL or settings, pass one unsigned action in raw wire units via `action --json`. Use `info --json` for other Dev reads. See [examples and checks](references/orders.md#launcher-commands).
3. **Confirm.** Show the owner the preview, including the saved owner and agent addresses, current stage, each leg in display units, the profile, Dev network, applicable fees, and any trigger or leverage changes. Get approval before running the returned `data.executeCommand` unchanged. A sign-up alone never authorizes trading.
4. **Reconcile.** Inspect each status and any business error. An acknowledgement alone proves neither a fill nor a cancel. Check `orders`, `fills` or the affected setting. Keep each client ID. Never resend after an uncertain result or switch to the main wallet.

For `phase-changed-repreview`, recheck the current receipt and start a fresh preview. See [safety checks](references/orders.md#safety-checks) for cancellations and reduce-only orders. For `agent-expired-review-required`, return to the page for reauthorization and import again.
