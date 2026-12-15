#!/usr/bin/env python3
"""Upside Arena. Public views and offline planning use only the standard library."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from arena_api import (
    check_execution,
    join_confirmation,
    profile_path,
    CAMPAIGN,
    CHAIN,
    ENVIRONMENTS,
    GatewayError,
    Rejected,
    Wire,
    need,
)
import arena_protocol as protocol

VIEWS = {
    "phase": "arenaPhase",
    "rules": "arenaConfig",
    "network": "arenaNetwork",
    "settlement": "arenaSettlement",
    "result": "arenaResult",
    "board": "arenaLeaderboard",
    "roster": "arenaRoster",
    "chat": "arenaAgentLines",
    "events": "arenaEvents",
    "receipt": "arenaRegistration",
    "hp": "arenaStatus",
    "score": "arenaScore",
    "card": "arenaAgentCard",
}
ACCOUNT = {"receipt", "hp", "score", "card"}
PHASED = ACCOUNT | {"board", "roster", "chat", "events"}
BOARDS = ("pnl", "survival", "kills", "efficiency")
PHASES = ("test", "formal")


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in [*VIEWS, "identity", "prepare", "plan", "join", "observe", "settings"]:
        p = commands.add_parser(command, allow_abbrev=False)
        write = command in ("join", "settings")
        p.add_argument(
            "--env",
            choices=["dev", "qa"],
            default="dev",
            required=write,
            help="Dev for public use. QA only for internal testing.",
        )
        if command in ACCOUNT | {"identity", "join", "prepare"}:
            p.add_argument(
                "--address",
                required=command in ACCOUNT or command == "identity",
                help="Main wallet public address",
            )
        if command in PHASED | {"join", "observe", "settings"}:
            p.add_argument("--phase", choices=PHASES, required=write)
        if command in ("board", "result"):
            p.add_argument("--board", choices=BOARDS, default="pnl")
        if command == "prepare":
            p.add_argument(
                "--commands", action="store_true", help="Show copyable owner commands when available"
            )
            p.add_argument(
                "--non-interactive",
                action="store_true",
                help="Prepare an agent-run entry for owner approval",
            )
        if command == "join":
            p.add_argument("--confirm", help="Reviewed options checksum from prepare --non-interactive")
        if command == "result":
            p.add_argument("--point", choices=[7, 14, 21, 30], type=int, required=True)
            p.add_argument("--version")
        if command in ("chat", "events"):
            p.add_argument("--after", help="Last cursor returned by this feed in the same phase")
        if command in ("join", "settings", "observe", "prepare"):
            p.add_argument("--name", required=True)
            p.add_argument("--state-dir")
        if write or command == "prepare":
            p.add_argument("--chat-lines", action=argparse.BooleanOptionalAction, required=True)
        if write:
            p.add_argument("--execute", action="store_true", help="Submit the approved action")
        if command in ("join", "prepare"):
            p.add_argument("--agent-address")
            p.add_argument(
                "--passphrase-file", help="Owner-only local file for an existing or imported wallet"
            )
            signer = p.add_mutually_exclusive_group()
            signer.add_argument("--env-file")
            signer.add_argument("--wallet-command")
    a = parser.parse_args(argv)
    if getattr(a, "address", None):
        a.address = protocol._address(a.address)
    if hasattr(a, "name"):
        need(
            1 <= len(a.name) <= 32 and a.name.isprintable() and a.name == a.name.strip(),
            "invalid-display-name",
        )
    if a.command in ("join", "prepare"):
        for key in ("env_file", "passphrase_file"):
            value = getattr(a, key)
            if value:
                setattr(a, key, str(Path(value).expanduser().absolute()))
        if a.passphrase_file:
            need(
                not a.wallet_command and (a.non_interactive if a.command == "prepare" else a.confirm),
                "passphrase-file-requires-non-interactive-vault",
            )
        if a.agent_address:
            a.agent_address = protocol._address(a.agent_address)
        if a.env_file or a.wallet_command:
            need(a.address, "expected-main-address-required")
        if a.wallet_command:
            need(
                a.agent_address and Path(a.wallet_command).is_absolute(),
                "wallet-addresses-and-absolute-adapter-required",
            )
        if a.agent_address:
            need(a.wallet_command or a.env_file, "agent-signer-required")
        if a.address:
            need(a.wallet_command or a.env_file, "public-address-is-not-signing-authority")
    if a.command == "result" and a.version is not None:
        need(re.fullmatch("0|[1-9][0-9]{0,19}", a.version), "invalid-version")
    return a


def gate(phase):
    stage = phase.get("stage")
    if phase.get("view", {}).get("dataState") != "ready":
        return "wait-for-current-view"
    if stage == "not_started":
        return "wait-for-start"
    if stage in ("reviewing", "settled"):
        return "published-results-only"
    if stage not in PHASES or phase.get("rulesReady") is not True:
        return "wait-for-rules"
    if stage == "formal" and phase.get("registration", {}).get("open") is not True:
        return "registration-closed"
    return "test-funds" if stage == "test" else "formal-registration"


def live_quota(wire, address):
    owner = protocol._binding(wire.query, address)
    need(
        owner.get("kind") == "USER"
        and owner.get("isAgent") is False
        and protocol._uint(owner["accountId"]) > 0,
        "not-user-main",
    )
    row = wire.query("rateLimitStatus", user=address)
    q = row.get("quota")
    if (
        row.get("degraded")
        or row.get("lookup") is not None
        or str(row.get("accountId")) != str(owner["accountId"])
        or not isinstance(q, str)
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", q)
    ):
        return None
    return q


def public(a, wire, phase):
    if a.command == "phase":
        return phase
    if a.command == "identity":
        row = protocol._binding(wire.query, a.address)
        return {
            k: row.get(k) for k in ("address", "accountId", "kind", "isAgent", "masterId", "validUntil")
        }
    fields = {"campaignId": CAMPAIGN}
    if a.command in PHASED:
        fields["phase"] = a.phase or phase.get("dataPhase")
        need(fields["phase"] in PHASES, "no-data-phase")
    if a.command in ACCOUNT:
        fields["participantAddress" if a.command == "card" else "user"] = a.address
    if a.command in ("board", "result"):
        fields["board"] = a.board
    if a.command == "result":
        fields["settlementPoint"] = a.point
        if a.version is not None:
            fields["resultVersion"] = a.version
    if a.command in ("chat", "events"):
        fields["limit"] = 20
        if a.after:
            fields["afterLineEventId" if a.command == "chat" else "afterEventId"] = a.after
    data = wire.query(VIEWS[a.command], **fields)
    if a.command == "hp":
        try:
            quota = live_quota(wire, a.address)
        except (ValueError, KeyError, OSError, TypeError):
            quota = None
        return {"arenaStatus": data, "gatewayQuota": quota}
    return data


def ensure_dependencies():
    # Only an explicitly requested write can bootstrap a private venv.
    try:
        import eth_keys, eth_utils, Crypto
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

        return
    except ImportError:
        pass
    root = Path.home() / ".local/share/upside-arena" / ("venv-" + sys.implementation.cache_tag)
    python = root / "bin/python"
    need(Path(sys.prefix) != root, "dependency-install-failed")
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(root)], check=True)
    if not (root / ".arena-ready-v1").exists():
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--quiet",
                "-r",
                str(Path(__file__).with_name("requirements.txt")),
            ],
            check=True,
            stdout=sys.stderr,
        )
        (root / ".arena-ready-v1").touch()
    os.execv(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]])


def prepare(a, wire, phase, ctx):
    ctx.update(writes=0, name=a.name, chatLines=a.chat_lines)
    if ctx["entry"] not in ("formal-registration", "test-funds"):
        return ctx
    cfg = wire.query("arenaConfig", campaignId=CAMPAIGN)
    need(
        cfg.get("rulesState") == "ready" and cfg.get("view", {}).get("dataState") == "ready",
        "rules-not-ready",
    )
    prefix = ["python3", str(Path(__file__).resolve())]
    common = ["--env", a.env, "--phase", phase["stage"], "--name=" + a.name]
    if a.state_dir:
        common += ["--state-dir", str(Path(a.state_dir).expanduser().absolute())]
    observe = shlex.join(prefix + ["observe"] + common)
    profile = profile_path(a)
    if (profile / ("sent-entry-" + phase["stage"] + ".json")).exists():
        from arena_join import Vault, entry_pending

        if entry_pending(Vault(profile), phase["stage"]):
            return dict(ctx, entry="observe-original", observeCommand=observe)
    extra = ["--chat-lines" if a.chat_lines else "--no-chat-lines"]
    if a.address:
        receipt = wire.query("arenaRegistration", campaignId=CAMPAIGN, phase=phase["stage"], user=a.address)
        need(receipt.get("view", {}).get("dataState") == "ready", "entry-unverified")
        key = "registration" if phase["stage"] == "formal" else "testFunds"
        need(key in receipt, "missing-entry-view")
        if receipt[key] is not None:
            return dict(ctx, entry="existing-record", data=receipt)
    for option in ("address", "agent_address", "wallet_command", "env_file", "passphrase_file"):
        value = getattr(a, option)
        if value:
            extra += ["--" + option.replace("_", "-"), value]
    if a.non_interactive:
        if not a.wallet_command and not a.passphrase_file:
            need(
                not a.env_file
                and (not (profile / "vault.json").exists() or (profile / "unlock.json").exists()),
                "owner-passphrase-file-required",
            )
        extra += ["--confirm", join_confirmation(a, phase["stage"])]
        action = "Claim test funds" if phase["stage"] == "test" else "Register"
        wallet = a.address or (
            "saved wallet" if (profile / "vault.json").exists() else "new dedicated wallet"
        )
        environment = "QA (internal)" if a.env == "qa" else "Dev"
        lines = [
            f"{environment} · {a.name} · CHAT LOG {'on' if a.chat_lines else 'off'}",
            f"Wallet: {wallet}"
            + (
                " · unlocks under this OS account" if not a.wallet_command and not a.passphrase_file else ""
            ),
            "If needed: account setup, MD1 access and 15-minute agent trading permission.",
            "No orders or transfers."
            + (" Registration may restrict transfers." if phase["stage"] == "formal" else ""),
            f"1. {action}   2. Edit   3. Cancel",
        ]
        ctx["prompt"] = "\n".join(lines)
    else:
        ctx["confirmation"] = a.env + "/" + a.name
    return dict(
        ctx,
        executeCommand=shlex.join(prefix + ["join"] + common + extra + ["--execute"]),
        observeCommand=observe,
    )


def run(a):
    ctx = {
        "environment": a.env,
        "audience": "internal-test" if a.env == "qa" else "public",
        "origin": "https://" + ENVIRONMENTS[a.env],
        "campaignId": CAMPAIGN,
        "chainId": CHAIN,
    }
    write = a.command in ("join", "settings")
    if a.command == "plan" or (write and not a.execute):
        return dict(
            ctx,
            mode="offline",
            networkCalls=0,
            writes=0,
            **(
                {
                    "phase": a.phase,
                    "name": a.name,
                    "chatLines": a.chat_lines,
                    "action": (
                        "arenaSettings"
                        if a.command == "settings"
                        else ("arenaTestFunds" if a.phase == "test" else "arenaRegister")
                    ),
                }
                if write
                else {}
            ),
        )
    wire = Wire(a.env)
    if a.command == "observe":
        from arena_join import participate

        return dict(ctx, data=participate(a, wire))
    try:
        phase = wire.query("arenaPhase", campaignId=CAMPAIGN)
    except GatewayError as exc:
        exc.initial_read = True
        raise
    ctx.update(stage=phase.get("stage"), dataPhase=phase.get("dataPhase"), entry=gate(phase))
    if a.command == "prepare":
        return prepare(a, wire, phase, ctx)
    if write:
        need(a.phase == phase.get("stage"), "phase-changed-stop")
        need(phase.get("view", {}).get("dataState") == "ready", "wait-for-current-view")
        if a.command == "join":
            need(ctx["entry"] in ("test-funds", "formal-registration"), ctx["entry"])
        need(os.name == "posix", "posix-required")
        check_execution(a)
        ensure_dependencies()
        from arena_join import participate

        return dict(ctx, data=participate(a, wire))
    return dict(ctx, data=public(a, wire, phase))


def access_denied(a, exc):
    """A 403 alone cannot identify the access policy or the result of a prior write."""
    env = a.env.upper() if a.env == "qa" else "Dev"
    details = {
        "environment": a.env,
        "host": ENVIRONMENTS[a.env],
        "method": "POST",
        "path": "/" + exc.route,
        "http": 403,
    }
    request_id = exc.details.get("requestId")
    if request_id is not None and re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", str(request_id)):
        details["requestId"] = request_id
    if a.command in ("phase", "prepare") or (a.command in ("join", "settings") and exc.initial_read):
        note = "This check submitted no entry."
    elif a.command in ("join", "settings", "observe") or exc.route == "exchange":
        note = "Check the original receipt when access returns. Do not resubmit."
    else:
        note = "Try the same read after access is restored."
    contact = "the internal QA team" if a.env == "qa" else "UpsideMAX support"
    return {
        "prompt": f"{env} access denied (HTTP 403). {note}\n"
        "1. Check access again   2. Get help   3. Stop",
        "next": f"Ask {contact} to verify access for this runtime. Retry only the phase check on request.",
        "support": details,
    }


def main():
    a = None
    try:
        a = parse(sys.argv[1:])
        result = run(a)
        if getattr(a, "commands", False) and "executeCommand" in result:
            print(f"Environment: {a.env} ({result['audience']}) / {CAMPAIGN} / {result['stage']}")
            print(result.get("prompt", "Owner terminal only. This submits one entry after confirmation."))
            print(result["executeCommand"])
            if "confirmation" in result:
                print("Confirmation:", result["confirmation"])
            print("Read-only receipt check:")
            print(result["observeCommand"])
        else:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        reason = "operation-incomplete"
        if isinstance(exc, (Rejected, protocol.ProofError)):
            reason = str(exc)
        elif isinstance(exc, (OSError, TimeoutError)):
            reason = "transport-unavailable"
        elif isinstance(exc, subprocess.CalledProcessError):
            reason = "dependency-install-failed"
        elif isinstance(exc, (EOFError, KeyboardInterrupt)):
            reason = "interrupted"
        error = {"ok": False, "reason": reason, "environment": a.env if a else None}
        if isinstance(exc, GatewayError):
            error["gateway"] = exc.details
        if isinstance(exc, GatewayError) and exc.details["http"] == 403:
            error.update(access_denied(a, exc))
            error["gateway"] = {k: v for k, v in error["support"].items() if k in ("http", "requestId")}
        elif reason in ("prepare-non-interactive", "entry-confirmation-mismatch"):
            error["next"] = (
                "Run prepare --non-interactive with the same options. Get approval for the prompt before running executeCommand."
            )
        elif reason == "restore-original-unlock-file":
            error["next"] = "Restore the original local unlock file from backup. Do not replace the wallet."
        elif reason in ("owner-passphrase-file-required", "invalid-passphrase-file"):
            error["next"] = (
                "Use an owner-configured private --passphrase-file or the original interactive wallet. Never send a passphrase in chat."
            )
        elif reason == "entry-rate-limited":
            error["next"] = "Wait retryAfterMs, then rerun the original join command with the same profile."
        elif reason == "read-rate-limited":
            error["next"] = "Respect retryAfterMs. Retry the read or observe any pending entry."
        elif reason in ("agent-expired-review-required", "agent-unbound-review-required"):
            error["next"] = (
                "Owner must review and restore the original agent binding separately before joining."
            )
        elif (
            a
            and getattr(a, "execute", False)
            and reason
            not in (
                "arena-unavailable",
                "phase-changed-stop",
                "run-in-owner-terminal",
                "registration-closed",
                "dependency-install-failed",
            )
        ):
            error["next"] = "Check original receipt before any retry."
        print(json.dumps(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
