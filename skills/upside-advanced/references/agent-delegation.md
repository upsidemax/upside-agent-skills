# Agent delegation

This is a generic exchange workflow, not an Arena workflow. Do not use this script or its `approveAgent` action to create or authorize an Arena API Wallet; those steps are page-only at the [Dev Arena page](https://dev.upsidemax.xyz/arena). Arena trading uses an agent already authorized there.

## Workflow

1. Use accountByAddress to verify a registered user master. Read `{"type":"userAgents","accountId":"5"}` and subAccounts. Check existing bindings, expirations and names.
2. Allow one anonymous slot plus **3 + max(0, sub-account count − 2)** named slots. Expired entries still occupy slots. Reusing a name replaces its binding. Reapproving the same address refreshes it.
3. Show the environment, master, agent address, name, replacement and expiry. Require [confirmation](../../upside-onboarding/_shared/confirming-response.md). Keep both keys local. Use the master for typed approval and revocation.
4. Use `python3 examples/08_agent_delegation.py NAME VALID_UNTIL_MS` to approve the local agent. This command grants trading authority. Verify response.data.agentAddress and re-read userAgents.

```json
{"type":"approveAgent","upsideChain":"Mainnet","agentAddress":"0x…","agentName":"bot1","validUntil":0}
```

Always include agentName (empty for anonymous, max 16 UTF-8 bytes) and validUntil (future Unix ms or 0 for permanent). Devnet uses Testnet. To revoke use `{"type":"revokeAgent","upsideChain":"Mainnet","agentAddress":"0x…"}`. Omit sync.

## Permission matrix

An agent can trade for its master, including cancellations, modifies and TP/SL. It cannot approve other agents, move collateral, withdraw or route trades to a sub-account. Use the master's address for orderUpdates. An Agent-path signature alone does not grant authority.

## Common failure modes

Check 10021 for signer authorization, 12001 for expiry, 12007 for address in use, 12008 for quota, 12009 for missing agent and 12028 for name length. See [approveAgent](https://docs.upsidemax.xyz/exchange/approve-agent) and [all codes](error-codes.md).
