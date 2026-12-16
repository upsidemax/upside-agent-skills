#!/usr/bin/env python3
"""Upside Arena on Dev. Public views and offline planning use only the standard library."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys

from arena_api import (
    check_execution,
    operation,
    now,
    join_confirmation,
    profile_path,
    profile_root,
    profile_id,
    settings_confirmation,
    CAMPAIGN,
    CHAIN,
    ENVIRONMENTS,
    GatewayError,
    Rejected,
    Wire,
    wire_object,
    need,
)
import arena_protocol as protocol
from arena_binding import binding, optional_binding
from arena_views import SCENES, competition_markets, reactions

VIEWS = {
    "phase": "arenaPhase",
    "rules": "arenaConfig",
    "markets": "configs",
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
TRADE_WRITES = ("order", "cancel", "modify", "action")
TRADING = ("book", "orders", "fills", *TRADE_WRITES)


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in [
        *VIEWS,
        "info",
        "binding",
        "renew",
        "identity",
        "reactions",
        "prepare",
        "plan",
        "join",
        "observe",
        "settings",
        *TRADING,
    ]:
        p = commands.add_parser(command, allow_abbrev=False)
        write = command in ("join", "settings")
        signed = command in ("renew", *TRADE_WRITES)
        p.add_argument("--env", choices=list(ENVIRONMENTS), default="dev", help="Arena runs on Dev.")
        if command in ACCOUNT | {"binding", "identity", "join", "prepare", "reactions", "orders", "fills"}:
            p.add_argument(
                "--address",
                required=command in ACCOUNT or command in ("identity", "binding"),
                help="Main wallet public address",
            )
        if command in PHASED | {"join", "observe", "settings", "reactions"}:
            p.add_argument("--phase", choices=PHASES, required=write)
        if command in ("board", "result"):
            p.add_argument("--board", choices=BOARDS, default="pnl")
        if command == "prepare":
            p.add_argument(
                "--commands", action="store_true", help="Print the approval card and launcher commands"
            )
            p.add_argument("--non-interactive", action="store_true", help=argparse.SUPPRESS)
        if command in ("prepare", "join", "renew"):
            p.add_argument(
                "--agent-minutes",
                type=int,
                default=protocol.DEFAULT_AGENT_MINUTES,
                help="Finite duration for a new approval, in minutes (default 15)",
            )
        if command in ("binding", "receipt"):
            p.add_argument("--agent-address", help="Exact public API wallet address to verify")
        if write or signed:
            p.add_argument("--confirm", help="Confirmation token from the preview")
        if command == "result":
            p.add_argument("--point", choices=[7, 14, 21, 30], type=int, required=True)
            p.add_argument("--version")
        if command == "reactions":
            p.add_argument("--scene", choices=SCENES, help="Filter published lines by scene")
        if command in ("chat", "events", "reactions"):
            p.add_argument("--after", help="Last cursor returned by this feed in the same phase")
        if command in ("join", "settings", "observe", "prepare", "reactions", "renew", *TRADING[1:]):
            p.add_argument("--name", required=command not in ("prepare", "reactions", "orders", "fills"))
            p.add_argument("--state-dir")
        if command in TRADING and command != "action":
            p.add_argument(
                "--contract",
                required=command in ("book", "order", "cancel", "modify"),
                help="Pair name such as BTC-USDC, its base symbol or its contract ID",
            )
        if command == "book":
            p.add_argument("--depth", type=int, choices=range(1, 21), default=5, metavar="1-20")
        if command == "fills":
            p.add_argument("--limit", type=int, choices=range(1, 101), default=50, metavar="1-100")
        if command in ("action", "info"):
            p.add_argument("--json", required=True, help="Unsigned wire JSON object for this command")
        if command in ("order", "modify"):
            p.add_argument("--price", required=command == "order", help="Displayed price or market price bound")
            p.add_argument("--size", required=command == "order", help="Displayed total quantity including fills")
        if command == "order":
            p.add_argument("--side", choices=["buy", "sell"], required=True)
            mode = p.add_mutually_exclusive_group()
            mode.add_argument("--tif", choices=["gtc", "ioc", "alo", "fok"])
            mode.add_argument("--market", action="store_true", help="IOC with --price as the execution bound")
            p.add_argument("--reduce-only", action="store_true")
        if command in TRADE_WRITES:
            p.add_argument("--wallet-command", help="Absolute path of the approved wallet adapter")
        if command in ("order", "cancel", "modify"):
            p.add_argument("--cloid", help="Client order ID")
        if command in ("cancel", "modify"):
            p.add_argument("--order-id", "--oid", help="Exchange order ID, instead of --cloid")
        if write or command == "prepare":
            p.add_argument("--chat-lines", action=argparse.BooleanOptionalAction, required=write)
        if write or signed:
            p.add_argument("--execute", action="store_true", help="Submit the approved action")
        if write or signed or command == "prepare":
            p.add_argument(
                "--passphrase-file", help="Owner-only local file for an existing or imported wallet"
            )
        if command in ("join", "prepare"):
            p.add_argument("--agent-address")
            signer = p.add_mutually_exclusive_group()
            signer.add_argument("--env-file")
            signer.add_argument("--wallet-command")
    a = parser.parse_args(argv)
    if getattr(a, "address", None):
        a.address = protocol._address(a.address)
    if hasattr(a, "agent_minutes"):
        need(
            0 < a.agent_minutes and now() + a.agent_minutes * 60_000 < protocol.I64_MAX,
            "invalid-agent-duration",
        )
    if a.command in ("binding", "receipt") and a.agent_address:
        a.agent_address = protocol._address(a.agent_address)
    if a.command == "order":
        a.tif = a.tif or "gtc"
    if a.command == "modify":
        need(a.price is not None or a.size is not None, "modify-price-or-size-required")
    if a.command in ("order", "cancel", "modify"):
        order_id = getattr(a, "order_id", None)
        need(a.command == "order" or (a.cloid is None) != (order_id is None), "one-order-reference-required")
        for value in (a.cloid, order_id):
            need(
                value is None
                or (re.fullmatch("[1-9][0-9]{0,18}", value) and int(value) <= protocol.I64_MAX),
                "invalid-order-reference",
            )
    if a.command in TRADE_WRITES:
        need(not a.wallet_command or Path(a.wallet_command).is_absolute(), "absolute-adapter-required")
    if a.command in ("settings", "renew", *TRADE_WRITES) and a.passphrase_file:
        a.passphrase_file = str(Path(a.passphrase_file).expanduser().absolute())
    if getattr(a, "name", None) is not None:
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
                not a.wallet_command and (a.command == "prepare" or a.confirm),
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
            need(
                a.wallet_command
                or a.env_file
                or (a.command == "join" and a.confirm and (profile_path(a) / "vault.json").is_file()),
                "public-address-is-not-signing-authority",
            )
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
    if a.command == "reactions":
        stage = a.phase or phase.get("dataPhase") or phase.get("stage")
        need(stage in PHASES, "no-data-phase")
        if not a.address or a.name or a.state_dir:
            entries = [item for item in saved_entries(a, stage) if item["phase"] == stage]
            need(entries, "saved-entry-or-address-required")
            if len(entries) > 1:
                return dict(state="choose-profile", profiles=sorted(item["name"] for item in entries))
            a.address = protocol._address(entries[0]["owner"])
            a.name = entries[0]["name"]
        return dict(reactions(wire, stage, a.address, a.scene, a.after), profile=a.name)
    if a.command == "markets":
        return competition_markets(wire)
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
    if a.command == "receipt":
        return dict(data, agentBinding=optional_binding(wire.query, a.address, a.agent_address))
    if a.command == "rules":
        try:
            markets = competition_markets(wire)
        except GatewayError as exc:
            if exc.details["http"] in (403, 429):
                raise
            markets = dict(source="configs.contracts", state="unknown", gateway=exc.details)
        except (Rejected, protocol.ProofError, OSError) as exc:
            if str(exc) == "runtime-network-permission-required":
                raise
            markets = dict(source="configs.contracts", state="unknown")
        return dict(data, competitionMarkets=markets)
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


def saved_entries(a, stage):
    """Read only this environment's public intent metadata, never wallet material."""
    if a.name is not None or a.state_dir:
        paths = [profile_path(a)]
    else:
        root = profile_root(a.env)
        if not root.exists():
            return []
        paths = sorted(path for path in root.iterdir() if re.fullmatch("[a-f0-9]{24}", path.name))
    choices = []
    for path in paths:
        if not path.exists():
            continue
        from arena_wallet import Vault

        vault = Vault(path, create=False)
        if not any(path.iterdir()):
            continue
        vault.scope(a.env, readonly=True)
        for key in dict.fromkeys([stage, "test", "formal"]):
            if not vault.has(f"intent-{key}.json"):
                continue
            item = vault.load(f"intent-{key}.json")
            name = item.get("name")
            need(
                item.get("env") == a.env
                and item.get("phase") == key
                and isinstance(name, str)
                and 1 <= len(name) <= 32
                and name.isprintable()
                and name == name.strip()
                and type(item.get("chatLines")) is bool
                and (a.name is None or name == a.name),
                "saved-intent-mismatch",
            )
            need(a.state_dir or path.name == profile_id(name), "saved-intent-mismatch")
            if a.name or a.state_dir:
                need(not a.address or item.get("owner") == a.address, "signer-address-mismatch")
            if not a.address or item.get("owner") == a.address:
                choices.append(item)
            break
        else:
            need(a.name is not None or not vault.has("vault.json"), "saved-profile-name-required")
    return choices


def settings_preview(a):
    args = [
        sys.executable,
        str(Path(__file__).resolve()),
        "settings",
        "--env",
        a.env,
        "--phase",
        a.phase,
        "--name=" + a.name,
        "--chat-lines" if a.chat_lines else "--no-chat-lines",
    ]
    if a.state_dir:
        args.extend(["--state-dir", str(profile_path(a).absolute())])
    if a.passphrase_file:
        args.extend(["--passphrase-file", a.passphrase_file])
    args.extend(["--execute", "--confirm", settings_confirmation(a)])
    return shlex.join(args)


def prepare(a, wire, phase, ctx):
    ctx.update(writes=0)
    if ctx["entry"] not in ("formal-registration", "test-funds"):
        return ctx
    cfg = wire.query("arenaConfig", campaignId=CAMPAIGN)
    need(
        cfg.get("rulesState") == "ready" and cfg.get("view", {}).get("dataState") == "ready",
        "rules-not-ready",
    )
    entries = saved_entries(a, phase["stage"])
    if len(entries) > 1:
        names = sorted(item["name"] for item in entries)
        return dict(
            ctx,
            entry="choose-profile",
            profiles=names,
            prompt="Which Arena profile?\n" + "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1)),
        )
    prior = entries[0] if entries else None
    if a.name is None:
        a.name = prior["name"] if prior else "Racer-" + secrets.token_hex(4)
    if a.chat_lines is None:
        a.chat_lines = prior["chatLines"] if prior else True
    ctx.update(name=a.name, chatLines=a.chat_lines)
    prefix = ["python3", str(Path(__file__).resolve())]
    common = ["--env", a.env, "--phase", phase["stage"], "--name=" + a.name]
    if a.state_dir:
        common += ["--state-dir", str(Path(a.state_dir).expanduser().absolute())]
    observe = shlex.join(prefix + ["observe"] + common)
    profile = profile_path(a)
    if (profile / ("sent-entry-" + phase["stage"] + ".json")).exists():
        from arena_join import Vault, entry_pending

        if entry_pending(Vault(profile, create=False), phase["stage"]):
            return dict(ctx, entry="observe-original", observeCommand=observe)
    if prior and prior["phase"] == phase["stage"]:
        need(prior["chatLines"] == a.chat_lines, "saved-intent-mismatch")
    extra = ["--chat-lines" if a.chat_lines else "--no-chat-lines"]
    if a.address:
        receipt = wire.query("arenaRegistration", campaignId=CAMPAIGN, phase=phase["stage"], user=a.address)
        need(receipt.get("view", {}).get("dataState") == "ready", "entry-unverified")
        key = "registration" if phase["stage"] == "formal" else "testFunds"
        need(key in receipt, "missing-entry-view")
        if receipt[key] is not None:
            return dict(ctx, entry="existing-record", data=receipt)
    wallet = a.address or ("saved wallet" if (profile / "vault.json").exists() else "new dedicated wallet")
    if prior and not a.address:
        need((profile / "vault.json").is_file(), "saved-signer-required")
        # Bind approval to the actual owner even if the profile changes after preview.
        a.address = protocol._address(prior["owner"])
        wallet = f"saved wallet {a.address[:6]}…{a.address[-4:]}"
    for option in ("address", "agent_address", "wallet_command", "env_file", "passphrase_file"):
        value = getattr(a, option)
        if value:
            extra += ["--" + option.replace("_", "-"), value]
    if not a.wallet_command and not a.passphrase_file:
        need(
            not a.env_file
            and (not (profile / "vault.json").exists() or (profile / "unlock.json").exists()),
            "owner-passphrase-file-required",
        )
    extra += ["--agent-minutes", str(a.agent_minutes)]
    extra += ["--confirm", join_confirmation(a, phase["stage"])]
    action = "Claim test funds" if phase["stage"] == "test" else "Register"
    lines = [
        f"Dev · {'Public name' if phase['stage'] == 'formal' else 'Profile'} {a.name} · CHAT LOG {'on' if a.chat_lines else 'off'}",
        f"Wallet: {wallet}"
        + (" · unlocks under this OS account" if not a.wallet_command and not a.passphrase_file else ""),
        f"Includes account setup, MD1 and {a.agent_minutes}-minute agent trading access if needed.",
        "No orders or transfers."
        + (
            " Name and wallet are fixed. Registration may restrict transfers."
            if phase["stage"] == "formal"
            else ""
        ),
        f"1. {action}   2. Edit   3. Cancel",
    ]
    ctx["prompt"] = "\n".join(lines)
    return dict(
        ctx,
        executeCommand=shlex.join(prefix + ["join"] + common + extra + ["--execute"]),
        observeCommand=observe,
    )


def run(a):
    ctx = {
        "environment": a.env,
        "audience": "public",
        "origin": "https://" + ENVIRONMENTS[a.env],
        "campaignId": CAMPAIGN,
        "chainId": CHAIN,
    }
    write = a.command in ("join", "settings")
    if a.command == "plan" or (write and not a.execute):
        if a.command == "settings":
            ctx["executeCommand"] = settings_preview(a)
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
    with operation(wire):
        return online(a, wire, ctx, write)


def online(a, wire, ctx, write):
    if a.command == "info":
        _, response = wire.call("info", wire_object(a.json))
        return dict(ctx, data=response)
    if a.command == "binding":
        return dict(ctx, data=binding(wire.query, a.address, a.agent_address))
    if a.command == "observe":
        from arena_join import participate

        return dict(ctx, data=participate(a, wire))
    try:
        phase = wire.query("arenaPhase", campaignId=CAMPAIGN)
    except GatewayError as exc:
        exc.initial_read = True
        raise
    ctx.update(stage=phase.get("stage"), dataPhase=phase.get("dataPhase"), entry=gate(phase))
    if a.command == "renew":
        from arena_join import renew

        a.phase = phase.get("stage")
        need(a.phase in PHASES and phase.get("view", {}).get("dataState") == "ready", "inactive-phase")
        if a.execute:
            need(a.confirm, "renew-preview-required")
            ensure_dependencies()
        return dict(ctx, data=renew(a, wire))
    if a.command == "prepare":
        return prepare(a, wire, phase, ctx)
    if a.command in TRADING:
        import arena_trade

        if a.command in TRADE_WRITES and a.execute:
            need(a.confirm, "trade-preview-required")
            need(os.name == "posix", "posix-required")
            ensure_dependencies()
        return dict(ctx, data=arena_trade.run(a, wire))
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
    elif a.command in TRADE_WRITES and exc.route == "exchange":
        note = "Check orders, fills or the affected setting when access returns. Do not resubmit."
    elif a.command in ("join", "settings", "observe") or exc.route == "exchange":
        note = "Check the original receipt when access returns. Do not resubmit."
    else:
        note = "Try the same read after access is restored."
    return {
        "prompt": f"Dev access denied (HTTP 403). {note}\n"
        "1. Check access again   2. Get help   3. Stop",
        "next": "Ask UpsideMAX support to verify access for this runtime. Retry only the phase check on request.",
        "support": details,
    }


def main():
    a = None
    try:
        a = parse(sys.argv[1:])
        result = run(a)
        if getattr(a, "commands", False) and "executeCommand" in result:
            print(f"Environment: {a.env} ({result['audience']}) / {CAMPAIGN} / {result['stage']}")
            print(result["prompt"])
            print(result["executeCommand"])
            print("Read-only receipt check:")
            print(result["observeCommand"])
        else:
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        reason = "operation-incomplete"
        if isinstance(exc, (Rejected, protocol.ProofError)):
            reason = str(exc)
        elif isinstance(exc, PermissionError):
            reason = "runtime-file-permission-required"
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
        elif reason in (
            "runtime-network-permission-required",
            "runtime-file-permission-required",
            "dependency-install-failed",
        ):
            error["next"] = (
                "Request the minimum needed access in this agent. Resume the same preview after approval. If a write may have been sent, check its receipt first."
            )
        elif reason in ("settings-preview-required", "settings-confirmation-mismatch"):
            error["next"] = "Run settings without --execute and use its executeCommand after approval."
        elif reason in ("prepare-non-interactive", "entry-confirmation-mismatch"):
            error["next"] = (
                "Run prepare with the same options. Get approval for the prompt before running executeCommand."
            )
        elif reason == "restore-original-unlock-file":
            error["next"] = "Restore the original local unlock file from backup. Do not replace the wallet."
        elif reason in ("owner-passphrase-file-required", "invalid-passphrase-file"):
            error["next"] = (
                "Use a configured private passphrase file or an approved wallet adapter in this agent. Never request secrets in chat."
            )
        elif reason in (
            "renewal-unconfirmed-check-binding",
            "original-slot-not-found",
            "agent-not-expired",
        ):
            error["next"] = "Check the original agent with binding. Do not replay or replace the approval."
        elif reason in ("renew-preview-required", "renewal-confirmation-mismatch"):
            error["next"] = "Preview renew again and obtain approval of the exact duration and address."
        elif (
            a
            and a.command in TRADE_WRITES
            and getattr(a, "execute", False)
            and reason
            in (
                "trade-preview-missing-or-used",
                "order-already-sent-reconcile",
                "write-unconfirmed-observe-only",
                "transport-unavailable",
                "operation-incomplete",
            )
        ):
            error["next"] = (
                "The outcome is unknown. Check orders, fills or the affected setting for this profile before previewing again and obtaining fresh approval. Never resend the same client order ID."
            )
        elif reason == "write-unconfirmed-observe-only":
            error["next"] = "The outcome is unknown. Check the original receipt or binding. Do not resubmit."
        elif reason == "transport-unavailable":
            error["next"] = (
                "Retry a read once on the same host. For an attempted write, check its original receipt or binding first. Never replay an uncertain write."
            )
        elif reason == "entry-rate-limited":
            error["next"] = "Wait retryAfterMs, then rerun the original join command with the same profile."
        elif reason == "read-rate-limited":
            error["next"] = "Respect retryAfterMs. Retry the read or observe any pending entry."
        elif reason in ("trade-preview-required", "trade-confirmation-mismatch", "trade-preview-expired"):
            error["next"] = (
                "Preview the same action again and run its executeCommand unchanged."
            )
        elif reason in ("trade-rejected", "trade-rate-limited"):
            error["next"] = (
                "The gateway refused this request and nothing was placed. Fix the reported cause or wait retryAfterMs, then preview again."
            )
        elif reason in (
            "invalid-price-step",
            "invalid-size-step",
            "below-minimum-notional",
            "size-above-market-limit",
        ):
            error["next"] = (
                "Run book for this pair and use its priceStep, sizeStep and limits. Never round silently."
            )
        elif reason in ("market-not-found", "market-ambiguous"):
            error["next"] = "Run markets and pass one exact pair name or contract ID."
        elif reason in ("agent-expired-review-required", "agent-unbound-review-required"):
            error["next"] = (
                "Check binding for the saved agent. For a confirmed expired arena-client slot, preview renew and request explicit approval."
            )
        elif (
            a
            and getattr(a, "execute", False)
            and reason
            not in (
                "arena-unavailable",
                "phase-changed-stop",
                "settings-preview-required",
                "registration-closed",
                "dependency-install-failed",
            )
        ):
            error["next"] = "Check original receipt before any retry."
        print(json.dumps(error))
        return 1


if __name__ == "__main__":
    sys.exit(main())
