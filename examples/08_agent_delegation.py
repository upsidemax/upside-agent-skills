#!/usr/bin/env python3
"""
08_agent_delegation.py — approve an "agent" (API key) that can sign TRADE actions
                          on behalf of the master account.

This generic exchange example is not for Arena. Arena API Wallet creation and
authorization are page-only; use only an already authorized agent to trade there.

Concept:
  A `master` account has full authority (TRADE + FUND + GOV).
  A `master` can approve one or more `agent` addresses that get **TRADE-only**
  authority. Agents cannot deposit/withdraw and cannot approve other agents.

  Approve an agent → the agent's private key can sign `order`, `cancel`,
  `cancelAll`, `modify`, `tpSl`, `cancelTpSl`, `updateLeverage`. Backend
  recovers the signer, sees it's a registered agent, and routes the action
  under the master's account.

Slots per master:
  - 1 anonymous slot (empty `agentName`)
  - 3 + max(0, sub-account count - 2) named slots (each with a distinct `agentName`)

Fields:
  - agentAddress   : the agent's wallet address (lowercase 0x…)
  - agentName      : required on wire; empty = anonymous slot
  - validUntil     : required ms-timestamp expiry; 0 = permanent

Keys come from `.env`, never the command line: the master key is
USER_PRIVATE_KEY (written by 01_register.py); the agent key is
AGENT_PRIVATE_KEY, generated and saved there on first run if missing.

Usage:
  python3 examples/08_agent_delegation.py [name] [validUntil_ms]
"""

import sys
import time

from common import ENV_PATH, info, load_agent_wallet, require_user_wallet, send_exchange


def main():
    master, master_addr, master_aid = require_user_wallet()
    had_agent = load_agent_wallet()[0] is not None
    agent, agent_addr = load_agent_wallet(create=True)
    if not had_agent:
        print(f"  new agent key saved to {ENV_PATH} (AGENT_PRIVATE_KEY, not shown)")
    agent_name = sys.argv[1] if len(sys.argv) > 1 else None
    valid_until = int(sys.argv[2]) if len(sys.argv) > 2 else None

    # ── approveAgent ────────────────────────────────────
    action = {"type": "approveAgent", "agentAddress": agent_addr}
    if agent_name:
        action["agentName"] = agent_name
    if valid_until is not None:
        action["validUntil"] = valid_until

    print(f"→ approveAgent master={master_addr}  agent={agent_addr}"
          f"{f' name={agent_name!r}' if agent_name else ' (anonymous slot)'}")
    code, r = send_exchange(master, action)
    print(f"  http {code}  body {r}")

    d = r.get("response", {}).get("data", {})
    if code != 200 or r.get("status") != "ok" or d.get("errorCode") or d.get("agentAddress", "").lower() != agent_addr.lower():
        print(f"  ✗ approval unconfirmed: errorCode={d.get('errorCode')} {d.get('errorMessage')}")
        return

    print(f"  ✓ agent approved")
    time.sleep(1)

    # ── verify via userAgents ───────────────────────────
    # master accountId comes from USER_ACCOUNT_ID in .env (01_register.py saves it).
    print(f"\n  master accountId={master_aid or '(USER_ACCOUNT_ID not set in .env)'}")

    if master_aid:
        ua = info({"type": "userAgents", "accountId": master_aid})
        print(f"  userAgents: {ua.get('agents')}")


if __name__ == "__main__":
    main()
