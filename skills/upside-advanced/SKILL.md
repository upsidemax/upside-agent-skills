---
name: upside-advanced
description: "UpsideMAX advanced — sub-accounts / 子账户, vaults / 金库, chain queries / 链上查询, agent delegation, TP/SL and error codes. Trigger when the user says: run a bot / trading bot / delegate trading / approve agent / revoke agent / API key for bot / grant trading permission / hot wallet / cold wallet / take profit / stop loss / TP/SL / trigger / conditional order / trailing stop / what does errorCode N mean / why was my request rejected / decode error / 代理签名 / 授权机器人 / 止盈 / 止损 / 条件单 / 错误码含义."
license: MIT
metadata:
  author: upside-agent-skills
  version: "0.2.0"
  homepage: "https://upsidemax.xyz"
  agent:
    requires:
      python: ">=3.9"
      packages: ["eth-account", "eth-keys", "eth-utils", "eth-hash[pycryptodome]", "requests"]
    install:
      - id: pip
        kind: python
        packages: ["eth-account", "eth-keys", "eth-utils", "eth-hash[pycryptodome]", "requests"]
        label: "Install Python dependencies"
---

# UpsideMAX Advanced

Open the linked request examples for account, trading and chain operations.

## Intent Routing

Match intent, open one reference. If multiple match (e.g. "my bot got errorCode 10021 on a TP/SL"), read them in the order below.

| User Intent | Reference |
| --- | --- |
| subAccounts / createSubAccount / 子账户 / vaultDeposit / vaultRedeem / LP / MM / 金库 | [accounts and vaults](references/accounts-vaults.md) |
| validators / appHashVotes / proposalStatus / operatorGrants / chain queries / 链上查询 / API request fields | [API index](references/api-index.md) |
| grant trading key to a bot / hot key / delegate / approve agent / revoke agent / 授权机器人 / 冷钱包代签 | [agent-delegation](references/agent-delegation.md) |
| stop loss / take profit / TP / SL / trigger / conditional / bracket order / 止盈 / 止损 / 条件单 | [tpsl](references/tpsl.md) |
| errorCode <n> / what does <code> mean / why <error> / decode error / 错误码 <n> / 什么意思 | [error-codes](references/error-codes.md) |
| list my agents / see my bot keys / userAgents / 查代理 | [agent-delegation](references/agent-delegation.md) (list section) |
| my TP triggered but I got errorCode 10015 / conditional was untriggered | [tpsl](references/tpsl.md) + [error-codes](references/error-codes.md) |

## Pre-flight

Read [`../upside-onboarding/_shared/preflight.md`](../upside-onboarding/_shared/preflight.md).

Advanced-specific pre-flight, only when the intent is agent delegation:

Verify the master via accountByAddress. Check userAgents and subAccounts before granting authority. The named quota is 3 + max(0, sub-account count − 2).

## Confirming Response

Agent delegation and TP/SL both mutate account state — go through [`../upside-onboarding/_shared/confirming-response.md`](../upside-onboarding/_shared/confirming-response.md) before every write.

Requires confirmation:
- `approveAgent` — grants trading authority to a key
- `revokeAgent` — kills an existing agent binding
- `tpSl` — creates conditional entries against a position
- `cancelTpSl` — removes them
- `updateLeverage` — changes position risk profile

Does NOT require:
- `userAgents` / `userAccount` / other reads
- Error-code lookup

## Amount Display Rules

Apply [`../upside-onboarding/_shared/amount-display.md`](../upside-onboarding/_shared/amount-display.md). Advanced-specific:

- **Agent addresses**: verbatim, always. Show master and agent addresses side-by-side so the user can't confuse them.
- **TP/SL prices**: same rules as regular order prices. Add "trigger:" prefix when displaying trigger prices to distinguish from limit prices.
- **validUntil**: display as UTC ISO if non-zero; render `0` as "permanent (never expires)".

## Security & Global Notes

Read [`../upside-onboarding/_shared/security.md`](../upside-onboarding/_shared/security.md). Advanced-specific:

- **Agent keys are TRADE-only, but that includes cancelAll**. A compromised agent can drain your open orders (nuisance) but cannot withdraw funds. Still, treat agent private keys as sensitive.
- Confirm every permission, collateral, sub-account, vault and risk-setting change. Verify side, trigger and limit price separately for each TP/SL leg.

## Failure decoder (quick)

Inspect response.data.errorCode and each statuses entry even with HTTP 200. See [five-digit codes](references/error-codes.md). Check 10021 for signer permissions, 12008 for agent quota, 10014 for duplicate nonce and 10010/10022 for clock skew.

## Feature interactions

- Agent + TP/SL: agents CAN sign `tpSl` and `cancelTpSl` (TRADE class). Common pattern: master approves agent for automated trading including TP/SL management.
- Agent + WebSocket: agent's actions appear on `orderUpdates.<masterAddress>`, NOT on the agent's address. Subscribe using master's address.
- Named agents overwrite by name. Expired entries count until removed or replaced.
