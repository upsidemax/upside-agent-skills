"""No network, user wallets, or real gateway writes."""

import json
import os
from pathlib import Path
import shlex
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/upside-arena/scripts"))
sys.path.insert(0, str(ROOT / "examples"))
import arena
import arena_api
import arena_join
import arena_protocol
import arena_wallet
from eip712 import eip712_digest
from eth_keys import keys

READY = {"dataState": "ready"}
CONTRACTS = [
    dict(
        contractId=number,
        name=name,
        status=status,
        marketDeployerId=1,
        listingTime=0,
        priceScale=1,
        qtyScale=4,
        tickSize="5",
        stepSize="100",
        notionalScaleMultiplier="10",
        maxOrderSize="500000",
    )
    for number, name, status in [
        (3, "AAA-USDC", "Active"),
        (4, "BBB-USDC", "Active"),
        (5, "BBB-USDT", "Active"),
        (6, "CCC-USDC", "Delisted"),
    ]
]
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
        self.sent = []
        self.book = {}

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
        if kind == "configs":
            return dict(type=kind, minNotionalValue="1000000", contracts=[dict(c) for c in CONTRACTS])
        if kind in ("userOrders", "ordersByCloids"):
            rows = [o for o in self.book.values() if o["clientOrderId"] in q.get("cloids", [o["clientOrderId"]])]
            return dict(q, type=kind, truncated=False, orders=rows)
        if kind == "userFills":
            return dict(q, type=kind, truncated=False, fills=[])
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
        owner_flow = kind in {
            "registerAccount", "approveAgent", "arenaTestFunds", "arenaRegister", "arenaSettings",
            "enrollUserToMarketDeployer",
        }
        signer = (self.owner or act["address"]) if owner_flow else self.agent
        assert key.recover_public_key_from_msg_hash(digest).to_address() == signer
        self.writes.append(kind)
        self.sent.append(env)
        data = {}
        if kind == "order" and len(act["orders"]) > 1:
            assert env["sync"] is True
            return 200, dict(response=dict(data=dict(statuses=["success", {"errorCode": 11002}])))
        if kind == "order":
            assert env["sync"] is True and act["grouping"] == "na"
            leg = act["orders"][0]
            self.book[leg["c"]] = dict(
                id=str(900 + len(self.writes)),
                clientOrderId=leg["c"],
                contractId=leg["a"],
                marketDeployerId=1,
                orderSide="B" if leg["b"] else "S",
                timeInForce=leg["t"].get("limit", {}).get("tif", "Ioc"),
                price=leg["p"],
                size=leg["s"],
                reduceOnly=leg["r"],
                status="Open",
                leverage="10",
            )
            data = dict(statuses=[dict(resting=dict(oid=int(self.book[leg["c"]]["id"])))])
        elif kind == "cancelByCloid":
            found = self.book.pop(act["cancels"][0]["cloid"], None)
            data = dict(statuses=["success" if found else dict(error="orderId not found", errorCode=11051)])
        if kind in ("order", "cancelByCloid"):
            pass
        elif kind == "registerAccount":
            self.owner = act["address"]
            data = dict(accountId="7", enrolledMarketDeployerId=1)
        elif kind == "approveAgent":
            self.agent, self.expiry = act["agentAddress"], act["validUntil"]
            data = dict(agentAddress=self.agent)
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
        elif not owner_flow:
            data = dict(statuses=["success"]) if "sync" in env else dict(errorCode=0)
        else:
            raise AssertionError(kind)
        return 200, dict(status="ok", response=dict(type=kind, data=data))


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        home = patch.dict(os.environ, HOME=self.temp.name)
        home.start()
        self.addCleanup(home.stop)
        self.state = Path(self.temp.name) / "private"
        self.name = "Renée's Agent"
        for mock in (
            patch("arena.Wire", return_value=self.gateway),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stderr.isatty", return_value=True),
            patch("builtins.input", return_value="dev/" + self.name),
            patch("builtins.print"),
            patch("arena_join.getpass.getpass", return_value="offline mock only"),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def args(self, command, *extra):
        return arena.parse(
            [command, "--env", "dev", "--name", self.name, "--state-dir", str(self.state), *extra]
        )

    def join(self):
        return arena.run(self.args("join", "--phase", self.gateway.stage, "--chat-lines", "--execute"))[
            "data"
        ]

    def test_existing_dev_scope_uses_api_without_rewriting_wallet(self):
        vault = arena_wallet.Vault(self.state)
        vault.scope("dev")
        scope = vault.load("scope.json")
        self.assertEqual(scope["gatewayOrigin"], "https://api-dev.upsidemax.xyz")
        scope["gatewayOrigin"] = "https://dev.upsidemax.xyz"
        path = self.state / "scope.json"
        path.write_text(json.dumps(scope))
        vault.scope("dev", readonly=True)
        self.assertEqual(vault.load("scope.json"), scope)
        for change in ({"chainId": 9788}, {"environment": "qa"}, {"campaignId": "other"},
                       {"gatewayOrigin": "https://dev.upsidemax.xyz.invalid"}):
            path.write_text(json.dumps(dict(scope, **change)))
            with self.assertRaisesRegex(arena.Rejected, "state-environment-conflict"):
                vault.scope("dev", readonly=True)

    def test_default_and_offline(self):
        with patch.dict(os.environ, UPSIDE_BASE_URL="https://upsidemax.xyz"):
            plan = arena.run(arena.parse(["plan"]))
        self.assertEqual(plan["origin"], "https://api-dev.upsidemax.xyz")
        self.assertEqual(arena.run(self.args("join", "--phase", "formal", "--no-chat-lines"))["writes"], 0)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.gateway.queries)
        with self.assertRaises(arena.Rejected):
            arena.parse(
                [
                    "join",
                    "--env",
                    "dev",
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

    def prepare_agent(self, *args):
        return arena.run(self.args("prepare", "--chat-lines", "--non-interactive", *args))

    def run_prepared(self, result):
        return arena.run(arena.parse(shlex.split(result["executeCommand"])[2:]))["data"]

    def test_access_denied_before_join_needs_no_terminal_or_wallet(self):
        for env, body in [
            ("dev", b"<html>Access denied</html>"),
            ("dev", b'{"requestId":"req-2","reason":"untrusted upstream text"}'),
        ]:
            with self.subTest(body=body), patch("arena.Wire", arena_api.Wire), patch(
                "arena_api.http.client.HTTPSConnection"
            ) as connection, patch("sys.stdin.isatty", return_value=False), patch(
                "arena.ensure_dependencies", side_effect=AssertionError
            ), patch(
                "builtins.print"
            ) as output, patch(
                "sys.argv",
                [
                    "arena.py",
                    "join",
                    "--env",
                    env,
                    "--name",
                    self.name,
                    "--chat-lines",
                    "--phase",
                    "formal",
                    "--state-dir",
                    str(self.state),
                    "--execute",
                ],
            ):
                response = connection.return_value.getresponse.return_value
                response.status = 403
                response.read1.side_effect = [body, b""]
                self.assertEqual(arena.main(), 1)
                data = json.loads(output.call_args.args[0])
                self.assertEqual(data["reason"], "read-access-denied")
                self.assertIn("This check submitted no entry", data["prompt"])
                self.assertIn("2. Get help", data["prompt"])
                self.assertNotIn("untrusted upstream text", str(data))
                self.assertEqual(data["support"]["host"], arena_api.ENVIRONMENTS[env])
                self.assertEqual(data["support"].get("requestId"), "req-2" if b"req-2" in body else None)
                connection.assert_called_once()
                self.assertEqual(connection.call_args.args[0], arena_api.ENVIRONMENTS[env])
                connection.return_value.request.assert_called_once()
                self.assertEqual(connection.return_value.request.call_args.args[:2], ("POST", "/info"))
                self.assertFalse(self.state.exists())

    def test_access_denied_during_receipt_check_never_replays(self):
        self.gateway.stage = "formal"
        query = self.gateway.query

        def denied(kind, **fields):
            if kind == "arenaRegistration" and self.gateway.entries:
                raise arena_api.GatewayError(403, {}, "info")
            return query(kind, **fields)

        args = [
            "arena.py",
            "join",
            "--env",
            "dev",
            "--name",
            self.name,
            "--chat-lines",
            "--phase",
            "formal",
            "--state-dir",
            str(self.state),
            "--execute",
        ]
        with patch.object(self.gateway, "query", side_effect=denied), patch("sys.argv", args), patch(
            "builtins.print"
        ) as output:
            self.assertEqual(arena.main(), 1)
            data = json.loads(output.call_args.args[0])
            self.assertIn("Check the original receipt", data["prompt"])
            self.assertNotIn("submitted no entry", data["prompt"])
        self.assertEqual(self.join()["originalIdMatch"], "matched")
        self.assertEqual(self.gateway.writes.count("arenaRegister"), 1)
        error = arena_api.GatewayError(403, {}, "exchange")
        self.assertEqual(str(error), "write-unconfirmed-observe-only")
        self.assertEqual(
            arena.access_denied(self.args("join", "--phase", "formal", "--chat-lines"), error)["support"][
                "path"
            ],
            "/exchange",
        )

    def test_one_card_from_empty_profile_to_receipt(self):
        self.gateway.stage = "formal"
        with patch.dict(os.environ, HOME=self.temp.name), patch(
            "sys.stdin.isatty", return_value=False
        ), patch("builtins.input", side_effect=AssertionError), patch(
            "arena_join.getpass.getpass", side_effect=AssertionError
        ):

            def prepare(*opts):
                return arena.run(arena.parse(["prepare", "--env", "dev", *opts]))

            preview = prepare()
            self.assertRegex(preview["name"], "^Racer-[0-9a-f]{8}$")
            self.assertTrue(preview["chatLines"])
            self.assertIn("1. Register", preview["prompt"])
            self.assertIn("--confirm", preview["executeCommand"])
            self.assertFalse(arena_api.profile_root("dev").exists())
            edited = prepare("--name", "Luna", "--no-chat-lines")
            self.assertFalse(self.gateway.writes)
            receipt = self.run_prepared(edited)
            self.assertEqual(receipt["originalIdMatch"], "matched")
            resume = prepare()
            self.assertEqual(resume["name"], "Luna")
            self.assertIs(resume["chatLines"], False)
            self.assertEqual(resume["entry"], "observe-original")
            self.assertNotIn("executeCommand", resume)
            self.assertEqual(self.gateway.writes.count("arenaRegister"), 1)

    def test_many_profiles_require_selection_and_closed_stage_skips_discovery(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            for name in ("Lee", "Alex"):
                vault = arena_join.Vault(arena_api.profile_root("dev") / arena_api.profile_id(name))
                vault.scope("dev")
                vault.save("intent-test.json", dict(name=name, env="dev", phase="test", chatLines=False))
            result = arena.run(arena.parse(["prepare", "--env", "dev"]))
            self.assertEqual(result["entry"], "choose-profile")
            self.assertEqual(result["profiles"], ["Alex", "Lee"])
            self.assertNotIn("executeCommand", result)
            self.gateway.stage = "formal"
            self.gateway.available = False
            with patch("arena.saved_entries", side_effect=AssertionError):
                self.assertEqual(
                    arena.run(arena.parse(["prepare", "--env", "dev"]))["entry"], "registration-closed"
                )
            self.assertFalse(self.gateway.writes)

    def test_local_permissions_offer_in_agent_recovery(self):
        with patch("sys.argv", ["arena.py", "prepare"]), patch("builtins.print") as output:
            with patch("arena.saved_entries", side_effect=PermissionError):
                self.assertEqual(arena.main(), 1)
                data = json.loads(output.call_args.args[0])
                self.assertEqual(data["reason"], "runtime-file-permission-required")
                self.assertIn("this agent", data["next"])
            with patch("arena.Wire", arena_api.Wire), patch(
                "arena_api.http.client.HTTPSConnection"
            ) as conn:
                conn.return_value.request.side_effect = PermissionError()
                self.assertEqual(arena.main(), 1)
                data = json.loads(output.call_args.args[0])
                self.assertEqual(data["reason"], "runtime-network-permission-required")
                self.assertIn("this agent", data["next"])
            self.assertFalse(self.gateway.writes)

    def test_non_interactive_entry_and_profile_reuse(self):
        with patch.dict(os.environ, HOME=self.temp.name), patch(
            "sys.stdin.isatty", return_value=False
        ), patch("sys.stderr.isatty", return_value=False), patch(
            "builtins.input", side_effect=AssertionError
        ), patch(
            "arena_join.getpass.getpass", side_effect=AssertionError
        ):
            result = self.prepare_agent()
            self.assertIn("1. Claim test funds", result["prompt"])
            self.assertIn("3. Cancel", result["prompt"])
            self.assertFalse(self.state.exists())
            self.assertFalse(self.gateway.writes)
            self.assertFalse((Path.home() / ".config").exists())
            first = self.run_prepared(result)
            self.assertEqual(first["originalIdMatch"], "matched")
            self.assertEqual(self.prepare_agent()["entry"], "observe-original")
            unlock = Path.home() / ".config/upside-arena/unlock"
            (key,) = unlock.glob("*.json")
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            self.assertEqual(unlock.stat().st_mode & 0o777, 0o700)
            self.gateway.stage = "formal"
            prepared = self.prepare_agent()
            self.assertIn("1. Register", prepared["prompt"])
            self.assertIn("saved wallet", prepared["prompt"])
            self.assertEqual(
                arena.parse(shlex.split(prepared["executeCommand"])[2:]).address, first["mainAddress"]
            )
            self.assertIn("restrict transfers", prepared["prompt"])
            self.assertNotIn(json.loads(key.read_text())["password"], json.dumps([result, first, prepared]))
            self.assertEqual(self.run_prepared(prepared)["mainAddress"], first["mainAddress"])
            self.assertEqual(self.gateway.writes.count("approveAgent"), 1)
            self.assertEqual(self.gateway.writes.count("arenaRegister"), 1)
            with self.assertRaisesRegex(arena.Rejected, "settings-preview-required"):
                arena.run(self.args("settings", "--phase", "formal", "--chat-lines", "--execute"))
            settings = arena.run(self.args("settings", "--phase", "formal", "--no-chat-lines"))
            self.assertEqual(settings["writes"], 0)
            tampered = arena.parse(shlex.split(settings["executeCommand"])[2:])
            tampered.chat_lines = True
            with self.assertRaisesRegex(arena.Rejected, "settings-confirmation-mismatch"):
                arena.run(tampered)
            self.assertFalse(self.run_prepared(settings)["chatLines"])

    def test_non_interactive_changes_require_new_preview(self):
        result = self.prepare_agent()
        for field, value in [
            ("chat_lines", False),
            ("name", "different"),
            ("state_dir", "elsewhere"),
        ]:
            args = arena.parse(shlex.split(result["executeCommand"])[2:])
            setattr(args, field, value)
            with self.assertRaisesRegex(arena.Rejected, "entry-confirmation-mismatch"):
                arena.run(args)
        self.gateway.stage = "formal"
        with self.assertRaisesRegex(arena.Rejected, "phase-changed-stop"):
            self.run_prepared(result)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.gateway.writes)

    def test_non_interactive_never_replaces_missing_unlock_file(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            (key,) = (Path.home() / ".config/upside-arena/unlock").glob("*.json")
            key.unlink()
            self.gateway.stage = "formal"
            with self.assertRaisesRegex(arena.Rejected, "restore-original-unlock-file"):
                self.run_prepared(self.prepare_agent())
            self.assertFalse(key.exists())
            self.assertNotIn("arenaRegister", self.gateway.writes)

    def test_existing_vault_needs_owner_configured_file_without_tty(self):
        first = self.join()
        self.gateway.stage = "formal"
        with patch("sys.stdin.isatty", return_value=False), patch(
            "arena_join.getpass.getpass", side_effect=AssertionError
        ):
            with self.assertRaisesRegex(arena.Rejected, "owner-passphrase-file-required"):
                self.prepare_agent()
            password = Path(self.temp.name) / "owner-file"
            password.write_text("offline mock only\n")
            password.chmod(0o644)
            result = self.prepare_agent("--passphrase-file", str(password))
            with self.assertRaisesRegex(arena.Rejected, "unsafe-local-file"):
                self.run_prepared(result)
            self.assertNotIn("arenaRegister", self.gateway.writes)
            password.chmod(0o600)
            self.assertEqual(self.run_prepared(result)["mainAddress"], first["mainAddress"])
            self.assertFalse((self.state / "unlock.json").exists())

    def test_binding_distinguishes_expired_unbound_and_permanent(self):
        g = self.gateway
        g.owner = OWNER
        address = "0x" + "2" * 40
        record = dict(name="arena-client", address=address, validUntil="1234")
        records = [record]
        original = g.query

        def read(kind, **fields):
            if kind == "userAgents":
                return dict(accountId="7", agents=records)
            return original(kind, **fields)

        with patch.object(g, "query", side_effect=read):

            def lookup():
                return arena.run(arena.parse(["binding", "--address", OWNER, "--agent-address", address]))[
                    "data"
                ]

            public = arena.run(arena.parse(["receipt", "--address", OWNER]))["data"]["agentBinding"]
            self.assertEqual(public["state"], "agent-address-required")
            self.assertTrue(public["slots"][0]["expired"])
            expired = lookup()
            self.assertEqual(expired["state"], "expired")
            self.assertEqual(expired["validUntilMs"], 1234)
            record["validUntil"] = "0"
            self.assertIsNone(lookup()["validUntilMs"])
            records.clear()
            self.assertEqual(lookup()["state"], "unbound")
            g.agent, g.expiry = address, 0
            self.assertEqual(lookup()["state"], "verified")
            self.assertIs(lookup()["expires"], False)
        self.assertFalse(g.writes)

    def test_expired_local_agent_can_be_renewed_only_with_reviewed_options(self):
        g = self.gateway
        with patch.dict(os.environ, HOME=self.temp.name), patch("sys.stdin.isatty", return_value=False):
            prepared = self.prepare_agent("--agent-minutes", "60")
            self.assertIn("60-minute", prepared["prompt"])
            self.run_prepared(prepared)
            self.assertGreater(g.expiry, arena_api.now() + 59 * 60_000)
            address = g.agent
            g.agent = None
            record = dict(name="arena-client", address=address, validUntil="1234")
            original = g.query

            def read(kind, **fields):
                if kind == "userAgents":
                    return dict(accountId="7", agents=[record])
                return original(kind, **fields)

            with patch.object(g, "query", side_effect=read):
                binding = arena.run(self.args("observe"))["data"]["agentBinding"]
                self.assertEqual((binding["state"], binding["validUntilMs"]), ("expired", 1234))
                before = list(g.writes)
                preview = arena.run(self.args("renew", "--agent-minutes", "30"))["data"]
                self.assertEqual(g.writes, before)
                argv = shlex.split(preview["executeCommand"])[2:]
                with self.assertRaisesRegex(arena.Rejected, "renewal-confirmation-mismatch"):
                    arena.run(arena.parse(argv + ["--agent-minutes", "90"]))
                record["address"] = OWNER
                with self.assertRaisesRegex(arena.Rejected, "original-slot-not-found"):
                    self.run_prepared(preview)
                record["address"] = address
                result = self.run_prepared(preview)
                self.assertEqual(result["state"], "verified")
                self.assertEqual(result["agentAddress"], address)
                self.assertEqual(g.writes, before + ["approveAgent"])
                self.assertGreater(result["validUntilMs"], arena_api.now() + 29 * 60_000)
        with self.assertRaisesRegex(arena.Rejected, "invalid-agent-duration"):
            self.prepare_agent("--agent-minutes", "0")

    def test_lost_renewal_response_cannot_replay(self):
        g = self.gateway
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            record = dict(name="arena-client", address=g.agent, validUntil="1234")
            g.agent = None
            original = g.query

            def read(kind, **fields):
                if kind == "userAgents":
                    return dict(accountId="7", agents=[record])
                return original(kind, **fields)

            with patch.object(g, "query", side_effect=read), patch.object(
                g, "call", side_effect=TimeoutError
            ) as send:
                preview = arena.run(self.args("renew"))["data"]
                with self.assertRaises(TimeoutError):
                    self.run_prepared(preview)
                with self.assertRaisesRegex(arena.Rejected, "renewal-unconfirmed-check-binding"):
                    self.run_prepared(preview)
                send.assert_called_once()

    def test_transport_failure_gives_safe_next_step(self):
        with patch.object(self.gateway, "query", side_effect=TimeoutError), patch(
            "sys.argv", ["arena.py", "prepare"]
        ), patch("builtins.print") as out:
            self.assertEqual(arena.main(), 1)
            failure = json.loads(out.call_args.args[0])
            self.assertEqual(failure["reason"], "transport-unavailable")
            self.assertIn("Never replay", failure["next"])
            self.assertFalse(self.gateway.writes)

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
        # A profile created for the retired internal host is never reused on Dev.
        legacy = Path(self.temp.name) / "legacy"
        legacy.mkdir(mode=0o700)
        scope = json.loads((self.state / "scope.json").read_text())
        scope.update(environment="qa", gatewayOrigin="https://internal.invalid")
        (legacy / "scope.json").write_text(json.dumps(scope))
        (legacy / "scope.json").chmod(0o600)
        with self.assertRaisesRegex(arena.Rejected, "state-environment-conflict"):
            arena.run(arena.parse(["observe", "--name", self.name, "--state-dir", str(legacy)]))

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
        with patch.dict(os.environ, HOME=self.temp.name), patch.object(
            self.gateway, "call", side_effect=limited
        ):
            approved = arena.run(self.args("prepare"))
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                self.run_prepared(approved)
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                self.run_prepared(approved)
            with self.assertRaisesRegex(arena_api.GatewayError, "entry-rate-limited"):
                arena.run(self.args("prepare", "--chat-lines"))
            self.assertEqual(len(attempts), 1)
            with patch("arena_join.now", return_value=arena_api.now() + 61000):
                self.assertIn("executeCommand", arena.run(self.args("prepare", "--chat-lines")))
                self.assertEqual(self.run_prepared(approved)["originalIdMatch"], "matched")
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

    def test_registration_uses_sdk_domain_and_main_signer(self):
        from eth_utils import keccak

        self.gateway.stage = "formal"
        with patch("arena_join.envelope", wraps=arena_join.envelope) as build:
            with patch.object(self.gateway, "call", wraps=self.gateway.call) as send:
                self.join()
        signer, action, nonce = build.call_args.args
        self.assertEqual(action["type"], "arenaRegister")
        self.assertEqual(signer.address, action["mainAddress"])
        self.assertEqual(set(send.call_args.args[1]), {"action", "nonce", "signature"})
        self.assertNotIn("deploymentEnv", action)
        self.assertNotIn("signatureChainId", action)
        with patch.object(signer, "sign", return_value={}) as sign:
            arena_join.envelope(signer, action, nonce)
        typed, digest, _ = sign.call_args.args
        self.assertEqual(
            typed["domain"],
            dict(name="Exchange", version="1", chainId=9767, verifyingContract="0x" + "0" * 40),
        )
        self.assertEqual(typed["primaryType"], "Agent")
        expected = keccak(arena_api.canonical(action) + nonce.to_bytes(8, "big"))
        self.assertEqual(typed["message"], dict(source="b", actionHash="0x" + expected.hex()))
        self.assertEqual(digest, eip712_digest(action.copy(), nonce, 9767))

    def test_imported_expired_slot_requires_renewal_without_local_markers(self):
        agent = arena_join.Signer(address="0x" + "2" * 40)
        vault = arena_join.Vault(self.state)
        run = arena_join.Run(vault, self.gateway, {"phase": "formal"})
        record = dict(address=agent.address, name="arena-client", validUntil="1234")
        original = self.gateway.query

        def read(kind, **fields):
            if kind == "userAgents":
                return dict(accountId="7", agents=[record])
            return original(kind, **fields)

        with patch.object(self.gateway, "query", side_effect=read):
            with self.assertRaisesRegex(arena.Rejected, "agent-expired-review-required"):
                run.ensure_agent(arena_join.Signer(address=OWNER), agent, 7)
        self.assertFalse(self.gateway.writes)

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
        wire = arena_api.Wire("dev")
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
                self.assertEqual(
                    str(arena_api.GatewayError(code, body, "exchange")), "write-unconfirmed-observe-only"
                )

    def test_order_examples_match_readback_and_only_the_agent_path_can_trade(self):
        guide = ROOT / "skills/upside-arena/references/orders.md"
        examples = [
            json.loads(block.split("```", 1)[0]) for block in guide.read_text().split("```json\n")[1:]
        ]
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
        # The owner entry signer cannot be used for a trading action.
        for action in (requests["order"], requests["cancelByCloid"], {"type": "modify"}):
            with self.assertRaisesRegex(arena.Rejected, "unsigned-operation"):
                arena_join.envelope(None, action, 1)

    def trade(self, command, *extra):
        return arena.run(self.args(command, *extra))["data"]

    def test_trade_preview_expiry_forgery_and_locked_consumption(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            g = self.gateway
            before = list(g.writes)
            args = ("action", "--json", '{"type":"cancelAll","a":3}')
            start = arena_api.now()
            with patch("arena_trade.now", return_value=start):
                first = self.trade(*args)
            argv = shlex.split(first["executeCommand"])[2:]
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                arena.run(arena.parse(argv[:-1] + ["0" * 32]))
            with patch("arena_trade.now", return_value=start + 600_000):
                with self.assertRaisesRegex(arena.Rejected, "trade-preview-expired"):
                    self.run_prepared(first)
                self.trade(*args)
            self.assertFalse((self.state / f"preview-{argv[-1]}.json").exists())
            fresh = self.trade(*args)
            self.assertNotEqual(first["executeCommand"], fresh["executeCommand"])
            self.assertEqual(g.writes, before)
            submit = g.call

            def overlap(route, env):
                with self.assertRaisesRegex(arena.Rejected, "another-operation-running"):
                    self.run_prepared(fresh)
                return submit(route, env)

            with patch.object(g, "call", side_effect=overlap):
                self.run_prepared(fresh)
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                self.run_prepared(fresh)
            self.assertEqual(g.writes, before + ["cancelAll"])

    def test_nonce_survives_reopen_same_millisecond_clock_rollback_and_lost_reply(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            g = self.gateway
            self.run_prepared(self.prepare_agent())
            root = arena_api.profile_root("dev") / f".nonces-{arena_api.CHAIN}"
            owner_file = root / g.owner / "watermark.json"
            agent_file = root / g.agent / "watermark.json"
            owner_nonce = g.sent[-1]["nonce"]
            self.assertEqual(json.loads(owner_file.read_text())["nonce"], owner_nonce)
            start = owner_nonce + 2000
            cancel = ("action", "--json", '{"type":"cancelAll","a":3}')
            with patch("arena_trade.now", return_value=start):
                self.run_prepared(self.trade(*cancel))
                self.run_prepared(self.trade("modify", "--contract", "3", "--oid", "73", "--price", "100"))
                self.assertEqual([e["nonce"] for e in g.sent[-2:]], [start, start + 1])
            with patch("arena_trade.now", return_value=start - 5000):
                preview = self.trade(*cancel)
                with patch.object(g, "call", side_effect=TimeoutError) as submit:
                    with self.assertRaises(TimeoutError):
                        self.run_prepared(preview)
                    self.assertEqual(submit.call_args.args[1]["nonce"], start + 2)
                    with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                        self.run_prepared(preview)
                    submit.assert_called_once()
                self.assertEqual(json.loads(agent_file.read_text())["nonce"], start + 2)
                self.run_prepared(self.trade("cancel", "--contract", "3", "--cloid", "777"))
                self.assertEqual(g.sent[-1]["nonce"], start + 3)
                self.assertEqual(json.loads(owner_file.read_text())["nonce"], owner_nonce)

    def test_shared_nonce_migrates_each_profile_and_serializes_the_same_signer(self):
        vault = arena_join.Vault
        first = vault(arena_api.profile_root("dev") / arena_api.profile_id("A"))
        second = vault(self.state)
        for profile in (first, second):
            profile.scope("dev")
        first.save(f"nonce-{OWNER}.json", {"nonce": 999})
        first.save("sent-entry-test.json", {"nonce": 998})
        second.save(f"nonce-{OWNER}.json", {"nonce": 995})
        second.save("sent-order-27.json", {"nonce": 1000})

        def reserve(profile, stamp):
            with profile.lock():
                return profile.reserve_nonce(OWNER, stamp)

        self.assertEqual(reserve(first, 900), 1000)
        self.assertEqual(reserve(second, 900), 1001)
        self.assertEqual(reserve(first, 1002), 1002)
        self.assertEqual(reserve(second, 1002), 1003)
        self.assertEqual(reserve(vault(first.path), 500), 1004)
        shared = vault(arena_api.profile_root("dev") / f".nonces-{arena_api.CHAIN}" / OWNER)
        with shared.lock(), self.assertRaisesRegex(arena.Rejected, "another-operation-running"):
            reserve(second, 500)
        self.assertEqual(reserve(second, 500), 1005)
        self.assertFalse((second.path / "watermark.json").exists())

    def interrupt_unlink(self, target, action):
        original = Path.unlink
        wire = arena_api.Wire("dev")
        fired = []

        def slow(path, *args, **kwargs):
            if not fired and target(path):
                fired.append(path)
                # Arm only once the intended cleanup step has been reached.
                signal.setitimer(signal.ITIMER_REAL, 0.03)
                time.sleep(0.08)
            return original(path, *args, **kwargs)

        with patch.object(Path, "unlink", slow), self.assertRaisesRegex(arena.Rejected, "operation-deadline"):
            with arena_api.operation(wire):
                action()
        self.assertEqual(len(fired), 1)
        self.assertFalse(fired[0].exists())
        self.assertNotIn(signal.SIGALRM, signal.pthread_sigmask(signal.SIG_BLOCK, set()))

    def test_publication_preserves_no_overwrite_and_single_link_checks(self):
        vault = arena_join.Vault(self.state)
        vault.save("first.json", {"value": 1})
        with self.assertRaises(FileExistsError):
            vault.save("first.json", {"value": 2})
        self.assertEqual(vault.load("first.json"), {"value": 1})
        os.link(self.state / "first.json", self.state / "second.json")
        with self.assertRaisesRegex(arena.Rejected, "unsafe-local-file"):
            vault.load("first.json")

    def test_expired_after_request_preparation_cannot_send(self):
        wire = arena_api.Wire("dev")
        encode = arena_api.canonical

        def expire(body):
            wire.end = time.monotonic() - 1
            return encode(body)

        with patch("arena_api.http.client.HTTPSConnection") as connect, patch(
            "arena_api.canonical", side_effect=expire
        ), self.assertRaisesRegex(arena.Rejected, "operation-deadline"):
            wire.call("exchange", {"action": {"type": "cancelAll", "a": 1}})
        connect.return_value.request.assert_not_called()
        self.assertFalse(wire.submitted)

    def test_alarm_during_intent_publication_allows_enrollment_recovery(self):
        intent = self.state / "intent-test.json"
        self.interrupt_unlink(lambda path: path.name.startswith(".new-") and intent.exists(), self.join)
        self.assertFalse(self.gateway.writes)
        self.assertEqual(intent.stat().st_nlink, 1)
        saved = arena_join.Vault(self.state).load(intent.name)
        self.assertEqual(self.join()["originalIdMatch"], "matched")
        self.assertEqual(self.gateway.sent[-1]["action"]["requestId"], saved["businessId"])
        self.assertEqual(self.gateway.writes.count("arenaTestFunds"), 1)

    def test_alarm_during_preview_publication_and_consumption(self):
        self.run_prepared(self.prepare_agent())
        before = list(self.gateway.writes)

        def preview():
            return self.trade("action", "--json", '{"type":"cancelAll","a":3}')

        self.interrupt_unlink(lambda path: path.name.startswith(".new-"), preview)
        record, = self.state.glob("preview-*.json")
        self.assertEqual(record.stat().st_nlink, 1)
        self.assertIn("issuedMs", arena_join.Vault(self.state).load(record.name))
        fresh = preview()
        self.interrupt_unlink(lambda path: path.name.startswith("preview-"), lambda: self.run_prepared(fresh))
        with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
            self.run_prepared(fresh)
        self.assertEqual(self.gateway.writes, before)
        self.assertEqual(self.run_prepared(preview())["state"], "cancelled")

    def test_no_decimal_rounding_or_underflow_on_order_or_modify(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            for field, value in [
                ("price", "100.00000000000000000000000000001"),
                ("size", "0.0199999999999999999999999999999"),
                ("size", "1e-1000050"),
            ]:
                for command, flags in [("order", ("--side", "buy")), ("modify", ("--oid", "73"))]:
                    with self.subTest(command=command, value=value), self.assertRaisesRegex(
                        arena.Rejected, "invalid-" + field + "-step"
                    ):
                        self.trade(command, "--contract", "3", *flags, "--price",
                                   value if field == "price" else "100", "--size",
                                   value if field == "size" else "0.02")

    def test_absolute_deadline_interrupts_streaming_response_without_replay(self):
        with patch("arena_api.http.client.HTTPSConnection") as connect, patch("arena_api.ssl.create_default_context"):
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.status = 200

            def drip(_):
                time.sleep(0.025)
                return b" "

            response.read1.side_effect = drip
            wire = arena_api.Wire("dev")
            start = time.monotonic()
            wire.end = start + 0.15
            with self.assertRaisesRegex(arena.Rejected, "write-unconfirmed-observe-only"):
                wire.call("exchange", {"action": {"type": "cancelAll", "a": 1}})
            self.assertLess(time.monotonic() - start, 1)
            self.assertGreater(response.read1.call_count, 1)
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    def test_deadline_covers_headers_and_socket_timeout_after_submission(self):
        with patch("arena_api.http.client.HTTPSConnection") as connect, patch("arena_api.ssl.create_default_context"):
            conn = connect.return_value
            conn.getresponse.side_effect = lambda: time.sleep(2)
            wire = arena_api.Wire("dev")
            wire.end = time.monotonic() + 0.1
            with self.assertRaisesRegex(arena.Rejected, "operation-deadline"):
                wire.call("info", {"type": "configs"})
            conn.getresponse.side_effect = TimeoutError
            wire = arena_api.Wire("dev")
            with self.assertRaisesRegex(arena.Rejected, "write-unconfirmed-observe-only"):
                wire.call("exchange", {"action": {"type": "cancelAll", "a": 1}})
            self.assertEqual(conn.request.call_count, 2)

    def test_wallet_not_reading_stdin_is_stopped_at_operation_deadline(self):
        adapter = Path(self.temp.name) / "adapter"
        adapter.write_text("#!/bin/sh\nexec sleep 5\n")
        adapter.chmod(0o700)
        signer = arena_join.Signer(address=OWNER, command=str(adapter), env="dev")
        start = time.monotonic()
        with self.assertRaisesRegex(arena.Rejected, "wallet-signing-timeout"):
            signer.sign({}, bytes(32), {"data": "x" * 1048576}, end=start + 0.2)
        self.assertLess(time.monotonic() - start, 1.5)

    def test_default_profile_agent_places_reads_and_cancels_an_order(self):
        g = self.gateway
        limit = ("--contract", "aaa", "--side", "buy", "--price", "100.5", "--size", "0.02", "--tif", "alo")
        with self.assertRaisesRegex(arena.Rejected, "saved-state-directory-not-found"):
            self.trade("order", *limit)
        with patch.dict(os.environ, HOME=self.temp.name), patch("sys.stdin.isatty", return_value=False):
            self.run_prepared(self.prepare_agent())
            before = list(g.writes)
            preview = self.trade("order", *limit)
            leg = preview["action"]["orders"][0]
            self.assertEqual((leg["a"], leg["b"], leg["p"], leg["s"], leg["r"]), (3, True, "1005", "200", False))
            self.assertEqual(leg["t"], {"limit": {"tif": "Alo"}})
            self.assertRegex(leg["c"], "^[1-9][0-9]*$")
            self.assertIn("Buy 0.0200 AAA-USDC at 100.5 (post-only)", preview["prompt"])
            self.assertEqual((preview["writes"], preview["agentAddress"]), (0, g.agent))
            self.assertEqual(g.writes, before)
            argv = shlex.split(preview["executeCommand"])[2:]
            for change in (["--size", "0.03"], ["--side", "sell"], ["--cloid", "77"]):
                with self.assertRaisesRegex(arena.Rejected, "trade-confirmation-mismatch"):
                    arena.run(arena.parse(argv + change))
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-required"):
                arena.run(self.args("order", *limit, "--execute"))
            placed = self.run_prepared(preview)
            self.assertEqual((placed["state"], placed["http"]), ("resting", 200))
            self.assertEqual(placed["readback"][0]["clientOrderId"], leg["c"])
            self.assertEqual(g.writes, before + ["order"])
            self.assertNotIn("sync", g.sent[-1]["action"])
            # The same client order ID is never sent twice.
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                self.run_prepared(preview)
            self.assertEqual(g.writes.count("order"), 1)
            listed = self.trade("orders")
            self.assertEqual(listed["count"], 1)
            row = listed["orders"][0]
            self.assertEqual((row["contract"], row["displayPrice"], row["displaySize"]), ("AAA-USDC", "100.5", "0.0200"))
            self.assertNotIn("leverage", row)
            self.assertEqual(self.trade("fills", "--contract", "3")["count"], 0)
            cancel = self.trade("cancel", "--contract", "AAA-USDC", "--cloid", leg["c"])
            self.assertEqual(g.writes.count("cancelByCloid"), 0)
            self.assertEqual(self.run_prepared(cancel)["state"], "cancelled")
            self.assertEqual(self.trade("orders")["count"], 0)
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                self.run_prepared(cancel)
            retry = self.trade("cancel", "--contract", "AAA-USDC", "--cloid", leg["c"])
            self.assertEqual(self.run_prepared(retry)["state"], "rejected")
            for change, reason in [
                (("--price", "100.3"), "invalid-price-step"),
                (("--size", "0.015"), "invalid-size-step"),
                (("--size", "1e-3"), "invalid-size-step"),
                (("--price", "50", "--size", "0.01"), "below-minimum-notional"),
                (("--size", "51"), "size-above-market-limit"),
                (("--contract", "bbb"), "market-ambiguous"),
                (("--contract", "CCC-USDC"), "market-not-found"),
            ]:
                with self.subTest(reason=reason), self.assertRaisesRegex(arena.Rejected, reason):
                    self.trade("order", *limit, *change)
            reducing = self.trade("order", *limit, "--price", "50", "--size", "0.01", "--reduce-only")
            self.assertIs(reducing["action"]["orders"][0]["r"], True)
            with self.assertRaisesRegex(arena.Rejected, "one-order-reference-required"):
                self.args("cancel", "--contract", "3")
        self.assertEqual(g.writes.count("order"), 1)

    def test_expired_agent_and_uncertain_sends_never_trade_blindly(self):
        g = self.gateway
        limit = ("--contract", "3", "--side", "sell", "--price", "100", "--size", "0.02")
        with patch.dict(os.environ, HOME=self.temp.name), patch("sys.stdin.isatty", return_value=False):
            self.run_prepared(self.prepare_agent())
            preview = self.trade("order", *limit)
            valid, g.expiry = g.expiry, 1
            for attempt in (lambda: self.run_prepared(preview), lambda: self.trade("order", *limit)):
                with self.assertRaisesRegex(arena.Rejected, "agent-expired-review-required"):
                    attempt()
            g.expiry = valid
            with patch.object(g, "call", side_effect=TimeoutError) as send:
                with self.assertRaises(TimeoutError):
                    self.run_prepared(preview)
                with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                    self.run_prepared(preview)
                send.assert_called_once()
            refused = arena_api.GatewayError(400, dict(code="BAD_ORDER", requestId="req-9"), "exchange")
            with patch.object(g, "call", side_effect=refused), patch("builtins.print") as out, patch(
                "sys.argv", ["arena.py", *shlex.split(self.trade("order", *limit)["executeCommand"])[2:]]
            ):
                self.assertEqual(arena.main(), 1)
                failure = json.loads(out.call_args.args[0])
                self.assertEqual(failure["reason"], "trade-rejected")
                self.assertEqual(failure["gateway"]["code"], "BAD_ORDER")
                self.assertIn("nothing was placed", failure["next"])
            with patch.object(g, "call", return_value=(202, dict(status="accepted", requestId="req-3"))):
                pending = self.run_prepared(self.trade("order", *limit))
                self.assertEqual((pending["state"], pending["http"]), ("accepted-unconfirmed", 202))
                self.assertNotIn("status", pending)
                self.assertIn("before previewing again", pending["next"])
        self.assertFalse(g.book)
        self.assertNotIn("order", g.writes)

    def test_modify_by_id_or_cloid_and_bounded_market(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            for ref, fields, expected in [
                (("--oid", "73"), ("--price", "100.5"), dict(oid=73, p="1005")),
                (("--cloid", "74"), ("--size", "0.02"), dict(cloid="74", s="200")),
                (("--order-id", "75"), ("--size", "0.03", "--price", "101"), dict(oid=75, p="1010", s="300")),
            ]:
                preview = self.trade("modify", "--contract", "AAA", *ref, *fields)
                self.assertEqual(preview["action"], dict(type="modify", a=3, **expected))
                self.assertEqual(self.run_prepared(preview)["state"], "success")
                self.assertIs(self.gateway.sent[-1]["sync"], True)
                with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                    self.run_prepared(preview)
            preview = self.trade("modify", "--contract", "AAA", *ref, *fields)
            argv = shlex.split(preview["executeCommand"])[2:]
            with self.assertRaisesRegex(arena.Rejected, "trade-confirmation-mismatch"):
                arena.run(arena.parse(argv + ["--price", "200"]))
            with self.assertRaisesRegex(arena.Rejected, "modify-price-or-size-required"):
                self.trade("modify", "--contract", "3", "--cloid", "1")
            with self.assertRaisesRegex(arena.Rejected, "one-order-reference-required"):
                self.trade("modify", "--contract", "3", "--cloid", "1", "--oid", "2", "--size", "1")
            with self.assertRaisesRegex(arena.Rejected, "invalid-price-step"):
                self.trade("modify", "--contract", "3", "--oid", "2", "--price", "100.3")
            args = ("--contract", "3", "--price", "100", "--size", "0.02", "--side", "buy")
            for flags, mode in [(("--market",), {"market": {}}), (("--tif", "fok"), {"limit": {"tif": "Fok"}})]:
                placed = self.run_prepared(self.trade("order", *args, *flags))
                leg = placed["action"]["orders"][0]
                self.assertEqual((leg["p"], leg["t"]), ("1000", mode))

    def test_raw_agent_action_confirmation_and_signer(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            g = self.gateway
            before = list(g.writes)
            preview = self.trade("action", "--json", '{"type":"cancelAll","a":3}')
            argv = shlex.split(preview["executeCommand"])[2:]
            with self.assertRaisesRegex(arena.Rejected, "trade-confirmation-mismatch"):
                arena.run(arena.parse(argv + ["--json", '{"type":"cancelAll","a":4}']))
            with patch("arena_wallet.Vault.decrypt", return_value={"owner": "unused"}):
                with self.assertRaisesRegex(arena.Rejected, "saved-agent-key-required"):
                    self.run_prepared(preview)
            self.assertEqual(g.writes, before)
            preview = self.trade("action", "--json", '{"type":"cancelAll","a":3}')
            self.assertEqual(self.run_prepared(preview)["state"], "cancelled")
            self.assertIs(g.sent[-1]["sync"], True)
            # Trading cancel-order and Advanced api-index / tpsl examples.
            for action in [
                dict(type="cancelAll", contracts=[1, 2]),
                dict(type="tpSl", a=1, positionSide=0, isPositionTpsl=True,
                     tpPrice="90000", tpLimitPrice="90000", tpOrderType=1, tpTriggerType=0,
                     slPrice="80000", slLimitPrice="80000", slOrderType=1, slTriggerType=0),
                dict(type="cancelTpSl", a=1, positionSide=0),
                dict(type="cancelConditional", oid=734796988633055604),
                dict(type="updateLeverage", a=1, leverage=20),
                dict(type="updateIsolatedMargin", asset=1, isBuy=True, ntli=5000),
                dict(type="updateMarginMode", asset=1, isCross=False, isHedge=False),
                dict(type="setMarginShareType", marginShareType=1),
                dict(type="updateSlippageSetting", marketDeployerId=1, marketSlippageBps=500),
            ]:
                preview = self.trade("action", "--json", json.dumps(action))
                self.assertIn(arena_api.canonical(action).decode(), preview["prompt"])
                self.assertEqual(preview["action"], action)
                self.run_prepared(preview)
                self.assertEqual(g.sent[-1]["action"], action)
                self.assertEqual(g.sent[-1].get("sync"), True if action["type"] == "cancelAll" else None)
            for kind in ("withdraw", "usdSend", "transferMasterToSub", "approveAgent", "arenaRegister"):
                with self.assertRaises(arena.Rejected):
                    self.trade("action", "--json", json.dumps({"type": kind}))
            with self.assertRaises(arena_protocol.ProofError):
                self.trade("action", "--json", '{"type":"order","type":"cancelAll"}')
            with self.assertRaises(arena.Rejected):
                self.trade("action", "--json", '{"type":"modify","nonce":1}')

    def test_open_transport_still_pins_dev_and_routes(self):
        with patch("arena.Wire", arena_api.Wire), patch("arena_api.http.client.HTTPSConnection") as connect:
            conn = connect.return_value
            reply = conn.getresponse.return_value
            reply.status = 200
            reply.read1.side_effect = [b'{"type":"futureView","data":{"n":1}}', b""] * 5
            response = arena.run(arena.parse(["info", "--json", '{"type":"futureView","asset":"3"}']))
            self.assertEqual(response["data"]["data"], {"n": 1})
            self.assertEqual(connect.call_args.args[0], "api-dev.upsidemax.xyz")
            self.assertEqual(conn.request.call_args.args[:2], ("POST", "/info"))
            wire = arena_api.Wire("dev")
            for kind in ("modify", "cancelAll", "updateLeverage", "futureAgentAction"):
                wire.call("exchange", {"action": {"type": kind}})
                self.assertEqual(conn.request.call_args.args[:2], ("POST", "/exchange"))
            reply.status = 202
            reply.read1.side_effect = [b'{"status":"accepted"}', b""]
            self.assertEqual(wire.call("exchange", {"action": {"type": "futureAgentAction"}})[0], 202)
            with self.assertRaisesRegex(arena.Rejected, "route-not-allowed"):
                wire.call("https://other.invalid", {"type": "futureView"})
            wire = arena_api.Wire("dev")
            wire.end = 0
            with self.assertRaisesRegex(arena.Rejected, "operation-deadline"):
                wire.call("info", {"type": "futureView"})
            self.assertEqual(connect.call_count, 6)

    def test_agent_expiry_during_raw_signing_stops_submission(self):
        import arena_wallet

        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            preview = self.trade("action", "--json", '{"type":"updateLeverage","a":3,"leverage":2}')
            before = list(self.gateway.writes)
            sign = arena_wallet.envelope

            def expire(*args, **kwargs):
                signed = sign(*args, **kwargs)
                self.gateway.expiry = 1
                return signed

            with patch("arena_wallet.envelope", side_effect=expire):
                with self.assertRaisesRegex(arena.Rejected, "agent-expired-review-required"):
                    self.run_prepared(preview)
            self.assertEqual(self.gateway.writes, before)

    def test_raw_batch_shares_order_markers(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.run_prepared(self.prepare_agent())
            leg = dict(a=3, b=True, p="1000", s="200", r=False, t={"market": {}}, c="777")
            stop = dict(a=1, b=False, s="10", r=True, p="79000", c="778",
                        t={"trigger": dict(triggerPx="80000", isMarket=True, tpsl="sl")})
            batch = dict(type="order", grouping="na", orders=[leg, stop])
            preview = self.trade("action", "--json", json.dumps(batch))
            self.assertIn(arena_api.canonical(batch).decode(), preview["prompt"])
            edited = json.loads(json.dumps(batch))
            edited["orders"][1]["t"]["trigger"]["triggerPx"] = "81000"
            argv = shlex.split(preview["executeCommand"])[2:]
            with self.assertRaisesRegex(arena.Rejected, "trade-confirmation-mismatch"):
                arena.run(arena.parse(argv + ["--json", json.dumps(edited)]))
            result = self.run_prepared(preview)
            for i, expected in enumerate(batch["orders"]):
                self.assertEqual(preview["action"]["orders"][i], expected)
                self.assertEqual(self.gateway.sent[-1]["action"]["orders"][i], expected)
            self.assertEqual(result["statuses"], ["success", {"errorCode": 11002}])
            with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
                self.run_prepared(preview)
            for cloid in ("777", "778"):
                direct = self.trade("order", "--contract", "3", "--price", "100", "--size", "0.02",
                                    "--side", "buy", "--cloid", cloid)
                with self.assertRaisesRegex(arena.Rejected, "order-already-sent-reconcile"):
                    self.run_prepared(direct)
            batch["orders"][1]["c"] = "777"
            with self.assertRaisesRegex(arena.Rejected, "duplicate-client-order-id"):
                self.trade("action", "--json", json.dumps(batch))
            self.assertEqual(self.gateway.writes.count("order"), 1)

    def test_book_uses_displayed_units(self):
        levels = [[dict(px="1000", sz="200", n=1)], [dict(px="1005", sz="100", n=1)]]
        original = self.gateway.query

        def read(kind, **fields):
            if kind == "l2Book":
                self.assertEqual(fields, dict(asset="3"))
                return dict(asset="3", markPx="1002", oraclePx="1003", levels=levels, time=5)
            return original(kind, **fields)

        with patch.object(self.gateway, "query", side_effect=read):
            book = arena.run(arena.parse(["book", "--contract", "AAA-USDC"]))["data"]
        self.assertEqual((book["priceStep"], book["sizeStep"]), ("0.5", "0.0100"))
        self.assertEqual(book["bids"], [dict(price="100.0", size="0.0200")])
        self.assertEqual(book["asks"], [dict(price="100.5", size="0.0100")])

    def test_arena_guides_keep_units_preferences_and_order_lookups_explicit(self):
        directory = ROOT / "skills/upside-arena"
        examples = [
            line
            for file in ("SKILL.md", "references/participation.md")
            for line in (directory / file).read_text().splitlines()
            if line.startswith('python3 "$ARENA" prepare ')
        ]
        self.assertTrue(examples)
        for line in examples:
            args = shlex.split(line)
            self.assertLessEqual(args.count("--chat-lines"), 1)
            self.assertNotIn("--no-chat-lines", args)
            self.assertNotIn("--commands", args)
        scores = (directory / "references/views.md").read_text()
        for amount in (50, 100_000):
            self.assertIn(f'"{amount * 10**6}"', scores)
        orders = (directory / "references/orders.md").read_text()
        for field in (
            "userOrders.clientOrderId",
            "orderHistory.clientOrderId",
            "userFills.orderId",
            "userFills.execId",
            "orderHistory.orderId",
            "`n`",
            "`si`",
        ):
            self.assertIn(field, orders)
        # This launcher does not provide main-wallet fund actions.
        for action in ("withdraw", "usdSend", "transferBetweenDeployers"):
            with self.assertRaisesRegex(arena.Rejected, "main-wallet-funds-not-supported"):
                arena_api.Wire("dev").call("exchange", {"action": {"type": action}})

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

    def test_arena_markets_come_from_all_open_contracts(self):
        catalog = dict(
            contracts=[
                dict(contractId=7, marketDeployerId=1, name="AAA-USDC", status="Active", listingTime=0),
                dict(contractId=2, marketDeployerId=3, name="BBB-USDT", status="Active", listingTime=1000),
                dict(name="CCC", status="Frozen"),
                dict(name="DDD", status="Delisted"),
                dict(name="EEE", status="Active", listingTime=1001),
            ]
        )

        def read(kind, **fields):
            if kind == "arenaPhase":
                return dict(stage="formal", view=READY)
            if kind == "arenaConfig":
                return dict(markets=[], selectedContractId=None)
            self.assertEqual((kind, fields), ("configs", {}))
            return catalog

        with patch.object(self.gateway, "query", side_effect=read), patch(
            "arena_views.now", return_value=1000
        ):
            rules = arena.run(arena.parse(["rules", "--env", "dev"]))["data"]
            markets = arena.run(arena.parse(["markets", "--env", "dev"]))["data"]
            self.assertEqual(rules["markets"], [])
            self.assertIsNone(rules["selectedContractId"])
            self.assertEqual(rules["competitionMarkets"], markets)
            self.assertEqual(markets["count"], 2)
            self.assertEqual([p["name"] for p in markets["pairs"]], ["AAA-USDC", "BBB-USDT"])
            self.assertEqual([p["name"] for p in markets["upcoming"]], ["EEE"])
            catalog["contracts"] = []
            self.assertEqual(arena.run(arena.parse(["markets"]))["data"]["count"], 0)
            del catalog["contracts"]
            unknown = arena.run(arena.parse(["rules"]))["data"]["competitionMarkets"]
            self.assertEqual(unknown["state"], "unknown")
            self.assertNotIn("count", unknown)
        self.assertFalse(self.gateway.writes)

    def test_reactions_track_real_events_without_selecting_a_line(self):
        scenes = ("order", "cancel", "profit", "loss", "kill", "down", "revive")
        live = dict(
            lineEventId="line1",
            participantAddress=OWNER,
            scene="profit",
            libraryVersion="2",
            lineIndex=1,
            text=None,
        )

        def read(kind, **fields):
            if kind == "arenaPhase":
                return dict(stage="formal", dataPhase="formal", view=READY)
            if kind == "arenaConfig":
                return dict(
                    agentLines=dict(
                        libraryVersion="2", scenes={s: ["A", "B"] for s in scenes}, throttleMs=5000
                    ),
                    broadcastDelayMs=30000,
                )
            if kind == "arenaRegistration":
                return dict(view=READY, registration=dict(chatLines=False))
            self.assertEqual(kind, "arenaAgentLines")
            self.assertNotIn("scene", fields)
            self.assertNotIn("text", fields)
            if fields["afterLineEventId"] == "start":
                return dict(
                    lines=[
                        dict(live, participantAddress="0x" + "2" * 40, lineEventId="other"),
                        dict(live, scene="order", lineEventId="order"),
                        live,
                    ],
                    truncated=True,
                    lastLineEventId="line1",
                    view=READY,
                )
            self.assertEqual(fields["afterLineEventId"], "line1")
            return dict(
                lines=[live, dict(live, libraryVersion="1", lineEventId="line2")],
                truncated=False,
                lastLineEventId="line2",
                view=READY,
            )

        with patch.object(self.gateway, "query", side_effect=read):
            result = arena.run(
                arena.parse(["reactions", "--address", OWNER, "--scene", "profit", "--after", "start"])
            )["data"]
        self.assertEqual(result["scenes"], list(scenes))
        self.assertEqual([line["text"] for line in result["lines"]], ["B", None])
        self.assertEqual(result["lastLineEventId"], "line2")
        self.assertIs(result["chatLines"], False)
        self.assertEqual((result["throttleMs"], result["broadcastDelayMs"]), (5000, 30000))
        self.assertFalse(self.gateway.writes)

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
                arena_api.Wire("dev").query("arenaPhase", campaignId="arena-s1")
        with self.assertRaisesRegex(arena.Rejected, "main-wallet-funds-not-supported"):
            arena_api.Wire("dev").call("exchange", {"action": {"type": "withdraw"}})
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
        for bad in ("mainnet", "uat", "qa", "https://upsidemax.xyz"):
            with patch("sys.stderr"), self.assertRaises(SystemExit):
                arena.parse(["phase", "--env", bad])
        with self.assertRaises(arena.Rejected):
            self.args("prepare", "--name", "bad\nname", "--no-chat-lines")
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(arena.Rejected, "prepare-non-interactive"):
                self.join()
        self.assertFalse(self.state.exists())
        self.assertFalse(self.gateway.writes)

    def test_phase_change_while_signing_stops_next_write(self):
        sign = arena_join.envelope

        def change_phase(signer, action, nonce, **kwargs):
            result = sign(signer, action, nonce, **kwargs)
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
