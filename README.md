# UpsideMAX Agent Skills

AI agent skills for UpsideMAX, a decentralized, self-custody perpetual-futures exchange. The skills let an AI coding assistant register, trade, and stream over UpsideMAX's REST and WebSocket APIs — on **Mainnet** by default, or on Devnet.

Each skill is a single Markdown file (`SKILL.md`) with a YAML frontmatter header. An AI agent can read the frontmatter to know *when* to activate a skill and *how* to complete a task, without needing the user to describe the flow.

## What you get

- **6 skills** — a guided **`upside-test`** to try the whole product in one command (on **Devnet** by default), an Arena trading skill for already page-authorized agents, plus four covering the full trading lifecycle from zero to your first order.
- **11 numbered Python scripts** in [`examples/`](examples/) — copy, paste, run.
- **No CLI dependency** — everything is raw HTTP / WebSocket.

## Skills

| skill | when to activate | main flow |
|---|---|---|
| [`upside-arena`](skills/upside-arena/SKILL.md) | trade with an already page-authorized Arena agent | import the authorized agent profile → preview, approve and reconcile trades |
| [`upside-test`](skills/upside-test/SKILL.md) | user wants to **try / experience** the product ("let me try it", "give me a demo") | one-command flows on **Devnet** (by default): register → balance → place & cancel an order, plus live market, explain, tour |
| [`upside-onboarding`](skills/upside-onboarding/SKILL.md) | user has no account, or funds are 0 | register (Mainnet invitation) → check balance → fund the account if it is 0 |
| [`upside-trading`](skills/upside-trading/SKILL.md) | user wants to trade, query price, or manage orders | market state → place limit/IOC → query orders → cancel |
| [`upside-websocket`](skills/upside-websocket/SKILL.md) | user wants live price / fills / order updates | JSON `{method:"subscribe"}` on `l2Book / bbo / trades / config / orderUpdates` |
| [`upside-advanced`](skills/upside-advanced/SKILL.md) | user asks about bots, TP/SL, or hits a numeric error code | agent delegation (approveAgent), TP/SL entries, full errorCode table |

See the [API request index](skills/upside-advanced/references/api-index.md) for REST and WebSocket examples, including [sub-accounts and vaults](skills/upside-advanced/references/accounts-vaults.md). Typed actions now sign upsideChain (Mainnet or Testnet). For trading, inspect each synchronous result and use the [five-digit reject codes](skills/upside-advanced/references/error-codes.md). Generic agent delegation examples are not for Arena; Arena wallet creation and authorization are page-only.

## Upside Arena

For Arena trading, use the [Arena skill](skills/upside-arena/SKILL.md) on Dev with an agent already authorized on the page. For “Can I join Arena?”, test funds, or API Wallet creation or authorization, direct the user to the [Dev Arena page](https://dev.upsidemax.xyz/arena) and stop; the skill does not perform onboarding or wallet setup. Use the public page for schedule and leaderboard views.

For an already authorized Arena agent, the user can follow the [local import guide](skills/upside-arena/references/import-agent.md) to create a local trading profile. Registration, test funds, API Wallet creation and authorization happen on the [Dev Arena page](https://dev.upsidemax.xyz/arena); when asked for those actions, link the page and stop. The Arena skill never generates private keys or accepts owner keys. Never paste secrets into chat. Arena ignores the exchange defaults below.

## Quick start

```bash
# No git required — download + extract the archive:
curl -L https://github.com/upsidemax/upside-agent-skills/archive/refs/heads/main.tar.gz | tar xz
cd upside-agent-skills-main
# (or, if you have git:  git clone https://github.com/upsidemax/upside-agent-skills.git && cd upside-agent-skills)

./install.sh                             # installs the Python dependencies
export UPSIDE_INVITE_CODE='your-code'    # request one from the UpsideMAX team
python3 examples/quick_start.py          # e2e on Mainnet: register → check balance → place & cancel an order
```

> Only **Python 3.9+** is required. `curl`/`tar` (for the download) ship with macOS, Linux, and Windows 10+; `git` is optional.

New to DEX or UpsideMAX? Read **[docs/getting-started.md](docs/getting-started.md)** first — 10-minute guided walkthrough with all the concepts (mo=0 vs MO=1, signer model, EIP-712 signing).

Hit an error? Check **[docs/faq.md](docs/faq.md)** — every failure mode from the skill references, one page.

Prefer curl over Python? See **[docs/curl-cookbook.md](docs/curl-cookbook.md)** — curl reads and signed writes with the shared Python signer.

Want to save your key across script runs?
`01_register.py` and `quick_start.py` save `USER_PRIVATE_KEY` / `USER_ACCOUNT_ID`
to the gitignored `.env` for you (the key is never printed). Later scripts pick it up:
```bash
python3 examples/10_use_saved_wallet.py   # picks up .env automatically
```

A newly registered account has a **zero balance** — fund it before trading.
Mainnet: deposit funds into the account (there is no faucet or airdrop).
Devnet: contact the UpsideMAX team for Devnet funds.

## Environments

| env | REST base | WS base | EIP-712 chainId | invitation code required? |
|---|---|---|---|---|
| **Mainnet (default)** | `https://upsidemax.xyz` | `wss://upsidemax.xyz/ws` | `9788` | yes |
| Devnet | `https://api-dev.upsidemax.xyz` | `wss://api-dev.upsidemax.xyz/ws` | `9767` | no |

Use `api-dev.upsidemax.xyz` for Devnet HTTP and WebSocket requests. The gateway counts programmatic requests to the website (`dev.upsidemax.xyz`) against the UI rate limit.

> On Mainnet set your invitation code with `export UPSIDE_INVITE_CODE='your-code'` before registering (request one from the UpsideMAX team). To use Devnet, `export UPSIDE_BASE_URL=https://api-dev.upsidemax.xyz`; the WebSocket URL and chain ID follow it. The one-command test drive (`upside-test`) is the exception: it runs on Devnet by default — `export UPSIDE_BASE_URL=https://upsidemax.xyz` to run it on Mainnet. Mainnet is real funds — see [SECURITY.md](SECURITY.md).

## Three common mistakes to avoid

1. **`inviteCode` goes at the envelope level, not inside `action`.** Placing it in `action` returns `inviteCode required`. See [signing.md](skills/upside-onboarding/_shared/signing.md).
2. **Balance queries use `marketDeployerId`.** Use this field name for account and balance queries. See [query-account.md](skills/upside-onboarding/references/query-account.md).
3. **The WebSocket uses a JSON subscribe protocol.** Subscribe with `{method:"subscribe", subscription:{type,asset}}`. See [websocket-protocol.md](skills/upside-websocket/references/websocket-protocol.md).

## Skill loading

- **Claude Code**: skills auto-load if this repo is cloned into `~/.claude/plugins/` or referenced via [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json).
- **Codex / Cursor / opencode**: see [`AGENTS.md`](AGENTS.md).
- **Any other agent**: just read [`skills/*/SKILL.md`](skills/) files directly. Frontmatter tells you when to activate.

## Repo layout

```
.
├── README.md            # this file
├── AGENTS.md            # multi-agent routing
├── CLAUDE.md            # Claude Code specifics
├── SECURITY.md          # key-safety notes
├── install.sh           # one-shot dep install
├── .env.example         # copy to .env to persist your key across runs
├── docs/                # human-readable guides
│   ├── getting-started.md          # 10-min guided tour (English)
│   ├── faq.md                      # error decoder (English)
│   └── curl-cookbook.md            # pure-shell recipes
├── examples/            # runnable Python scripts
│   ├── common.py            # shared helpers (signing, HTTP, .env loader)
│   ├── quick_start.py       # one-shot e2e
│   └── 01_register.py … 10_use_saved_wallet.py
└── skills/              # AI-agent skill files (Claude / Codex / Cursor)
    ├── upside-arena/    # agent import, receipts and spectator views
    ├── upside-test/     # guided one-command experience (start here)
    ├── upside-onboarding/
    ├── upside-trading/
    ├── upside-websocket/
    └── upside-advanced/
```

## License

MIT — see [`LICENSE`](LICENSE).

## Contributing

Field names, error codes, and channel semantics can change as the backend evolves. If a skill file drifts from reality, file an issue or a PR with the actual response you observed. All references include a "last verified" date.
