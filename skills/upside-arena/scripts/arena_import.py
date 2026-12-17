"""Import a page-authorized agent. No exchange writes."""

from arena_api import CAMPAIGN, need, now, profile_path
from arena_binding import binding, owner_id
from arena_protocol import _address, _binding, _uint
from arena_wallet import Signer, Vault, local_env, vault_password


def resolve_owner(query, agent):
    row = _binding(query, agent)
    account = _uint(row.get("accountId"))
    need(
        row.get("isAgent") is True and row.get("kind") == "USER"
        and account > 0 and _uint(row.get("masterId")) == account,
        "agent-unbound-review-required",
    )
    expiry = _uint(row.get("validUntil"))
    need(not expiry or expiry > now(), "agent-expired-review-required")
    reverse = query("addressByAccount", accountId=str(account))
    need(reverse.get("type") == "addressByAccount" and _uint(reverse.get("accountId")) == account,
         "owner-lookup-mismatch")
    owner = _address(reverse.get("address"))
    need(owner != agent, "distinct-agent-required")
    # Verify both directions before trusting the address for any participant read.
    need(owner_id(query, owner) == account, "owner-lookup-mismatch")
    return owner, account


def import_agent(a, wire):
    secret = password = None
    if a.env_file:
        secret = local_env(a.env_file)
        password = vault_password(a.passphrase_file)
        agent = Signer(secret).address
    else:
        agent = a.agent_address
    phase = wire.query("arenaPhase", campaignId=CAMPAIGN)
    stage = phase.get("stage")
    need(stage in ("test", "formal") and phase.get("view", {}).get("dataState") == "ready",
         "complete-registration-on-page")
    owner, account = resolve_owner(wire.query, agent)
    receipt = wire.query("arenaRegistration", campaignId=CAMPAIGN, phase=stage, user=owner)
    row = receipt.get("registration")
    need(
        receipt.get("view", {}).get("dataState") == "ready"
        and isinstance(row, dict) and row.get("state") == "registered"
        and row.get("fundingState") == "confirmed" and row.get("hpInitState") == "applied",
        "complete-registration-on-page",
    )
    need(_address(row.get("participantAddress")) == owner, "registration-owner-mismatch")
    # Check again after the receipt read, which can outlive the delegation.
    proof = binding(wire.query, owner, agent)
    need(proof["state"] != "expired", "agent-expired-review-required")
    need(proof["state"] == "verified" and proof["accountId"] == str(account), "agent-unbound-review-required")
    profile = dict(env=a.env, name=a.name, owner=owner, agent=agent, phase=stage)
    vault = Vault(profile_path(a))
    with vault.lock():
        vault.check_version()
        vault.scope(a.env)
        need(not vault.has("vault.json"), "profile-already-exists")
        vault.store_agent(profile, secret, password)
    return dict(profile, state="imported", writes=0)
