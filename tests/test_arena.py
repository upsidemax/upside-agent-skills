"""No network, user wallets, or real gateway writes."""

import io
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
import arena_protocol
import arena_wallet
from eip712 import eip712_digest
from eth_keys import keys

READY = {"dataState": "ready", "revision": "1"}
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
    """Offline page registration and agent-only trades."""

    stage = "test"
    owner = OWNER
    agent = keys.PrivateKey(bytes([17]) * 32).public_key.to_address()
    expiry = 0
    available = True

    def __init__(self):
        self.registration = dict(
            participantAddress=OWNER, state="registered", fundingState="confirmed", hpInitState="applied"
        )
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
                stageVersion="1",
                dataPhase=self.stage,
                rulesReady=True,
                registration={"open": self.available},
                view=READY,
            )
        if kind == "arenaConfig":
            return dict(q, rulesState="ready", view=READY)
        if kind == "arenaRegistration":
            return dict(q, registration=self.registration, view=READY)
        if kind == "addressByAccount":
            return dict(q, type=kind, address=self.owner)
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
        return q

    def call(self, route, env):
        assert route == "exchange"
        act = env["action"]
        kind = act["type"]
        # Check every local signature against the repo's independent implementation.
        sig = env["signature"]
        key = keys.Signature(vrs=(sig["v"] - 27, int(sig["r"], 16), int(sig["s"], 16)))
        digest = eip712_digest(act.copy(), env["nonce"], 9767)
        assert key.recover_public_key_from_msg_hash(digest).to_address() == self.agent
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
        else:
            data = dict(statuses=["success"]) if "sync" in env else dict(errorCode=0)
        return 200, dict(status="ok", response=dict(type=kind, data=data))


class ArenaTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.temp = tempfile.TemporaryDirectory(dir=Path(tempfile.gettempdir()).resolve())
        self.addCleanup(self.temp.cleanup)
        home = patch.dict(os.environ, HOME=self.temp.name)
        home.start()
        self.addCleanup(home.stop)
        self.state = Path(self.temp.name) / "private"
        self.name = "Renée's Agent"
        self.source = Path(self.temp.name) / "agent.env"
        self.password = Path(self.temp.name) / "pass"
        self.source.write_text("ARENA_AGENT_KEY=0x" + "11" * 32 + "\n")
        self.password.write_text("offline mock only")
        for file in (self.source, self.password):
            file.chmod(0o600)
        mock = patch("arena.Wire", return_value=self.gateway)
        mock.start()
        self.addCleanup(mock.stop)

    def args(self, command, *extra):
        return arena.parse(
            [command, "--env", "dev", "--name", self.name, "--state-dir", str(self.state), *extra]
        )

    def import_agent(self):
        return arena.run(self.args("import-agent", "--env-file", str(self.source),
                                   "--passphrase-file", str(self.password)))["data"]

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

    def run_prepared(self, result):
        return arena.run(arena.parse(shlex.split(result["executeCommand"])[2:]))["data"]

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
        for kind in arena_api.OWNER_ACTIONS:
            with self.assertRaises(arena.Rejected):
                arena_wallet.envelope(None, {"type": kind}, 1)

    def trade(self, command, *extra):
        if command in arena.TRADE_WRITES:
            extra += ("--passphrase-file", str(self.password))
        return arena.run(self.args(command, *extra))["data"]

    def test_trade_preview_expiry_forgery_and_locked_consumption(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.import_agent()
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
            self.import_agent()
            root = arena_api.profile_root("dev") / f".nonces-{arena_api.CHAIN}"
            owner_file = root / g.owner / "watermark.json"
            agent_file = root / g.agent / "watermark.json"
            self.assertFalse(owner_file.exists())
            start = arena_api.now()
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
                self.assertFalse(owner_file.exists())

    def test_shared_nonce_migrates_each_profile_and_serializes_the_same_signer(self):
        vault = arena_wallet.Vault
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
        vault = arena_wallet.Vault(self.state)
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

    def test_alarm_during_preview_publication_and_consumption(self):
        self.import_agent()
        before = list(self.gateway.writes)

        def preview():
            return self.trade("action", "--json", '{"type":"cancelAll","a":3}')

        self.interrupt_unlink(lambda path: path.name.startswith(".new-"), preview)
        record, = self.state.glob("preview-*.json")
        self.assertEqual(record.stat().st_nlink, 1)
        self.assertIn("issuedMs", arena_wallet.Vault(self.state).load(record.name))
        fresh = preview()
        self.interrupt_unlink(lambda path: path.name.startswith("preview-"), lambda: self.run_prepared(fresh))
        with self.assertRaisesRegex(arena.Rejected, "trade-preview-missing-or-used"):
            self.run_prepared(fresh)
        self.assertEqual(self.gateway.writes, before)
        self.assertEqual(self.run_prepared(preview())["state"], "cancelled")

    def test_no_decimal_rounding_or_underflow_on_order_or_modify(self):
        with patch.dict(os.environ, HOME=self.temp.name):
            self.import_agent()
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
        signer = arena_wallet.Signer(address=OWNER, command=str(adapter), env="dev")
        start = time.monotonic()
        with self.assertRaisesRegex(arena.Rejected, "wallet-signing-timeout"):
            signer.sign({}, bytes(32), {"type": "order", "data": "x" * 1048576}, end=start + 0.2)
        self.assertLess(time.monotonic() - start, 1.5)

    def test_default_profile_agent_places_reads_and_cancels_an_order(self):
        g = self.gateway
        limit = ("--contract", "aaa", "--side", "buy", "--price", "100.5", "--size", "0.02", "--tif", "alo")
        with self.assertRaisesRegex(arena.Rejected, "saved-state-directory-not-found"):
            self.trade("order", *limit)
        with patch.dict(os.environ, HOME=self.temp.name), patch("sys.stdin.isatty", return_value=False):
            self.import_agent()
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
            self.import_agent()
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
            self.import_agent()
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
            self.import_agent()
            g = self.gateway
            before = list(g.writes)
            preview = self.trade("action", "--json", '{"type":"cancelAll","a":3}')
            argv = shlex.split(preview["executeCommand"])[2:]
            with self.assertRaisesRegex(arena.Rejected, "trade-confirmation-mismatch"):
                arena.run(arena.parse(argv + ["--json", '{"type":"cancelAll","a":4}']))
            with patch("arena_wallet.Vault.decrypt", return_value=None):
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
            self.import_agent()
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
            self.import_agent()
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
                self.import_agent()
        self.assertFalse(self.state.exists())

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
            self.args("orders", "--name", "bad\nname")
        self.assertFalse(self.gateway.writes)

    def test_import_uses_verified_owner_and_only_encrypts_agent(self):
        self.gateway.stage = "formal"
        result = self.import_agent()
        self.assertEqual(result["owner"], OWNER)
        self.assertEqual(result["agent"], self.gateway.agent)
        self.assertFalse(self.gateway.writes)
        vault = arena_wallet.Vault(self.state)
        self.assertEqual(vault.decrypt("offline mock only"), "11" * 32)
        self.assertNotIn("11" * 32, json.dumps([result, vault.load("vault.json")]))
        self.source.unlink()
        with patch.object(arena_wallet.Vault, "decrypt", side_effect=AssertionError):
            self.assertEqual(arena.run(self.args("receipt"))["data"]["user"], OWNER)
            self.assertEqual(arena.run(self.args("binding"))["data"]["state"], "verified")
        self.run_prepared(self.trade("action", "--json", '{"type":"cancelAll","a":3}'))
        self.assertEqual(self.gateway.writes, ["cancelAll"])

    def test_private_files_and_no_inherited_or_owner_keys(self):
        for key in ("ARENA_AGENT_KEY", "ARENA_OWNER_KEY"):
            with patch.dict(os.environ, {key: "unused"}), self.assertRaises(arena.Rejected):
                self.import_agent()
        for file in (self.source, self.password):
            file.chmod(0o644)
            with self.assertRaisesRegex(arena.Rejected, "unsafe-local-file"):
                self.import_agent()
            file.chmod(0o600)
        text = self.source.read_text()
        for invalid, reason in [
            (text + "ARENA_OWNER_KEY=secret", "owner-key-not-supported"),
            (text + text, "invalid-agent-file"), (text + "foo=bar", "invalid-agent-file"),
            ("ARENA_AGENT_KEY=$(echo bad)", "invalid-agent-file"),
            ("ARENA_AGENT_KEY=0x" + "00" * 32, "invalid-agent-key"),
        ]:
            self.source.write_text(invalid)
            with self.assertRaisesRegex(arena.Rejected, reason):
                self.import_agent()
        self.assertFalse(self.state.exists())

    def test_import_requires_valid_agent_and_matching_owner(self):
        g = self.gateway
        with patch.object(g, "agent", None), self.assertRaisesRegex(arena.Rejected, "agent-unbound"):
            self.import_agent()
        with patch.object(g, "expiry", 1), self.assertRaisesRegex(arena.Rejected, "agent-expired"):
            self.import_agent()
        query = g.query

        def mismatch(kind, **fields):
            row = query(kind, **fields)
            if kind == "addressByAccount":
                row["accountId"] = "8"
            return row

        with patch.object(g, "query", side_effect=mismatch), self.assertRaisesRegex(arena.Rejected, "owner-lookup"):
            self.import_agent()
        self.assertFalse(self.state.exists())

    def test_incomplete_page_registration_never_writes(self):
        row = self.gateway.registration
        for registration in (None, dict(row, state="pending"), dict(row, fundingState="pending"),
                             dict(row, hpInitState="pending")):
            self.gateway.registration = registration
            with patch("sys.argv", ["arena.py", "import-agent", "--env-file", str(self.source),
                                    "--passphrase-file", str(self.password)]), patch("builtins.print") as out:
                self.assertEqual(arena.main(), 1)
                self.assertIn(arena.PAGE, json.loads(out.call_args.args[0])["next"])
                self.assertNotIn("11" * 32, out.call_args.args[0])
        self.assertFalse(self.gateway.writes)
        self.assertFalse(arena_api.profile_root("dev").exists())

    def test_legacy_profile_never_unlocked_or_replaced(self):
        vault = arena_wallet.Vault(self.state)
        vault.save("vault.json", {"version": 1, "ciphertext": "old"})
        with patch("sys.argv", ["arena.py", "orders", "--name", self.name, "--state-dir", str(self.state)]), patch("builtins.print") as out:
            self.assertEqual(arena.main(), 1)
            self.assertIn("Back up", json.loads(out.call_args.args[0])["next"])
        with self.assertRaisesRegex(arena.Rejected, "legacy-profile"):
            self.import_agent()
        self.assertEqual(vault.load("vault.json")["ciphertext"], "old")
        self.assertFalse(self.gateway.queries)

    def test_adapter_import_saves_only_public_data(self):
        arena.run(self.args("import-agent", "--agent-address", self.gateway.agent))
        vault = arena_wallet.Vault(self.state)
        self.assertNotIn("ciphertext", vault.load("vault.json"))
        with self.assertRaisesRegex(arena.Rejected, "profile-already-exists"):
            self.import_agent()

    def test_import_argument_guidance_never_echoes_input(self):
        marker = "DO_NOT_ECHO"
        for args, reason in (
            (["--name", marker], "agent-key-file-required"),
            (["--env-file"], "invalid-import-arguments"),
            (["--env-file", marker, "--agent-address", marker], "invalid-import-arguments"),
            (["--env-file", marker, "--private-key", marker], "invalid-import-arguments"),
            (["--agent-address", marker], "invalid_address"),
        ):
            with self.subTest(args=args), patch("sys.argv", ["arena.py", "import-agent", *args]), \
                    patch("sys.stderr", new_callable=io.StringIO) as err, \
                    patch("sys.stdout", new_callable=io.StringIO) as out:
                if reason == "invalid_address":
                    self.assertEqual(arena.main(), 1)
                else:
                    with self.assertRaises(SystemExit) as stopped:
                        arena.main()
                    self.assertEqual(stopped.exception.code, 2)
                text = err.getvalue() + out.getvalue()
                self.assertNotIn(marker, text)
                error = json.loads(text)
                self.assertEqual(error["reason"], reason)
                for phrase in (arena.PAGE, "Register and authorize", "0600", "--env-file",
                               "chat", "command line", "--agent-address", "--wallet-command"):
                    self.assertIn(phrase, error["next"])
        with patch("sys.stdout", new_callable=io.StringIO) as out, self.assertRaises(SystemExit) as stopped:
            arena.parse(["import-agent", "--help"])
        self.assertEqual(stopped.exception.code, 0)
        self.assertIn(arena.PAGE, out.getvalue())
        self.assertFalse(self.gateway.queries)

    def test_unregistered_or_agent_address_points_to_connected_wallet(self):
        for command in ("binding", "orders", "fills"):
            for address in ("0x" + "2" * 40, self.gateway.agent):
                with self.subTest(command=command), patch("sys.argv", ["arena.py", command, "--address", address]), \
                        patch("sys.stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(arena.main(), 1)
                    self.assertNotIn(address, out.getvalue())
                    error = json.loads(out.getvalue())
                    self.assertEqual(error["reason"], "not-user-main")
                    self.assertIn("not registered on Upside", error["next"])
                    self.assertIn("main account", error["next"])
                    self.assertIn("wallet address connected", error["next"])
                    self.assertIn(arena.PAGE, error["next"])
        self.assertFalse(self.gateway.writes)

    def test_removed_commands_and_secret_arguments(self):
        for cmd in ("prepare", "join", "settings", "observe", "renew"):
            with patch("sys.stderr"), self.assertRaises(SystemExit):
                arena.parse([cmd])
        with patch("sys.stderr") as stderr, self.assertRaises(SystemExit):
            arena.parse(["import-agent", "--env-file", "file", "--private-key", "secret-value"])
        self.assertNotIn("secret-value", str(stderr.write.call_args_list))

    def test_import_checks_files_before_reads_and_rechecks_after_receipt(self):
        with self.assertRaisesRegex(arena.Rejected, "invalid-passphrase-file"):
            arena.run(self.args("import-agent", "--env-file", str(self.source),
                                "--passphrase-file", str(self.source)))
        self.assertFalse(self.gateway.queries)
        query = self.gateway.query

        def expire(kind, **fields):
            row = query(kind, **fields)
            if kind == "arenaRegistration":
                self.gateway.expiry = 1
            return row

        with patch.object(self.gateway, "query", side_effect=expire), self.assertRaisesRegex(arena.Rejected, "agent-expired"):
            self.import_agent()
        self.assertFalse(self.state.exists())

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

    def test_non_trading_actions_stop_before_preview_signing_and_transport(self):
        self.import_agent()
        blocked = arena_api.FUNDS_ACTIONS | arena_api.OWNER_ACTIONS | {
            "PrOtOcOl_Transfer", "newVaultOp", "lpClaim", "burnTokens", "agentRenewal",
            "adminLock", "requestSend", "bridgeIn", "topUpDeposit", "arenaPhaseTransition",
        }
        self.assert_blocked_actions([{"type": kind} for kind in sorted(blocked)])
        self.run_prepared(self.trade("action", "--json", '{"type":"futureAgentAction"}'))

    def assert_blocked_actions(self, actions):
        local = arena_wallet.Signer("11" * 32)
        adapter = arena_wallet.Signer(address=self.gateway.agent, command="/unused", env="dev")
        with patch("arena_wallet.subprocess.Popen") as spawn, patch.object(
            keys.PrivateKey, "sign_msg_hash"
        ) as sign, patch("arena_api.http.client.HTTPSConnection") as connect:
            for action in actions:
                with self.subTest(action=action):
                    with self.assertRaises(arena.Rejected):
                        self.trade("action", "--json", json.dumps(action))
                    for signer in (local, adapter):
                        with self.assertRaises(arena.Rejected):
                            arena_wallet.envelope(signer, action, 1)
                        with self.assertRaises(arena.Rejected):
                            signer.sign({}, bytes(32), action)
                    with self.assertRaises(arena.Rejected):
                        arena_api.Wire("dev").call("exchange", {"action": action})
            sign.assert_not_called()
            spawn.assert_not_called()
            connect.assert_not_called()
        self.assertFalse(self.gateway.writes)
        self.assertFalse(list(self.state.glob("preview-*")))

    def test_nested_actions_and_disguised_exits_never_sign_or_send(self):
        self.import_agent()
        bad = {"type": "protocolTransfer"}
        good = {"type": "updateLeverage"}
        self.assert_blocked_actions([
            dict(type="batch", actions=[good, bad]),
            dict(type="batch", actions={"type": "approveAgent"}),
            dict(type="batch", payload=[{"child": [{"action": [bad]}]}]),
            dict(type="batch", payload=[{"child": [{"anything": bad}]}]),
            dict(type="batch", actions=[{"payload": good}]),
            dict(type="batch", actions=[dict(type="cancelAll", extra=True)]),
            dict(type="cancelAll", actions=[bad]),
            dict(type="cancelAll", actions=[good]),
            dict(type="cancelAll", contracts=[1, good]),
            dict(type="cancel", cancels=[dict(a=3, o=1, extra=0)]),
            dict(type="cancelByCloid", cancels=[dict(a=3, cloid={"action": good})]),
            dict(type="cancelConditional", oid=3, extra=1),
            dict(type="cancelTpSl", a=3, positionSide=0, orders=[]),
            dict(type="order", orders=[dict(r=True), dict(r=True, actions=[good])]),
            dict(type="order", orders=[dict(r=True, t={"limit": {"tif": good}})]),
            dict(type="order", orders=[dict(r=True)], extra=1),
            dict(type="order", orders=[dict(r=False, metadata={"other": bad})]),
        ])
        arena_api.check_agent_action(dict(type="batch", actions=[good, {"type": "futureTrade"}]))

    def test_normal_reduce_only_multi_leg_exit(self):
        self.import_agent()
        leg = dict(a=3, b=True, p="1000", s="200", r=True, t={"limit": {"tif": "Gtc"}}, c="777")
        stop = dict(leg, c="778", t={"trigger": dict(triggerPx="900", isMarket=True,
                                                     tpsl="sl", triggerPriceType=0)})
        batch = dict(type="order", grouping="na", orders=[leg, stop])
        with patch.object(self.gateway, "registration", None):
            self.run_prepared(self.trade("action", "--json", json.dumps(batch)))
        self.assertEqual(self.gateway.sent[-1]["action"], batch)

    def test_action_words_use_boundaries_and_keep_explicit_funds_denied(self):
        for kind in ("cancelPosition", "cancelPendingOrders", "cancelPostOnly", "setCommissionRate",
                     "blockTrade", "amendOrder", "resendOrder", "preapproveOrder", "subarenaOrder"):
            arena_api.check_agent_action({"type": kind})
        self.import_agent()
        self.assert_blocked_actions([{"type": kind} for kind in (
            "addLP", "MMClaim", "new_lp_order", "set-MM-limit", "adminLock", "sendOrder",
            "approveOrder", "arenaOrder", "revoke_agent", "usd_send", "multi_sig", "UNLOCK_COLLATERAL",
            "protocoltransfer", "xwithdrawal", "xDepositOrder", "vaultRedeem", "lock_into_share_group",
        )])

    def test_non_ascii_action_and_key_denied_after_nfkc(self):
        self.import_agent()
        self.assert_blocked_actions([
            {"type": "protocolTr\u0430nsfer"},
            {"type": "batch", "data": [{"type": "\u0430pproveAgent"}]},
            {"type": "futureTrade", "config": {"p\u0430ssword": "hidden"}},
            {"type": "\uff50rotocolTransfer"},
        ])
        arena_api.check_agent_action({"type": "futureTrade", "memo": "caf\u00e9"})

    def test_sensitive_nested_fields_never_reach_output(self):
        self.import_agent()
        for field in ("PRIVATE_key", "mnemonic", "password", "passPhrase", "walletSecret", "seedPhrase"):
            raw = json.dumps({"type": "cancelAll", "nested": [{"child": {field: "DO_NOT_PRINT"}}]})
            for cmd in (["action", "--name", self.name, "--state-dir", str(self.state)], ["info"]):
                with patch("sys.argv", ["arena.py", *cmd, "--json", raw]), patch("builtins.print") as out:
                    self.assertEqual(arena.main(), 1)
                    self.assertEqual(json.loads(out.call_args.args[0])["reason"], "sensitive-field-not-allowed")
                    self.assertNotIn("DO_NOT_PRINT", str(out.call_args_list))
        self.assertFalse(self.gateway.writes)

    def test_import_rechecks_each_stage_key_field_after_receipt(self):
        g = self.gateway
        query = g.query
        for field, value in (("stage", "formal"), ("stageVersion", "2"), ("dataPhase", "formal")):
            receipt_read = False

            def switched(kind, **fields):
                nonlocal receipt_read
                row = query(kind, **fields)
                if kind == "arenaRegistration":
                    receipt_read = True
                if kind == "arenaPhase" and receipt_read:
                    row[field] = value
                return row

            with self.subTest(field=field), patch.object(g, "query", side_effect=switched):
                with self.assertRaisesRegex(arena.Rejected, "phase-changed"):
                    self.import_agent()
                self.assertTrue(receipt_read)
                self.assertFalse(self.state.exists())

    def test_receipt_revision_is_independent_of_stage_version(self):
        g = self.gateway
        query = g.query

        def independent(kind, **fields):
            row = query(kind, **fields)
            if kind == "arenaRegistration":
                row["view"] = dict(READY, revision="99")
            return row

        with patch.object(g, "query", side_effect=independent):
            self.assertEqual(self.import_agent()["state"], "imported")
        self.assertFalse(g.writes)

    def test_display_revisions_can_advance_during_import_preview_and_order(self):
        g = self.gateway
        g.stage = "formal"
        query = g.query
        revision = 2

        def advancing(kind, **fields):
            nonlocal revision
            row = query(kind, **fields)
            if kind == "arenaPhase":
                revision += 1
                row.update(stageVersion="2", view=dict(READY, revision=str(revision), snapshotId="phase-2"))
            if kind == "arenaRegistration":
                row["view"] = dict(READY, revision="31")
            return row

        with patch.object(g, "query", side_effect=advancing):
            self.assertEqual(self.import_agent()["state"], "imported")
            preview = self.trade("order", "--contract", "3", "--price", "100", "--size", "0.02", "--side", "buy")
            self.assertEqual((preview["stageVersion"], preview["writes"]), ("2", 0))
            self.assertFalse(g.writes)
            self.assertEqual(self.run_prepared(preview)["state"], "resting")
            self.assertEqual(g.writes, ["order"])

    def test_phase_change_and_revocation_invalidate_execution(self):
        self.import_agent()
        g = self.gateway
        args = ("action", "--json", '{"type":"updateLeverage","a":1,"leverage":3}')
        preview = self.trade(*args)
        g.stage = "formal"
        with self.assertRaisesRegex(arena.Rejected, "phase-changed"):
            self.run_prepared(preview)
        preview = self.trade(*args)
        with patch.object(g, "agent", None), self.assertRaisesRegex(arena.Rejected, "agent-unbound"):
            self.run_prepared(preview)
        self.assertFalse(g.writes)

    def test_current_eligibility_and_safe_exits(self):
        self.import_agent()
        g = self.gateway
        g.stage = "formal"
        g.available = False
        order = ("order", "--contract", "3", "--price", "100", "--size", "0.02", "--side", "buy")
        with patch.object(g, "registration", None):
            for args in (order, ("action", "--json", '{"type":"updateLeverage"}'),
                         ("action", "--json", '{"type":"order","orders":[{"r":true},{"r":false}]}')):
                with self.assertRaisesRegex(arena.Rejected, "complete-registration-on-page"):
                    self.run_prepared(self.trade(*args))
            self.assertFalse(g.writes)
            self.run_prepared(self.trade("action", "--json", '{"type":"cancelAll"}'))
            self.run_prepared(self.trade("cancel", "--contract", "3", "--oid", "33"))
            self.run_prepared(self.trade(*order, "--reduce-only"))
            self.trade("orders")
            self.assertEqual(g.writes, ["cancelAll", "cancel", "order"])
        self.run_prepared(self.trade(*order))
        self.assertEqual(g.writes.count("order"), 2)

    def test_adapter_phase_switch_stops_send_and_filters_environment(self):
        self.import_agent()
        args = self.args("action", "--json", '{"type":"cancelAll"}', "--wallet-command", "/unused")
        preview = arena.run(args)["data"]

        def switch(signer, typed, digest, action, **kwargs):
            self.assertEqual(signer.command, "/unused")
            self.gateway.stage = "formal"
            return {}

        with patch.object(arena_wallet.Signer, "sign", switch), self.assertRaisesRegex(arena.Rejected, "phase-changed"):
            self.run_prepared(preview)
        self.assertFalse(self.gateway.writes)
        adapter = arena_wallet.Signer(address=self.gateway.agent, command="/unused", env="dev")
        with patch.dict(os.environ, OTHER_SECRET="unused"), patch(
            "arena_wallet.subprocess.Popen", side_effect=OSError
        ) as spawn, self.assertRaises(OSError):
            adapter.sign({}, bytes(32), {"type": "cancelAll"})
        self.assertLessEqual(set(spawn.call_args.kwargs["env"]), {"PATH", "HOME", "LANG"})

    def test_private_file_races_and_symlink_parent(self):
        folder = self.source.parent
        link = folder / "alias"
        link.symlink_to(folder, target_is_directory=True)
        with self.assertRaises(arena.Rejected):
            arena_wallet.private_read(link / self.source.name)
        real_open = os.open
        for mutation in ("mode", "link", "fifo", "replace"):
            path = folder / mutation
            path.write_text("mock")
            path.chmod(0o600)

            def swap(name, flags, *args, **kwargs):
                if name == path.name:
                    self.assertTrue(flags & os.O_NONBLOCK and flags & os.O_NOFOLLOW)
                    if mutation == "mode":
                        path.chmod(0o644)
                    elif mutation == "link":
                        os.link(path, folder / "second")
                    else:
                        path.rename(folder / (mutation + ".old"))
                        if mutation == "fifo":
                            os.mkfifo(path, mode=0o600)
                        else:
                            path.write_text("mock")
                            path.chmod(0o600)
                return real_open(name, flags, *args, **kwargs)

            with patch("os.open", side_effect=swap), self.assertRaises(arena.Rejected):
                arena_wallet.private_read(path)

    def test_private_file_post_read_recheck(self):
        real_stat = os.fstat
        calls = 0

        def changed(fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.password.chmod(0o644)
            return real_stat(fd)

        with patch("os.fstat", side_effect=changed), self.assertRaises(arena.Rejected):
            arena_wallet.private_read(self.password)

    def test_new_stage_version_requires_new_preview_even_with_stable_revision(self):
        self.import_agent()
        preview = self.trade("action", "--json", '{"type":"cancelAll"}')
        query = self.gateway.query

        def changed(kind, **fields):
            row = query(kind, **fields)
            if kind == "arenaPhase":
                row["stageVersion"] = "2"
            return row

        with patch.object(self.gateway, "query", side_effect=changed), self.assertRaisesRegex(arena.Rejected, "phase-changed"):
            self.run_prepared(preview)
        self.assertFalse(self.gateway.writes)
