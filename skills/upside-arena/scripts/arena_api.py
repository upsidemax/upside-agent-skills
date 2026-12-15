"""Bounded transport. Only the Arena origin and explicit operations are accepted."""

import hashlib
from pathlib import Path
import http.client
import json
import ssl
import time
import arena_protocol as protocol

ENVIRONMENTS = {"dev": "dev.upsidemax.xyz"}
CHAIN = 9767
CAMPAIGN = "arena-s1"
MAX_BYTES = 1_048_576
READS = {
    "configs",
    "arenaPhase",
    "arenaConfig",
    "arenaRegistration",
    "arenaAgentLines",
    "arenaEvents",
    "arenaSettlement",
    "arenaNetwork",
    "arenaScore",
    "arenaStatus",
    "arenaAgentCard",
    "arenaLeaderboard",
    "arenaResult",
    "arenaRoster",
    "rateLimitStatus",
    "userAgents",
    "accountByAddress",
    "subAccounts",
    "userMarketDeployers",
    "userAccount",
    "l2Book",
    "userOrders",
    "userFills",
    "ordersByCloids",
}
WRITES = {
    "registerAccount",
    "approveAgent",
    "enrollUserToMarketDeployer",
    "arenaRegister",
    "arenaTestFunds",
    "arenaSettings",
}
# Signed only by the saved profile's delegated agent, after an approved preview.
TRADES = {"order", "cancel", "cancelByCloid"}


def profile_root(env):
    return Path.home() / ".local/share/upside-arena" / env


def profile_id(name):
    return hashlib.sha256(name.encode()).hexdigest()[:24]


def profile_path(args):
    if args.state_dir:
        return Path(args.state_dir).expanduser()
    return profile_root(args.env) / profile_id(args.name)


class Rejected(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise Rejected(reason)


def canonical(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def now():
    return int(time.time() * 1000)


class GatewayError(Rejected):
    def __init__(self, status, row, route):
        reason = "write-unconfirmed-observe-only"
        if route == "info":
            if status == 429:
                reason = "read-rate-limited"
            elif status == 400 and isinstance(row, dict) and row.get("message") == "unsupported info type":
                reason = "arena-unavailable"
            else:
                reason = "read-unavailable"
        elif route == "entry":
            reason = "entry-rate-limited"
        self.initial_read = False
        self.route = route
        if status == 403 and route == "info":
            reason = "read-access-denied"
        super().__init__(reason)
        self.details = {"http": status}
        if isinstance(row, dict):
            if row.get("message") == "unsupported info type":
                self.details["message"] = "unsupported info type"
            for key in ("requestId", "code", "reason", "retryAfterMs", "scope"):
                value = row.get(key)
                if isinstance(value, (str, int)) and len(str(value)) <= 128:
                    self.details[key] = value


class Wire:
    def __init__(self, env):
        self.env = env
        self.host = ENVIRONMENTS[env]
        self.end = time.monotonic() + 120

    def call(self, route, body):
        need(route in ("info", "exchange"), "route-not-allowed")
        kind = body.get("type") if route == "info" else body.get("action", {}).get("type")
        need(kind in (READS if route == "info" else WRITES | TRADES), "operation-not-allowed")
        left = self.end - time.monotonic()
        need(left > 0, "operation-deadline")
        conn = http.client.HTTPSConnection(
            self.host, timeout=min(5, left), context=ssl.create_default_context()
        )
        try:
            conn.request(
                "POST",
                "/" + route,
                canonical(body),
                {"Content-Type": "application/json", "User-Agent": "UpsideArena/1.0"},
            )
            r = conn.getresponse()
            raw = r.read(MAX_BYTES + 1)
            if r.status == 403 and len(raw) > MAX_BYTES:
                raise GatewayError(403, {}, route)
            need(len(raw) <= MAX_BYTES, "response-too-large")
            try:
                row = json.loads(raw, object_pairs_hook=protocol._no_duplicate_keys)
            except ValueError:
                row = {}
            # An asynchronous trade is acknowledged with HTTP 202 and no per-order result.
            accepted = r.status == 200 or (r.status == 202 and kind in TRADES)
            if not accepted or not isinstance(row, dict) or not row or row.get("status") == "error":
                raise GatewayError(r.status, row, route)
            return r.status, row
        except PermissionError:
            raise Rejected("runtime-network-permission-required") from None
        except (http.client.HTTPException, OSError):
            raise Rejected("transport-unavailable") from None
        finally:
            conn.close()

    def query(self, kind, **fields):
        code, row = self.call("info", dict(type=kind, **fields))
        need(code == 200 and isinstance(row, dict), "read-unavailable")
        row = row.get("response", row)
        need(isinstance(row, dict), "invalid-read-shape")
        if "type" in row:
            need(row["type"] == kind, "wrong-read-type")
        data = row.get("data", row)
        need(isinstance(data, dict), "invalid-read-shape")
        if kind.startswith("arena"):
            need(data.get("campaignId") == CAMPAIGN, "campaign-mismatch")
            for field in ("phase", "user", "board", "settlementPoint", "resultVersion"):
                if field in fields:
                    need(data.get(field) == fields[field], "response-binding-mismatch")
            if kind == "arenaAgentCard":
                identity = data.get("identity")
                need(
                    isinstance(identity, dict)
                    and isinstance(identity.get("participantAddress"), str)
                    and identity["participantAddress"].lower() == fields["participantAddress"],
                    "response-binding-mismatch",
                )
        return data


def join_confirmation(a, phase):
    """Public checksum for the reviewed options, never proof of owner identity."""
    options = [
        CAMPAIGN,
        a.env,
        phase,
        a.name,
        a.chat_lines,
        a.agent_minutes,
        str(profile_path(a).resolve()),
        a.address,
        a.agent_address,
        a.wallet_command,
        a.env_file,
        a.passphrase_file,
    ]
    return hashlib.sha256(canonical(options)).hexdigest()[:20]


def settings_confirmation(a):
    options = [
        "arenaSettings",
        CAMPAIGN,
        a.env,
        a.phase,
        a.name,
        a.chat_lines,
        str(profile_path(a).resolve()),
        a.passphrase_file,
    ]
    return hashlib.sha256(canonical(options)).hexdigest()[:20]


def check_execution(a):
    if a.command == "settings" and a.confirm is not None:
        need(a.execute and a.confirm == settings_confirmation(a), "settings-confirmation-mismatch")
    elif a.command == "join" and a.confirm is not None:
        need(a.execute and a.confirm == join_confirmation(a, a.phase), "entry-confirmation-mismatch")
    else:
        import sys

        need(
            sys.stdin.isatty() and sys.stderr.isatty(),
            "prepare-non-interactive" if a.command == "join" else "settings-preview-required",
        )
