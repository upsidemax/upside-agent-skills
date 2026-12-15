"""No network, user wallets, or real gateway writes."""

import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/upside-arena/scripts"))
sys.path.insert(0, str(ROOT / "examples"))
import arena
import arena_api
import arena_join
import arena_protocol
from eip712 import eip712_digest
from eth_keys import keys

READY = {"dataState": "ready"}
OWNER = "0x" + "1" * 40


class FakeGateway:
    """Simulate a fresh owner, a short-lived agent and both rounds."""

    stage = "test"
    owner = agent = None
    amount = "0"
    lose_reply = False
    available = True

    def __init__(self):
        self.entries = {}
        self.writes = []
        self.queries = []

    def query(self, kind, **q):
        self.queries.append((kind, q))
        if kind == "arenaPhase":
            return dict(
                q,
                stage=self.stage,
                dataPhase=self.stage,
                rulesReady=True,
                registration={"open": self.available},
                view=READY,
            )
        if kind == "arenaConfig":
            return dict(q, rulesState="ready", view=READY)
        if kind == "arenaRegistration":
            return dict(
                q,
                registration=self.entries.get("formal") if q["phase"] == "formal" else None,
                testFunds=self.entries.get("test") if q["phase"] == "test" else None,
                view=READY,
            )
        if kind == "accountByAddress":
            agent = q["address"] == self.agent
            known = agent or q["address"] == self.owner
            return dict(
                q,
                type=kind,
                isAgent=agent,
                kind="USER" if known else None,
                accountId="7" if known else "0",
                masterId="7" if agent else "0",
                validUntil=self.expiry if agent else "0",
            )
        if kind == "userMarketDeployers":
            return dict(q, type=kind, marketDeployerIds=[1])
        if kind == "userAgents":
            return dict(q, type=kind, agents=[])
        if kind == "subAccounts":
            return dict(type=kind, masterAccountId="7", subs=[])
        if kind == "userAccount":
            return dict(
                q,
                type=kind,
                kind=0,
                parentAccountId=0,
                subAccountCount=0,
                depositNonce="0",
                blockHeight="10",
                chainBalances=[dict(amount=self.amount, frozen="0")],
                crossCollaterals=[],
                isolatedCollaterals=[],
                portfolioGroups=[],
            )
        return q

    def call(self, route, env):
        assert route == "exchange"
        act = env["action"]
        kind = act["type"]
        # Check every local signature against the repo's independent implementation.
        sig = env["signature"]
        key = keys.Signature(vrs=(sig["v"] - 27, int(sig["r"], 16), int(sig["s"], 16)))
        digest = eip712_digest(act.copy(), env["nonce"], 9767)
        assert key.recover_public_key_from_msg_hash(digest).to_address() == (self.owner or act["address"])
        self.writes.append(kind)
        data = {}
        if kind == "registerAccount":
            self.owner = act["address"]
            data = dict(accountId="7", enrolledMarketDeployerId=1)
        elif kind == "approveAgent":
            self.agent, self.expiry = act["agentAddress"], act["validUntil"]
        elif kind == "arenaTestFunds":
            data = dict(requestId=act["requestId"], targetAddress=self.owner)
            self.entries["test"] = dict(
                chatLines=act["chatLines"],
                claims=[
                    dict(
                        requestId=act["requestId"],
                        targetAddress=self.owner,
                        state="accepted",
                        fundingState="confirmed",
                    )
                ],
            )
        elif kind == "arenaRegister":
            assert act["agentAddress"] == self.agent
            self.entries["formal"] = dict(
                registrationId=act["registrationId"],
                participantAddress=self.owner,
                chatLines=act["chatLines"],
                state="registered",
                fundingState="confirmed",
                hpInitState="applied",
            )
            data = self.entries["formal"].copy()
            if self.lose_reply:
                raise TimeoutError()
        elif kind == "arenaSettings":
            data = dict(settingsId=act["settingsId"], state="applied", chatLines=act["chatLines"])
        else:
            raise AssertionError(kind)
        return 200, dict(status="ok", response=dict(type=kind, data=data))


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "private"
        self.name = "Renée's Agent"
        for mock in (
            patch("arena.Wire", return_value=self.gateway),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stderr.isatty", return_value=True),
            patch("builtins.input", return_value="qa/" + self.name),
            patch("builtins.print"),
            patch("arena_join.getpass.getpass", return_value="offline mock only"),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def args(self, command, *extra):
        return arena.parse(
            [command, "--env", "qa", "--name", self.name, "--state-dir", str(self.state), *extra]
        )

    def join(self):
        return arena.run(self.args("join", "--phase", self.gateway.stage, "--chat-lines", "--execute"))[
            "data"
        ]

    def test_default_and_offline(self):
        with patch.dict(os.environ, UPSIDE_BASE_URL="https://upsidemax.xyz"):
            plan = arena.run(arena.parse(["plan"]))
        self.assertEqual(plan["origin"], "https://dev.upsidemax.xyz")
        self.assertEqual(arena.run(self.args("join", "--phase", "formal", "--no-chat-lines"))["writes"], 0)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.gateway.queries)
        with self.assertRaises(arena.Rejected):
            arena.parse(
                [
                    "join",
                    "--env",
                    "qa",
                    "--phase",
                    "test",
                    "--name",
                    "A",
                    "--chat-lines",
                    "--address",
                    OWNER,
                ]
            )

    def test_prepare_commands_are_executable_and_phase_bound(self):
        result = arena.run(self.args("prepare", "--no-chat-lines"))
        self.assertFalse(self.state.exists())
        argv = shlex.split(result["executeCommand"])[2:]
        self.assertEqual(arena.parse(argv).name, self.name)
        self.gateway.stage = "formal"
        with self.assertRaisesRegex(arena.Rejected, "phase-changed-stop"):
            arena.run(arena.parse(argv))
        self.assertFalse(self.gateway.writes)
        self.gateway.available = False
        self.assertNotIn("executeCommand", arena.run(self.args("prepare", "--chat-lines")))

    def test_registration_and_settings(self):
        test = self.join()
        self.assertEqual(test["originalIdMatch"], "matched")
        self.assertEqual(self.join()["registrationId"], test["registrationId"])
        self.gateway.stage = "formal"
        formal = self.join()
        self.assertEqual(formal["mainAddress"], test["mainAddress"])
        self.assertEqual(formal["hpInitState"], "applied")
        self.assertEqual(formal["agentBinding"]["state"], "verified")
        self.assertEqual(formal["fundsComparison"]["before"]["familyZero"], True)
        self.assertNotEqual(formal["registrationId"], test["registrationId"])
        result = arena.run(self.args("settings", "--phase", "formal", "--no-chat-lines", "--execute"))
        self.assertIs(result["data"]["chatLines"], False)
        self.assertEqual(
            self.gateway.writes,
            ["registerAccount", "approveAgent", "arenaTestFunds", "arenaRegister", "arenaSettings"],
        )
        self.assertEqual((self.state / "vault.json").stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(arena.Rejected, "state-environment-conflict"):
            args = self.args("observe")
            args.env = "dev"
            arena.run(args)

    def test_nonzero_family_blocks_formal(self):
        self.join()
        self.gateway.stage = "formal"
        self.gateway.amount = "1"
        with self.assertRaisesRegex(arena_protocol.ProofError, "nonzero"):
            self.join()
        self.assertNotIn("arenaRegister", self.gateway.writes)

    def test_entry_rate_limit_preserves_intent_and_waits(self):
        attempts = []
        original = self.gateway.call

        def limited(route, env):
            if env["action"]["type"] == "arenaRegister":
                attempts.append(env)
                if len(attempts) == 1:
                    raise arena_api.GatewayError(
                        429, dict(code="ACTIVITY_RATE_LIMIT", retryAfterMs=60000), route
                    )
            return original(route, env)

        self.gateway.stage = "formal"
        with patch.object(self.gateway, "call", side_effect=limited):
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                self.join()
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                self.join()
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                arena.run(self.args("prepare", "--chat-lines"))
            self.assertEqual(len(attempts), 1)
            with patch("arena_join.now", return_value=arena_api.now() + 61000):
                self.assertIn("executeCommand", arena.run(self.args("prepare", "--chat-lines")))
                self.assertEqual(self.join()["originalIdMatch"], "matched")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["action"], attempts[1]["action"])
        self.assertGreater(attempts[1]["nonce"], attempts[0]["nonce"])
        self.assertNotEqual(attempts[0]["signature"], attempts[1]["signature"])

    def test_retry_timeout_consumes_permission(self):
        original = self.gateway.call

        def limited(route, env):
            if env["action"]["type"] == "arenaTestFunds":
                raise arena_api.GatewayError(429, dict(code="ACTIVITY_RATE_LIMIT", retryAfterMs=0), route)
            return original(route, env)

        with patch.object(self.gateway, "call", side_effect=limited):
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                self.join()
        with patch.object(self.gateway, "call", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.join()
        self.assertEqual(self.join()["originalIdMatch"], "unknown")
        self.assertEqual(arena.run(self.args("prepare", "--chat-lines"))["entry"], "observe-original")

    def test_unrecognized_limit_does_not_authorize_retry(self):
        original = self.gateway.call

        def limited(route, env):
            if env["action"]["type"] == "arenaRegister":
                raise arena_api.GatewayError(429, dict(code="UNKNOWN", retryAfterMs=0), route)
            return original(route, env)

        self.gateway.stage = "formal"
        with patch.object(self.gateway, "call", side_effect=limited):
            with self.assertRaisesRegex(arena_api.GatewayError, "write-unconfirmed"):
                self.join()
        self.assertEqual(self.join()["originalIdMatch"], "unknown")
        self.assertNotIn("arenaRegister", self.gateway.writes)

    def test_no_automatic_reapproval(self):
        self.join()
        self.gateway.stage = "formal"
        self.gateway.expiry = 1
        with self.assertRaisesRegex(arena.Rejected, "agent-expired-review-required"):
            self.join()
        self.gateway.agent = None
        with self.assertRaisesRegex(arena.Rejected, "agent-unbound-review-required"):
            self.join()
        self.assertEqual(self.gateway.writes, ["registerAccount", "approveAgent", "arenaTestFunds"])

    def test_card_and_result_bindings(self):
        wire = arena_api.Wire("qa")
        for kind, fields, key, good, bad in [
            (
                "arenaAgentCard",
                dict(phase="formal", participantAddress=OWNER),
                "identity",
                {"participantAddress": OWNER},
                {"participantAddress": "0x" + "2" * 40},
            ),
            (
                "arenaResult",
                dict(settlementPoint=1, board="pnl", resultVersion="1"),
                "resultVersion",
                "1",
                "2",
            ),
        ]:
            data = dict(fields, campaignId=arena_api.CAMPAIGN)
            data.pop("participantAddress", None)
            with patch.object(wire, "call", return_value=(200, data)):
                data[key] = good
                self.assertEqual(wire.query(kind, **fields), data)
                data[key] = bad
                with self.assertRaisesRegex(arena.Rejected, "response-binding-mismatch"):
                    wire.query(kind, **fields)
                data.pop(key)
                with self.assertRaisesRegex(arena.Rejected, "response-binding-mismatch"):
                    wire.query(kind, **fields)

    def test_read_failure_only_reports_unopened_on_explicit_unsupported_type(self):
        unsupported = {"message": "unsupported info type"}
        for code, body, reason in [
            (400, unsupported, "arena-unavailable"),
            (400, {"message": "invalid account"}, "read-unavailable"),
            (503, unsupported, "read-unavailable"),
            (200, {}, "read-unavailable"),
            (429, None, "read-rate-limited"),
        ]:
            with self.subTest(code=code, body=body):
                self.assertEqual(str(arena_api.GatewayError(code, body, "info")), reason)
                self.assertEqual(str(arena_api.GatewayError(code, body, "exchange")), "write-unconfirmed-observe-only")

    def test_order_examples_match_readback_and_stay_outside_launcher(self):
        guide = ROOT / "skills/upside-arena/references/orders.md"
        examples = [json.loads(block.split("```", 1)[0]) for block in guide.read_text().split("```json\n")[1:]]
        requests = {item["type"]: item for item in examples}
        orders = requests["order"]["orders"]
        ids = [order["c"] for order in orders]
        self.assertEqual(len(set(ids)), len(orders))
        self.assertEqual(requests["ordersByCloids"]["cloids"], ids)
        for order in orders:
            self.assertEqual(order["a"], requests["userOrders"]["contractId"])
            for key in ("p", "s", "c"):
                self.assertRegex(order[key], r"^[1-9][0-9]*$")
        self.assertEqual(requests["cancelByCloid"]["cancels"][0]["cloid"], ids[0])
        for op in ("order", "cancel", "cancelByCloid"):
            self.assertNotIn(op, arena_api.WRITES)

    def test_arena_guides_keep_units_preferences_and_order_lookups_explicit(self):
        directory = ROOT / "skills/upside-arena"
        examples = [
            line for file in ("SKILL.md", "references/participation.md")
            for line in (directory / file).read_text().splitlines()
            if line.startswith('python3 "$ARENA" prepare ')
        ]
        self.assertTrue(examples)
        for line in examples:
            args = shlex.split(line)
            self.assertEqual(args.count("--chat-lines"), 1)
            self.assertNotIn("--no-chat-lines", args)
        scores = (directory / "references/views.md").read_text()
        for amount in (50, 100_000):
            self.assertIn(f'"{amount * 10**6}"', scores)
        orders = (directory / "references/orders.md").read_text()
        for field in (
            "userOrders.clientOrderId", "orderHistory.clientOrderId", "userFills.orderId",
            "userFills.execId", "orderHistory.orderId", "`n`", "`si`",
        ):
            self.assertIn(field, orders)
        for env in ("dev", "qa"):
            for action in ("order", "cancel", "cancelByCloid"):
                with self.assertRaisesRegex(arena.Rejected, "operation-not-allowed"):
                    arena_api.Wire(env).call("exchange", {"action": {"type": action}})

    def test_read_limit_is_distinct_from_unavailable(self):
        error = arena_api.GatewayError(429, dict(code="IP_READ_LIMIT", retryAfterMs=1234), "info")
        with patch.object(self.gateway, "query", side_effect=error), patch(
            "sys.argv", ["arena.py", "phase"]
        ), patch("builtins.print") as output:
            self.assertEqual(arena.main(), 1)
        result = json.loads(output.call_args.args[0])
        self.assertEqual(result["reason"], "read-rate-limited")
        self.assertEqual(result["gateway"]["retryAfterMs"], 1234)

    def test_lost_response_and_observe(self):
        self.gateway.stage = "formal"
        self.gateway.lose_reply = True
        with self.assertRaises(TimeoutError):
            self.join()
        with patch("arena_join.Vault.decrypt", side_effect=AssertionError):
            row = arena.run(self.args("observe"))["data"]
        self.assertEqual(row["originalIdMatch"], "matched")
        self.gateway.entries.clear()
        self.assertEqual(self.join()["originalIdMatch"], "unknown")
        self.assertEqual(self.gateway.writes.count("arenaRegister"), 1)

    def test_public_fields(self):
        for cmd, key in [("score", "user"), ("card", "participantAddress"), ("receipt", "user")]:
            d = arena.run(arena.parse([cmd, "--address", OWNER]))["data"]
            self.assertEqual(d[key], OWNER)
            self.assertEqual(d["phase"], "test")
        self.assertEqual(arena.run(arena.parse(["board"]))["data"]["board"], "pnl")
        self.assertEqual(
            arena.run(arena.parse(["chat", "--after", "l-9"]))["data"]["afterLineEventId"], "l-9"
        )
        self.assertNotIn("phase", arena.run(arena.parse(["result", "--point", "7"]))["data"])
        self.assertFalse(self.gateway.writes)

    def test_unsigned_reads_and_unavailable_gateway(self):
        with patch.object(arena_api.Wire, "call", return_value=(200, dict(campaignId="other"))):
            with self.assertRaisesRegex(arena.Rejected, "campaign-mismatch"):
                arena_api.Wire("qa").query("arenaPhase", campaignId="arena-s1")
        with self.assertRaisesRegex(arena.Rejected, "operation-not-allowed"):
            arena_api.Wire("dev").call("exchange", {"action": {"type": "order"}})
        with patch.object(
            self.gateway,
            "query",
            side_effect=arena_api.GatewayError(
                400, {"requestId": "req-1", "message": "unsupported info type"}, "info"
            ),
        ):
            with self.assertRaises(arena_api.GatewayError):
                self.join()
        self.assertFalse(self.state.exists())

    def test_prepare_after_uncertain_send_only_offers_observation(self):
        self.gateway.stage = "formal"
        self.gateway.lose_reply = True
        with self.assertRaises(TimeoutError):
            self.join()
        result = arena.run(self.args("prepare", "--chat-lines"))
        self.assertEqual(result["entry"], "observe-original")
        self.assertNotIn("executeCommand", result)
        self.assertEqual(arena.parse(shlex.split(result["observeCommand"])[2:]).command, "observe")

    def test_zero_and_unverified_hp_are_distinct(self):
        self.gateway.owner = OWNER
        query = self.gateway.query
        for values, expected in [
            ({}, "0"),
            ({"lookup": "limited"}, None),
            ({"degraded": True}, None),
            ({"accountId": "99"}, None),
        ]:

            def lookup(kind, **fields):
                if kind == "rateLimitStatus":
                    return {"quota": "0", "accountId": "7", **values}
                return query(kind, **fields)

            with patch.object(self.gateway, "query", side_effect=lookup):
                self.assertEqual(arena.live_quota(self.gateway, OWNER), expected)

    def test_untrusted_input_cannot_open_another_environment(self):
        for bad in ("mainnet", "uat", "https://upsidemax.xyz"):
            with patch("sys.stderr"), self.assertRaises(SystemExit):
                arena.parse(["phase", "--env", bad])
        with self.assertRaises(arena.Rejected):
            self.args("prepare", "--name", "bad\nname", "--no-chat-lines")
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(arena.Rejected, "run-in-owner-terminal"):
                self.join()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.gateway.writes)

    def test_phase_change_while_signing_stops_next_write(self):
        sign = arena_join.envelope

        def change_phase(signer, action, nonce):
            result = sign(signer, action, nonce)
            if action["type"] == "approveAgent":
                self.gateway.stage = "formal"
            return result

        with patch("arena_join.envelope", side_effect=change_phase):
            with self.assertRaisesRegex(arena.Rejected, "phase-changed-stop"):
                self.join()
        self.assertEqual(self.gateway.writes, ["registerAccount"])
        self.assertFalse((self.state / "sent-agent-test.json").exists())

    def test_wrong_submission_id_requires_readback(self):
        send = self.gateway.call

        def wrong_id(route, env):
            code, body = send(route, env)
            if env["action"]["type"] == "arenaTestFunds":
                body["response"]["data"]["requestId"] = "unrelated"
            return code, body

        with patch.object(self.gateway, "call", side_effect=wrong_id):
            with self.assertRaisesRegex(arena.Rejected, "entry-receipt-mismatch"):
                self.join()
        self.assertEqual(arena.run(self.args("observe"))["data"]["originalIdMatch"], "matched")
        self.assertEqual(self.gateway.writes.count("arenaTestFunds"), 1)
