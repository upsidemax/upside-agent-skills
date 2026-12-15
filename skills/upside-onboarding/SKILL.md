---
name: upside-onboarding
description: "UpsideMAX first-time onboarding — the single skill for creating an account, checking whether it is funded, and verifying balance (Mainnet by default, or Devnet). Trigger when the user says: register / sign up / create account / new account / I want to trade / I have no account yet / how do I start / open an account / fund my account / where's my balance / why is my balance zero / check my USDC / show my balance / verify my funds / invite code / invitation code / 邀请码 / 注册账户 / 我要交易 / 我的余额 / 查余额 / 余额为零. Prerequisite skill for upside-trading."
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

# UpsideMAX Onboarding

For Arena requests, use [upside-arena](../upside-arena/SKILL.md) directly. Skip the ordinary exchange workflow below.

First-time flow: wallet generation → registration (invitation required on Mainnet) → balance check → funding. Targets **Mainnet** (`https://upsidemax.xyz`, real funds) by default; Devnet (`https://dev.upsidemax.xyz`) via `UPSIDE_BASE_URL`. A new account starts with a zero balance on both.

## Intent Routing

Match the user's intent to a row and **open that row's linked file first** — it holds the full flow. Don't load other rows. Each reference lists its own follow-on files at the bottom.

| User Intent | Reference |
| --- | --- |
| accountByAddress / userMarketDeployers / 查账户地址 | [API index](../upside-advanced/references/api-index.md#info) |
| register / create account / sign up / new account / 注册 / 开户 | [register](references/register.md) |
| balance is zero / fund my account / where's my USDC / 余额为零 / 怎么入金 | [funding](references/funding.md) |
| check balance / show my funds / verify balance / 查余额 / 我有多少 USDT / 我有多少 USDC | [query-account](references/query-account.md) |
| what's the settle coin / USDT or USDC / what contracts exist / list coins / 结算币是啥 / 有哪些合约 | [configs](references/configs.md) |
| I want to trade but have no account / start from zero / 从零开始 | run register → funding → query-account (settle coin auto-detected via configs) |

## Pre-flight

Before the first command each session, read and follow [_shared/preflight.md](_shared/preflight.md). It verifies deps and endpoint reachability; skip only if the user has already run something successfully this session.

## Endpoints & signing

- Endpoints (Mainnet / Devnet): [_shared/endpoints.md](_shared/endpoints.md)
- Envelope signing protocol (EIP-712): [_shared/signing.md](_shared/signing.md)

Every write is signed by the wallet's own key. Wrong signature = HTTP 401. See signing.md.

## Confirming Response

Use accountByAddress for lookups. Register only at the user’s request. Follow [confirmation](_shared/confirming-response.md) for subsequent writes.

## Security & Global Notes

Read [_shared/security.md](_shared/security.md) once at session start. Onboarding-specific rules:

- **Never** ask the user to paste a private key into chat — tell them to run `python3 examples/01_register.py` locally.
- **Never** echo a private key. The scripts save it to the local `.env` (mode 600) and print only the address; point the user at that file to back it up.
- Resolve an address with `accountByAddress`. A zero depositNonce does not establish registration status.
- **Never** promise funds after registration — a new account is empty until the user funds it.

## Amount Display Rules

Follow [_shared/amount-display.md](_shared/amount-display.md). Quick reference:

- **Never hardcode `USDT`** — the chain can initialize with either USDC or USDT, depending on its configuration. Auto-detect via [`references/configs.md`](references/configs.md) → `common.get_settle_coin()`.
- Settle-coin amounts: divide raw by `10**szDecimals` (both USDC and USDT are 6), show as `1,000.00 USDC` (or whichever the chain declared).
- Addresses: verbatim only.
- accountId: bare integer (`aid=5`).

## Three common mistakes to avoid

1. **`inviteCode` goes at envelope level**, not inside `action`. Wrong placement returns `inviteCode required`. See [_shared/signing.md](_shared/signing.md#envelope-shape).
2. **Balance queries use `marketDeployerId`**. See [references/query-account.md](references/query-account.md#the-marketdeployerid-field).
3. Check enrollment via userMarketDeployers before moving chain funds to a Market Deployer. See [funding](references/funding.md#where-funds-sit).

## Once done

Once the target Market Deployer has sufficient marginAvailableForOrder, route to [trading](../upside-trading/SKILL.md).
