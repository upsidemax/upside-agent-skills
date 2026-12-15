"""Participant enrollment and observation. Orders live in arena_trade. No transfers."""

import getpass
import hashlib
import os
from pathlib import Path
import secrets
import shlex
import signal
import sys
import time

from arena_api import check_execution, CAMPAIGN, GatewayError, Rejected, canonical, need, now, profile_path
import arena_protocol as protocol
from arena_binding import optional_binding, slots, owner_id
from arena_wallet import Signer, Vault, envelope, local_env, private_read


def entry_pending(vault, phase):
    name = "sent-entry-" + phase + ".json"
    if not vault.has(name):
        return False
    deadline = vault.load(name).get("retryAtMs")
    if type(deadline) is not int or deadline <= 0:
        return True
    remaining = deadline - now()
    if remaining > 0:
        raise GatewayError(429, {"code": "ACTIVITY_RATE_LIMIT", "retryAfterMs": remaining}, "entry")
    return False


class Run:
    def __init__(self, vault, wire, intent, agent_minutes=protocol.DEFAULT_AGENT_MINUTES):
        self.agent_minutes = agent_minutes
        self.v = vault
        self.w = wire
        self.i = intent

    def write(self, label, signer, action, *, renewal_check=None):
        name = "sent-" + label + ".json"
        entry = label == "entry-" + self.i["phase"] and action["type"] in (
            "arenaRegister",
            "arenaTestFunds",
        )
        marker = {"actionSHA256": hashlib.sha256(canonical(action)).hexdigest()}
        retry = self.v.has(name)
        if retry:
            need(entry and not entry_pending(self.v, self.i["phase"]), "uncertain-write-observe-only")
            need(self.v.load(name)["actionSHA256"] == marker["actionSHA256"], "retry-action-mismatch")
        n = now()
        previous = [self.v.load(p.name)["nonce"] for p in self.v.path.glob("sent-*.json")]
        if previous and n <= max(previous):
            time.sleep(0.002)
            n = now()
        need(not previous or n > max(previous), "nonce-clock-regressed")
        env = envelope(signer, action, n)
        # A wallet prompt may span a stage change. Do not record a send until
        # the operation is still authorized for this exact round.
        if renewal_check is not None:
            need(action["type"] == "approveAgent", "invalid-renewal")
            renewal_check()
        stage = self.current_stage(
            require_entry=action["type"] != "arenaSettings" and renewal_check is None
        )
        need(stage == self.i["phase"], "phase-changed-stop")
        # Consume retry eligibility durably before sending. A crash or lost reply
        # leaves an ordinary observe-only marker, even on the second attempt.
        marker["nonce"] = n
        self.v.save(name, marker, replace_entry=retry)
        try:
            code, body = self.w.call("exchange", env)
        except GatewayError as exc:
            delay = exc.details.get("retryAfterMs")
            if (
                entry
                and exc.details.get("http") == 429
                and exc.details.get("code") == "ACTIVITY_RATE_LIMIT"
                and type(delay) is int
                and delay >= 0
            ):
                self.v.save(name, dict(marker, retryAtMs=now() + delay), replace_entry=True)
                raise GatewayError(429, exc.details, "entry") from exc
            raise
        response = body.get("response", {})
        data = response.get("data", response)
        self.v.save(
            "receipt-" + label + ".json",
            {
                "http": code,
                "requestId": body.get("requestId"),
                "errorCode": data.get("errorCode") if isinstance(data, dict) else None,
            },
        )
        need(
            code == 200
            and body.get("status") == "ok"
            and body.get("response", {}).get("type") == action["type"],
            "write-unconfirmed-observe-only",
        )
        need(isinstance(data, dict) and not data.get("errorCode"), "write-rejected-observe-only")
        return data

    def current_stage(self, *, require_entry):
        p = self.w.query("arenaPhase", campaignId=CAMPAIGN)
        need(
            p.get("campaignId") == CAMPAIGN
            and p.get("stage") in {"test", "formal"}
            and p.get("rulesReady") is True
            and p.get("view", {}).get("dataState") == "ready",
            "registration-not-open",
        )
        if require_entry and p["stage"] == "formal":
            need(p.get("registration", {}).get("open") is True, "registration-not-open")
        return p["stage"]

    def phase(self):
        stage = self.current_stage(require_entry=True)
        cfg = self.w.query("arenaConfig", campaignId=CAMPAIGN)
        need(
            cfg.get("campaignId") == CAMPAIGN
            and cfg.get("rulesState") == "ready"
            and cfg.get("view", {}).get("dataState") == "ready",
            "rules-not-ready",
        )
        return stage

    def view(self, phase):
        r = self.w.query("arenaRegistration", campaignId=CAMPAIGN, phase=phase, user=self.i["owner"])
        need(
            r.get("campaignId") == CAMPAIGN
            and r.get("phase") == phase
            and r.get("user", "").lower() == self.i["owner"],
            "registration-binding",
        )
        need(r.get("view", {}).get("dataState") == "ready", "entry-unverified")
        return r

    def existing(self, phase):
        r = self.view(phase)
        need("registration" in r if phase == "formal" else "testFunds" in r, "missing-entry-view")
        if phase == "formal":
            return r.get("registration")
        funds = r.get("testFunds")
        need(funds is None or isinstance(funds, dict), "invalid-test-funds")
        claims = funds.get("claims") if funds is not None else []
        need(isinstance(claims, list) and len(claims) <= 64, "invalid-test-claims")
        claim = next(
            (x for x in claims if x.get("requestId") == self.i["businessId"]), claims[0] if claims else None
        )
        if claim is None:
            return None
        result = dict(claim)
        result["chatLines"] = (funds or {}).get("chatLines")
        return result

    def observe(self):
        row = self.existing(self.i["phase"])
        id_key = "registrationId" if self.i["phase"] == "formal" else "requestId"
        actual_id = row.get(id_key) if row else None
        chat = row.get("chatLines") if row and type(row.get("chatLines")) is bool else None
        match = "unknown" if chat is None else ("matched" if chat == self.i["chatLines"] else "mismatch")
        binding = optional_binding(self.w.query, self.i["owner"], self.i["agent"])
        return {
            "environment": self.i["env"],
            "mainAddress": self.i["owner"],
            "phase": self.i["phase"],
            "originalBusinessId": self.i["businessId"],
            "registrationId": actual_id,
            "originalIdMatch": (
                "unknown"
                if actual_id is None
                else ("matched" if actual_id == self.i["businessId"] else "different-existing-entry")
            ),
            "mainAddressMatch": (
                "unknown"
                if not row
                or row.get("participantAddress", row.get("targetAddress", row.get("mainAddress"))) is None
                else (
                    "matched"
                    if row.get("participantAddress", row.get("targetAddress", row.get("mainAddress")))
                    == self.i["owner"]
                    else "mismatch"
                )
            ),
            "visible": row is not None,
            "agentAddress": self.i["agent"],
            "agentBinding": binding,
            "requestedChatLines": self.i["chatLines"],
            "chatLines": chat,
            "chatLinesCheck": match,
            "fundsComparison": {
                "before": (
                    self.v.load("zero-before-formal.json")
                    if self.v.has("zero-before-formal.json") and self.i["phase"] == "formal"
                    else None
                ),
                "after": "not-sampled",
                "delta": None,
            },
            "localRecovery": (
                self.v.load("recovery.json") if self.v.has("recovery.json") else {"state": "unknown"}
            ),
            **({k: row.get(k) for k in ("state", "reason", "fundingState", "hpInitState")} if row else {}),
        }

    def test_funds_settled(self):
        row = self.view("test")
        need("testFunds" in row, "test-funds-coverage-unknown")
        funds = row["testFunds"]
        if funds is None:
            return
        need(
            isinstance(funds, dict)
            and isinstance(funds.get("claims"), list)
            and len(funds["claims"]) <= 64,
            "test-funds-coverage-unknown",
        )
        seen = set()
        for claim in funds["claims"]:
            ident = claim.get("requestId")
            need(
                isinstance(ident, str)
                and 1 <= len(ident) <= 64
                and ident not in seen
                and claim.get("targetAddress") == self.i["owner"],
                "test-funds-binding-unknown",
            )
            seen.add(ident)
            # No inference from balance=0 or failed/skipped: only explicit confirmed delivery.
            need(
                claim.get("state") == "accepted" and claim.get("fundingState") == "confirmed",
                "test-funds-unresolved",
            )

    def preflight_existing(self, address, ident):
        # No agent approval or enrollment when existing family funds are already invalid.
        before = protocol._binding(self.w.query, address)
        need(
            before.get("isAgent") is False
            and before.get("kind") == "USER"
            and protocol._uint(before.get("masterId")) == 0
            and protocol._uint(before.get("validUntil")) == 0,
            "not-user-main",
        )
        listing = self.w.query("subAccounts", accountId=str(ident))
        children = listing.get("subs")
        need(isinstance(children, list) and len(children) <= 64, "family-limit")
        family = protocol._family(self.w.query, ident, {protocol._address(x["address"]) for x in children})
        for account in (ident, *family.values()):
            markets = protocol._markets(self.w.query, account)
            first = protocol._balance_view(self.w.query, account, 0, ident, len(family))
            height = first[0]
            for md in markets:
                h, n = protocol._balance_view(self.w.query, account, md, ident, len(family))
                need(h >= height and n == first[1], "unstable-balance-window")
                height = h
            last = protocol._balance_view(self.w.query, account, 0, ident, len(family))
            need(
                last[0] >= height
                and last[1] == first[1]
                and protocol._markets(self.w.query, account) == markets,
                "unstable-balance-window",
            )
        need(
            protocol._family(self.w.query, ident, set(family)) == family
            and protocol._binding(self.w.query, address) == before,
            "family-changed",
        )

    def wait_read(self, read, predicate):
        # Propagation retries are read-only; every write still has exactly one send marker.
        end = min(getattr(self.w, "end", time.monotonic() + 10), time.monotonic() + 10)
        for attempt in range(10):
            value = read()
            if predicate(value):
                return value
            need(
                attempt < 9 and time.monotonic() + 0.25 < end,
                "identity-propagation-unconfirmed-observe-only",
            )
            time.sleep(0.25)
        raise Rejected("identity-propagation-unconfirmed-observe-only")

    def join(self, owner, agent):
        # Existing receipt always wins: do not change name/preference or resubmit.
        if self.existing(self.i["phase"]) is not None:
            return self.observe()
        if entry_pending(self.v, self.i["phase"]):
            return self.observe()
        need(self.phase() == self.i["phase"], "phase-changed-stop")
        if self.i["phase"] == "formal":
            self.test_funds_settled()
        ident = self.ensure_owner(owner)
        expiry = self.ensure_agent(owner, agent, ident)
        if self.i["phase"] == "formal":
            self.check_family(owner, agent, ident, expiry)
        need(self.phase() == self.i["phase"], "phase-changed-stop")
        if self.existing(self.i["phase"]) is not None:
            return self.observe()
        if self.i["phase"] == "formal":
            self.test_funds_settled()
        return self.submit_entry(owner, agent)

    def ensure_owner(self, owner):
        binding = protocol._binding(self.w.query, owner.address)
        if protocol._uint(binding.get("accountId")) > 0 and self.i["phase"] == "formal":
            self.preflight_existing(owner.address, protocol._uint(binding["accountId"]))
        if protocol._uint(binding.get("accountId")) == 0:
            protocol.assert_fresh_agent(self.w.query, owner.address)
            if self.v.has("sent-account.json"):
                raise Rejected("account-write-uncertain-observe-only")
            d = self.write(
                "account",
                owner,
                {
                    "type": "registerAccount",
                    "upsideChain": "Testnet",
                    "address": owner.address,
                    "marketDeployerId": 1,
                },
            )
            need(
                protocol._uint(d.get("accountId")) > 0
                and protocol._uint(d.get("enrolledMarketDeployerId")) == 1,
                "account-write-unconfirmed",
            )
            binding = self.wait_read(
                lambda: protocol._binding(self.w.query, owner.address),
                lambda b: b.get("isAgent") is False
                and b.get("kind") == "USER"
                and protocol._uint(b.get("accountId")) == protocol._uint(d["accountId"]),
            )
            self.wait_read(
                lambda: protocol._markets(self.w.query, protocol._uint(d["accountId"])), lambda md: 1 in md
            )
        need(
            binding.get("isAgent") is False
            and binding.get("kind") == "USER"
            and protocol._uint(binding.get("masterId")) == 0,
            "not-user-main",
        )
        ident = protocol._uint(binding["accountId"])
        markets = protocol._markets(self.w.query, ident)
        if 1 not in markets:
            self.write("membership", owner, {"type": "enrollUserToMarketDeployer", "marketDeployerId": 1})
            self.wait_read(lambda: protocol._markets(self.w.query, ident), lambda md: 1 in md)
        return ident

    def ensure_agent(self, owner, agent, ident):
        a = protocol._binding(self.w.query, agent.address)
        if a.get("isAgent") is not True:
            need(
                not any(
                    self.v.has(key)
                    for key in (
                        "sent-agent-test.json",
                        "sent-agent-formal.json",
                        "sent-entry-test.json",
                        "sent-entry-formal.json",
                    )
                ),
                "agent-unbound-review-required",
            )
            protocol.assert_fresh_agent(self.w.query, agent.address)
            # A newly imported profile may lack local send markers even
            # though the gateway still retains an expired delegation.
            for slot in slots(self.w.query, ident):
                if slot["agentAddress"] == agent.address:
                    raise Rejected(
                        "agent-expired-review-required"
                        if slot["expired"]
                        else "agent-unbound-review-required"
                    )
                need(slot["name"] != "arena-client", "arena-agent-name-in-use")
            expiry = now() + self.agent_minutes * 60_000
            self.write(
                "agent-" + self.i["phase"],
                owner,
                {
                    "type": "approveAgent",
                    "upsideChain": "Testnet",
                    "agentAddress": agent.address,
                    "agentName": "arena-client",
                    "validUntil": expiry,
                },
            )
            a = self.wait_read(
                lambda: protocol._binding(self.w.query, agent.address),
                lambda b: b.get("isAgent") is True
                and protocol._uint(b.get("accountId")) == ident
                and protocol._uint(b.get("masterId")) == ident
                and protocol._uint(b.get("validUntil")) == expiry,
            )
        need(
            a.get("isAgent") is True
            and a.get("kind") == "USER"
            and protocol._uint(a.get("masterId")) == ident
            and protocol._uint(a.get("accountId")) == ident,
            "agent-owner-mismatch",
        )
        expiry = protocol._uint(a.get("validUntil"))
        need(expiry == 0 or expiry > now(), "agent-expired-review-required")
        return expiry

    def check_family(self, owner, agent, ident, expiry):
        family = self.w.query("subAccounts", accountId=str(ident))
        children = family.get("subs")
        need(isinstance(children, list) and len(children) <= 64, "family-limit")
        proof = protocol.verify_bound_zero_family(
            self.w.query,
            owner_address=owner.address,
            expected_owner_id=ident,
            agent_address=agent.address,
            expected_expiry_ms=expiry,
            approved_children=[c["address"] for c in children],
        )
        if not self.v.has("zero-before-formal.json"):
            self.v.save(
                "zero-before-formal.json",
                {
                    "familyZero": True,
                    "familyAccounts": proof.family_accounts,
                    "minBlockHeight": proof.min_block_height,
                    "maxBlockHeight": proof.max_block_height,
                    "checkedAtMs": now(),
                },
            )

    def submit_entry(self, owner, agent):
        a = {
            "type": "arenaRegister" if self.i["phase"] == "formal" else "arenaTestFunds",
            "campaignId": CAMPAIGN,
            "mainAddress": owner.address,
            "chatLines": self.i["chatLines"],
        }
        if self.i["phase"] == "formal":
            a.update(registrationId=self.i["businessId"], name=self.i["name"], agentAddress=agent.address)
        else:
            a.update(requestId=self.i["businessId"], targetAddress=owner.address)
        receipt = self.write("entry-" + self.i["phase"], owner, a)
        formal = self.i["phase"] == "formal"
        need(
            receipt.get("registrationId" if formal else "requestId") == self.i["businessId"]
            and receipt.get("participantAddress" if formal else "targetAddress") == owner.address,
            "entry-receipt-mismatch-observe-only",
        )
        return self.observe()


def participate(a, wire):
    need(__debug__, "optimized-python-not-supported")
    a.observe = a.command == "observe"
    if not a.observe:
        need(a.execute, "execution-required")
        check_execution(a)
        if a.command == "join":
            need(Run(None, wire, {}).phase() == a.phase, "phase-changed-stop")
    old_mask = os.umask(0o077)
    previous = signal.signal(
        signal.SIGALRM, lambda *_: (_ for _ in ()).throw(Rejected("operation-deadline"))
    )
    signal.setitimer(signal.ITIMER_REAL, 120)
    try:
        return local_operation(a, wire)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        os.umask(old_mask)


def local_operation(a, wire):
    path = profile_path(a)
    if a.observe or a.command == "settings":
        need(Path(path).expanduser().exists(), "saved-state-directory-not-found")
    vault = Vault(path)
    with vault.lock():
        vault.scope(a.env, readonly=a.observe or a.command == "settings")
        if a.observe:
            choices = [
                vault.load("intent-" + stage + ".json")
                for stage in ("test", "formal")
                if vault.has("intent-" + stage + ".json") and (a.phase is None or a.phase == stage)
            ]
            need(choices, "saved-entry-not-found")
            intent = max(choices, key=lambda x: x["createdMs"])
            need(intent["env"] == a.env and intent["name"] == a.name, "saved-intent-mismatch")
            return Run(vault, wire, intent).observe()
        if a.command == "settings":
            return settings(a, vault, wire)
        if a.confirm is None:
            confirm(
                a,
                f"USER setup, MD1, agent trading permission ({a.agent_minutes} min if needed), one entry. No orders or transfers.",
            )
        stage = Run(vault, wire, {}).phase()
        need(stage == a.phase, "phase-changed-stop")
        intent_name = "intent-" + stage + ".json"
        if vault.has(intent_name):
            intent = vault.load(intent_name)
            need(
                intent["env"] == a.env and intent["name"] == a.name and intent["chatLines"] == a.chat_lines,
                "saved-intent-mismatch",
            )
            if a.address:
                need(protocol._address(a.address) == intent["owner"], "signer-address-mismatch")
            if a.agent_address:
                need(protocol._address(a.agent_address) == intent["agent"], "agent-address-mismatch")
            if a.env_file:
                supplied = local_env(a.env_file)
                need(
                    Signer(supplied["ARENA_OWNER_KEY"]).address == intent["owner"]
                    and (
                        "ARENA_AGENT_KEY" not in supplied
                        or Signer(supplied["ARENA_AGENT_KEY"]).address == intent["agent"]
                    ),
                    "env-vault-identity-conflict",
                )
            if Run(vault, wire, intent).existing(stage) is not None or entry_pending(vault, stage):
                return Run(vault, wire, intent).observe()
        owner, agent = load_signers(a, vault)
        if not vault.has("recovery.json"):
            vault.save(
                "recovery.json",
                {
                    "state": "wallet-managed" if a.wallet_command else "local-decrypt-verified",
                    "externalBackupVerified": False,
                },
            )
        if vault.has(intent_name):
            intent = vault.load(intent_name)
            need(intent["owner"] == owner.address and intent["agent"] == agent.address, "saved-key-binding")
        else:
            intent = {
                "env": a.env,
                "phase": stage,
                "name": a.name,
                "chatLines": a.chat_lines,
                "owner": owner.address,
                "agent": agent.address,
                "businessId": "arena-" + secrets.token_hex(16),
                "createdMs": now(),
            }
            prior = Run(vault, wire, intent).existing(stage)
            if prior is not None:
                identifier = prior.get("registrationId" if stage == "formal" else "requestId")
                need(
                    isinstance(identifier, str) and 1 <= len(identifier) <= 64,
                    "existing-receipt-id-missing",
                )
                intent["businessId"] = identifier
            vault.save(intent_name, intent)
        return Run(vault, wire, intent, a.agent_minutes).join(owner, agent)


def confirm(a, scope):
    token = f"{a.env}/{a.name}"
    print(
        f"{a.env} / {CAMPAIGN} / {a.phase} / {a.name} / CHAT LOG={a.chat_lines}. {scope} Type {token}:",
        file=sys.stderr,
    )
    need(input() == token, "authorization-not-confirmed")


def settings(a, vault, wire):
    # A settings change cannot create a participant or grant an agent.
    name = "intent-" + a.phase + ".json"
    need(vault.has(name) and vault.has("vault.json"), "saved-local-entry-required")
    intent = vault.load(name)
    need(
        intent["env"] == a.env and intent["name"] == a.name and intent["phase"] == a.phase,
        "saved-intent-mismatch",
    )
    run = Run(vault, wire, intent)
    receipt = run.observe()
    need(
        receipt["originalIdMatch"] == "matched"
        and receipt["mainAddressMatch"] == "matched"
        and receipt.get("state") == ("registered" if a.phase == "formal" else "accepted"),
        "entry-unverified",
    )
    if a.confirm is None:
        confirm(a, "Change automatic reactions only.")
    owner = Signer(vault.decrypt(vault_password(a, vault))["owner"])
    need(owner.address == intent["owner"], "signer-address-mismatch")
    ident = "arena-" + secrets.token_hex(16)
    action = dict(
        type="arenaSettings",
        campaignId=CAMPAIGN,
        settingsId=ident,
        mainAddress=owner.address,
        chatLines=a.chat_lines,
    )
    vault.save("settings-" + ident + ".json", action)
    data = run.write(ident, owner, action)
    need(
        data.get("settingsId") == ident
        and data.get("state") == "applied"
        and data.get("chatLines") is a.chat_lines,
        "settings-unconfirmed",
    )
    return dict(settingsId=ident, state="applied", chatLines=a.chat_lines)


def vault_password(a, vault, *, create=False):
    if getattr(a, "passphrase_file", None):
        try:
            password = private_read(a.passphrase_file, 4096).decode().rstrip("\r\n")
        except PermissionError:
            raise
        except (OSError, UnicodeError):
            raise Rejected("invalid-passphrase-file") from None
        need(
            len(password) >= 12 and "\n" not in password and "\r" not in password, "invalid-passphrase-file"
        )
        return password
    if vault.has("unlock.json") or getattr(a, "confirm", None) is not None:
        need(not getattr(a, "env_file", None), "owner-passphrase-file-required")
        return vault.local_password(create=create)
    if not create:
        return getpass.getpass("Local vault passphrase: ")
    password = getpass.getpass("New local vault passphrase (12+ characters): ")
    need(password == getpass.getpass("Repeat passphrase: "), "passphrase-mismatch")
    return password


def load_signers(a, vault):
    if (a.address or a.agent_address) and not (a.wallet_command or a.env_file or vault.has("vault.json")):
        raise Rejected("public-address-is-not-signing-authority")
    saved = [
        vault.load("intent-" + phase + ".json")
        for phase in ("test", "formal")
        if vault.has("intent-" + phase + ".json")
    ]
    if saved and not a.wallet_command and not vault.has("vault.json"):
        need(a.env_file is not None, "local-vault-missing-do-not-create-new-keys")
    if a.wallet_command:
        need(
            a.address and a.agent_address and Path(a.wallet_command).is_absolute(),
            "wallet-addresses-and-absolute-adapter-required",
        )
        owner = Signer(address=a.address, command=a.wallet_command, env=a.env)
        agent = Signer(address=a.agent_address, command=a.wallet_command, env=a.env)
    else:
        if vault.has("vault.json"):
            material = vault.decrypt(vault_password(a, vault))
            if a.env_file:
                supplied = local_env(a.env_file)
                need(
                    supplied["ARENA_OWNER_KEY"] == material["owner"]
                    and (
                        "ARENA_AGENT_KEY" not in supplied
                        or supplied["ARENA_AGENT_KEY"] == material["agent"]
                    ),
                    "env-vault-identity-conflict",
                )
        else:
            env = local_env(a.env_file) if a.env_file else {}
            if saved:
                need("ARENA_AGENT_KEY" in env, "agent-key-missing-cannot-restore")
            material = {
                "owner": env.get("ARENA_OWNER_KEY") or secrets.token_hex(32),
                "agent": env.get("ARENA_AGENT_KEY") or secrets.token_hex(32),
            }
            for prior in saved:
                need(
                    Signer(material["owner"]).address == prior["owner"]
                    and Signer(material["agent"]).address == prior["agent"],
                    "restore-key-identity-conflict",
                )
            if a.address:
                need(Signer(material["owner"]).address == a.address, "signer-address-mismatch")
            if a.agent_address:
                need(Signer(material["agent"]).address == a.agent_address, "agent-address-mismatch")
            need(material["owner"].lower() != material["agent"].lower(), "agent-must-differ")
            password = vault_password(a, vault, create=True)
            vault.encrypt(material, password)
            need(vault.decrypt(password) == material, "vault-recovery-check-failed")
        owner = Signer(material["owner"])
        agent = Signer(material["agent"])
        need(not a.address or protocol._address(a.address) == owner.address, "signer-address-mismatch")
        need(
            not a.agent_address or protocol._address(a.agent_address) == agent.address,
            "agent-address-mismatch",
        )
    need(owner.address != agent.address, "agent-must-differ")
    for prior in saved:
        need(
            prior["env"] == a.env and prior["owner"] == owner.address and prior["agent"] == agent.address,
            "saved-key-binding",
        )
    return owner, agent


def renew(a, wire):
    """Refresh an expired, retained slot only. Never create or replace a binding."""
    need(profile_path(a).is_dir(), "saved-state-directory-not-found")
    vault = Vault(profile_path(a), create=False)
    vault.scope(a.env, readonly=True)
    need(vault.has("vault.json"), "saved-local-entry-required")
    saved = [
        vault.load(f"intent-{stage}.json")
        for stage in ("test", "formal")
        if vault.has(f"intent-{stage}.json")
    ]
    need(saved, "saved-entry-not-found")
    owner = protocol._address(saved[0]["owner"])
    agent = protocol._address(saved[0]["agent"])
    need(
        all(
            i["env"] == a.env and i["name"] == a.name and i["owner"] == owner and i["agent"] == agent
            for i in saved
        ),
        "saved-intent-mismatch",
    )

    def previous_expiry():
        account = owner_id(wire.query, owner)
        records = [
            r
            for r in slots(wire.query, account)
            if r["name"] == "arena-client" or r["agentAddress"] == agent
        ]
        need(
            len(records) == 1
            and records[0]["name"] == "arena-client"
            and records[0]["agentAddress"] == agent,
            "original-slot-not-found",
        )
        need(records[0]["expired"], "agent-not-expired")
        protocol.assert_fresh_agent(wire.query, agent)
        return records[0]["validUntilMs"]

    previous = previous_expiry()
    label = f"renew-{previous}"
    need(not vault.has(f"sent-{label}.json"), "renewal-unconfirmed-check-binding")
    args = [
        sys.executable,
        str(Path(__file__).with_name("arena.py").resolve()),
        "renew",
        "--env",
        a.env,
        "--name=" + a.name,
        "--agent-minutes",
        str(a.agent_minutes),
    ]
    if a.state_dir:
        args += ["--state-dir", str(vault.path.resolve())]
    if a.passphrase_file:
        args += ["--passphrase-file", a.passphrase_file]
    token = hashlib.sha256(
        canonical([CAMPAIGN, a.phase, owner, agent, previous, str(vault.path.resolve()), args[2:]])
    ).hexdigest()[:20]
    if not a.execute:
        return dict(
            writes=0,
            mainAddress=owner,
            agentAddress=agent,
            previousValidUntilMs=previous,
            prompt=f"{a.env} · {a.phase} · {owner}\nRenew arena-client {agent} for {a.agent_minutes} minutes of trading access?\n1. Renew   2. Cancel",
            executeCommand=shlex.join(args + ["--execute", "--confirm", token]),
        )
    need(a.confirm == token, "renewal-confirmation-mismatch")
    with vault.lock():
        need(not vault.has(f"sent-{label}.json"), "renewal-unconfirmed-check-binding")
        material = vault.decrypt(vault_password(a, vault))
        signer = Signer(material["owner"])
        need(signer.address == owner and Signer(material["agent"]).address == agent, "saved-key-binding")
        run = Run(vault, wire, {"phase": a.phase})
        expiry = now() + a.agent_minutes * 60_000

        def recheck():
            need(previous_expiry() == previous and now() < expiry, "renewal-state-changed")

        data = run.write(
            label,
            signer,
            dict(
                type="approveAgent",
                upsideChain="Testnet",
                agentAddress=agent,
                agentName="arena-client",
                validUntil=expiry,
            ),
            renewal_check=recheck,
        )
        need(data.get("agentAddress") == agent, "renewal-unconfirmed-check-binding")
        return run.wait_read(
            lambda: optional_binding(wire.query, owner, agent),
            lambda b: b["state"] == "verified" and b["validUntilMs"] == expiry,
        )
