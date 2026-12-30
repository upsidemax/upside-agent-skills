"""Offline checks. Never use a saved wallet or submit a request."""
import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eth_account.messages import encode_typed_data
from eth_utils import keccak

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
sys.path.insert(0, str(ROOT / "skills/upside-test/scripts"))

import common
import eip712
import play

ws = importlib.import_module("07_ws_subscribe")
ADDRESS = "0x" + "12" * 20


def receipt(item):
    return 200, {"status": "ok", "response": {"data": {"statuses": [item]}}}


class ApiTests(unittest.TestCase):
    def test_devnet_hosts_and_legacy_settings(self):
        api = "https://api-dev.upsidemax.xyz"
        old = "https://dev.upsidemax.xyz"
        for url in (old, api):
            self.assertEqual(eip712.chain_id_for(url), 9767)
            with patch("common.requests.post") as post:
                for path in ("/info", "/exchange"):
                    common._post(path, {}, base=url)
                    self.assertEqual(post.call_args.args[0], api + path)
        for url in ("https://upsidemax.xyz", "https://api.upsidemax.xyz"):
            self.assertEqual(eip712.chain_id_for(url), 9788)
            with patch("common.requests.post") as post:
                common._post("/info", {}, base=url)
                self.assertEqual(post.call_args.args[0], "https://api.upsidemax.xyz/info")
        for base in ("https://upsidemax.xyz", "https://api.upsidemax.xyz/", "api.upsidemax.xyz"):
            self.assertTrue(common._is_mainnet(base))
        self.assertFalse(common._is_mainnet(api))
        with self.assertRaises(ValueError):
            eip712.chain_id_for(old + ".invalid")
        self.assertEqual(common.api_url(old + ".invalid"), old + ".invalid")

        with tempfile.TemporaryDirectory() as home:
            previous = Path(home) / ".upside_test.dev.upsidemax.xyz.json"
            previous.touch()
            for settings in ({}, {"UPSIDE_BASE_URL": old + "/", "UPSIDE_WS_URL": "wss://dev.upsidemax.xyz/ws"},
                             {"UPSIDE_BASE_URL": "https://upsidemax.xyz"}):
                with patch.dict(os.environ, dict(settings, HOME=home), clear=True), patch.dict(sys.modules):
                    for module in ("common", "play"):
                        sys.modules.pop(module, None)
                    launcher = importlib.import_module("play")
                    network = sys.modules["common"]
                    if settings.get("UPSIDE_BASE_URL") == "https://upsidemax.xyz":
                        self.assertEqual(launcher.SESSION.name, ".upside_test.api.upsidemax.xyz.json")
                        self.assertEqual(launcher.BASE_URL, "https://api.upsidemax.xyz")
                        self.assertEqual((network.CHAIN_ID, launcher.WS_URL), (9788, "wss://api.upsidemax.xyz/ws"))
                        self.assertTrue(network._is_mainnet())
                    else:
                        self.assertEqual(launcher.SESSION, previous)
                        self.assertEqual(launcher.BASE_URL, api)
                        self.assertEqual((network.CHAIN_ID, launcher.WS_URL), (9767, "wss://api-dev.upsidemax.xyz/ws"))

    def test_mainnet_reuses_session_saved_under_web_host(self):
        with tempfile.TemporaryDirectory() as home:
            previous = Path(home) / ".upside_test.upsidemax.xyz.json"
            previous.touch()
            for base in ("https://upsidemax.xyz", "https://api.upsidemax.xyz"):
                with patch.dict(os.environ, {"UPSIDE_BASE_URL": base, "HOME": home}, clear=True), \
                        patch.dict(sys.modules):
                    for module in ("common", "play"):
                        sys.modules.pop(module, None)
                    launcher = importlib.import_module("play")
                    self.assertEqual(launcher.SESSION, previous)
                    self.assertEqual(launcher.BASE_URL, "https://api.upsidemax.xyz")

    def test_typed_schemas(self):
        # Compare with eth-account's independent EIP-712 encoder.
        for chain, label in [(9767, "Testnet"), (9788, "Mainnet")]:
            domain = dict(name="Exchange", version="1", chainId=chain,
                          verifyingContract="0x" + "00" * 20)
            schemas = list(eip712._TYPED.items()) + [
                ("registerAccount", "RegisterAccount(string upsideChain,address address,uint32 marketDeployerId,uint64 nonce)"),
                ("createVaultSubAccount", "CreateVaultSubAccount(string upsideChain,address vaultAddress,string name,string description,uint64 nonce)"),
            ]
            for kind, schema in schemas:
                with self.subTest(chain=chain, schema=schema):
                    name, fields = schema[:-1].split("(")
                    types, action = [], {"type": kind}
                    for field in fields.split(","):
                        typ, key = field.split()
                        types.append(dict(name=key, type=typ))
                        if key not in ("nonce", "upsideChain"):
                            action[key] = {"address": ADDRESS, "string": "123"}.get(typ, 0)
                    msg = encode_typed_data(domain, {name: types}, dict(action, nonce=123, upsideChain=label))
                    digest = eip712.eip712_digest(action, 123, chain)
                    self.assertEqual(action["upsideChain"], label)
                    self.assertEqual(digest, keccak(b"\x19" + msg.version + msg.header + msg.body))

    def test_network_and_field_types(self):
        for extra in ({"upsideChain": "Devnet"}, {"marketDeployerId": "1"}):
            with self.assertRaises(ValueError):
                eip712.eip712_digest(dict(type="registerAccount", address=ADDRESS, **extra), 1, 9767)
        action = dict(type="approveAgent", agentAddress=ADDRESS)
        eip712.eip712_digest(action, 1, 9788)
        self.assertEqual((action["agentName"], action["validUntil"]), ("", 0))

    def test_agent_digest(self):
        # SuperJ contract/vectors/agent-digest.json
        action = json.loads('{"type":"order","orders":[{"a":1,"b":true,"p":"65000.5","s":"0.01","r":false,"t":{"limit":{"tif":"Gtc"}},"c":"1001"}]}')
        digest = eip712.eip712_digest(action, 1732500000000, 9767)
        self.assertEqual(digest.hex(), "f4792c9acd68b3cd952359a31338c6170a1d618fa5152c99ac33b050c69e57cc")
        self.assertNotIn("upsideChain", action)

    @patch("common.info")
    @patch("common.send_exchange", side_effect=common.requests.Timeout)
    def test_devnet_registration_timeout(self, send, info):
        info.return_value = {"accountId": "77", "isAgent": False}
        aid = common.register_account(common.new_wallet()[0], base=common.DEVNET_BASE_URL,
                                      invite_code="unused", market_deployer_id=0)
        self.assertEqual(aid, "77")
        self.assertEqual(send.call_count, 1)
        self.assertIsNone(send.call_args.kwargs["invite_code"])
        self.assertEqual(send.call_args.args[1]["marketDeployerId"], 0)
        self.assertEqual(info.call_args.args[0]["type"], "accountByAddress")

    @patch("common._post")
    def test_sync_envelope(self, post):
        pk = common.new_wallet()[0]
        common.send_exchange(pk, {"type": "order"}, sync=True)
        env = post.call_args.args[1]
        self.assertIs(env["sync"], True)
        self.assertNotIn("sync", env["action"])
        self.assertEqual(post.call_args.kwargs["retries"], 1)
        with self.assertRaises(ValueError):
            common.send_exchange(pk, {"type": "tpSl"}, sync=True)

    def test_full_only_cancels_confirmed_resting_id(self):
        contract = dict(status="Active", priceScale=0, qtyScale=0, tickSize="1", stepSize="1")
        with patch.multiple(play, ensure_account=lambda: (None, None, "1"),
                            _funding_status=lambda aid: 1, get_contract=lambda cid: contract,
                            info=lambda q: {"priceReady": True, "markPx": "100"},
                            _snapshot=lambda aid: None, _update_session=lambda **kw: None,
                            _contract_name=lambda cid: "demo"), patch("play.cmd_cancel") as cancel, \
                patch("play.send_exchange") as send, patch("builtins.print"):
            send.side_effect = [receipt({"errorCode": 11000}), (202, {"status": "accepted"}),
                                receipt({"filled": {"oid": 6}}), receipt({"resting": {"oid": 7}})]
            for _ in range(4):
                play.cmd_full(contract=1, price="80", size="1")
            cancel.assert_called_once_with(oid=7)

    def test_ws(self):
        self.assertEqual(ws.build_subscription("userAccount", "1", "1m", ADDRESS, 2),
                         dict(type="userAccount", user=ADDRESS, marketDeployerId=2))
        self.assertEqual(ws.build_subscription("allMarkets", "1", "1m"), dict(type="allMarkets"))
        self.assertEqual(ws.build_subscription("ticker", 2, "1m"), dict(type="ticker", asset="2"))
        with self.assertRaises(ValueError):
            ws.build_subscription("userFills", "1", "1m")

    def test_request_index(self):
        import re
        index = ROOT / "skills/upside-advanced/references/api-index.md"
        counts = {}
        for section in index.read_text().split("## ")[1:]:
            group = section.splitlines()[0]
            entries = re.findall(r"^- .*? `(\{.*\})`$", section, re.M)
            counts[group] = len(entries)
            for entry in entries:
                action = json.loads(entry)
                kind = action["type"]
                if group == "exchange":
                    self.assertEqual("upsideChain" in action, kind in eip712._TYPED)
                    self.assertEqual(len(eip712.eip712_digest(action, 1, 9788)), 32)
                if group == "websocket":
                    sub = ws.build_subscription(kind, action.get("asset"), action.get("interval"),
                                                action.get("user"), action.get("marketDeployerId"))
                    self.assertEqual(sub, action)
        self.assertEqual(counts, {"info": 29, "exchange": 37, "websocket": 12})

    def test_candle_and_precision(self):
        contract = dict(priceScale=2, qtyScale=1, tickSize="5", stepSize="1")
        with patch("play.get_contract", return_value=contract):
            frame = {"channel": "candle", "data": dict(i="1m", o="100", h="150", l="95", c="125", v="12")}
            self.assertIn("O1.00 H1.50 L0.95 C1.25  vol 1.2", play._fmt_ws(json.dumps(frame)))
            self.assertEqual(play._px_to_raw("1.05", 1), 105)
            with self.assertRaises(SystemExit):
                play._px_to_raw("1.03", 1)
