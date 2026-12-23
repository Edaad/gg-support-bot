"""QuickNode trace Stream: filter -> signed webhook -> hint -> traced block -> find.

Uses the real Base incident block (synthetic addresses) from test_quicknode_native.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.quicknode_webhook import router
from bot.services.quicknode import config as qc
from bot.services.quicknode import native_store as ns
from bot.services.quicknode import native_verifier as nv
from bot.services.quicknode import store, verifier
from bot.services.quicknode.evm_rpc import RpcError
from db.models import CryptoPayment, QuicknodeNativeFind, QuicknodeTxHint
from tests.test_quicknode_native import (
    AFTER,
    BEFORE,
    DELTA,
    FIXTURE,
    GTO,
    INCIDENT_TX,
    NOW,
    STRANGER,
    FakeRpc,
    N,
    NativeDbTestCase,
    W,
    incident_chain,
)
from tests.test_quicknode_webhook import SECRET, _sign

FILTER = (
    Path(__file__).resolve().parents[1] / "scripts/quicknode/trace_stream_filter.js"
)
CONTRACT = "0x" + "77" * 20
USDC_BASE = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"


def trace(to=W, value="0x10", *, address=(17,), call="call", tx=INCIDENT_TX, **extra):
    return {
        "action": {"from": CONTRACT, "to": to, "value": value, "callType": call},
        "blockNumber": N,
        "traceAddress": list(address),
        "transactionHash": tx,
        "type": "call",
        **extra,
    }


def run_filter(traces: list) -> dict | None:
    code = FILTER.read_text()
    code = code.replace("0xROUND_TABLE_AND_CREATOR_CLUB_WALLET", "0x" + W[2:].upper())
    code = code.replace("0xCLUBGTO_WALLET", GTO)
    code += (
        "\nconst input = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "\nprocess.stdout.write(JSON.stringify(main(input)));"
    )
    done = subprocess.run(
        ["node", "-e", code],
        input=json.dumps({"data": [traces], "metadata": {}}),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(done.stdout)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class FilterTests(unittest.TestCase):
    def test_internal_payout_is_reported_by_hash_only(self):
        self.assertEqual(
            run_filter([trace(), trace(address=(18,))]),
            {"hints": [{"transactionHash": INCIDENT_TX, "blockNumber": N}]},
        )

    def test_selfdestruct_to_wallet_is_reported(self):
        t = {
            "action": {"address": CONTRACT, "refundAddress": W, "balance": "0x5"},
            "blockNumber": N,
            "traceAddress": [0],
            "transactionHash": INCIDENT_TX,
            "type": "suicide",
        }
        self.assertEqual(len(run_filter([t])["hints"]), 1)

    def test_everything_else_is_dropped(self):
        cases = {
            "direct send": trace(address=()),
            "other wallet": trace(to=STRANGER),
            "zero value": trace(value="0x0"),
            "delegatecall": trace(call="delegatecall"),
            "reverted": trace(error="Reverted"),
        }
        for name, t in cases.items():
            with self.subTest(name):
                self.assertIsNone(run_filter([t]))
        self.assertIsNone(run_filter([]))


class TraceStreamTests(NativeDbTestCase):
    def setUp(self):
        super().setUp()
        self.chain = incident_chain()
        self.logs: list[dict] = []
        self.main_ingest = AsyncMock(side_effect=self._fake_ingest)
        fake = self.chain

        class Rpc(FakeRpc):
            def __init__(self, url):
                super().__init__(fake, label=url)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return None

        self.more = [
            # NOW is the fixture's block time; the run budget uses the wall clock.
            patch.object(qc, "NATIVE_RUN_BUDGET", timedelta(days=36500)),
            patch("bot.services.quicknode.native_poller.EvmRpc", Rpc),
            patch("bot.services.quicknode.native_verifier.EvmRpc", Rpc),
            patch("bot.services.quicknode.sources.fetch_raw", new=self._fetch_raw),
            patch(
                "bot.services.quicknode.verifier.ingest_crypto_payment",
                self.main_ingest,
            ),
            patch.dict(
                os.environ,
                {
                    "QUICKNODE_WEBHOOK_SECRET": f"other,{SECRET}",
                    "QUICKNODE_POST_CHAINS": "base",
                },
            ),
        ]
        for p in self.more:
            p.start()
        verifier._OUTAGES.clear()

    def tearDown(self):
        for p in reversed(self.more):
            p.stop()
        super().tearDown()

    async def _fetch_raw(self, chain, which, tx_hash):
        block = FIXTURE["block"]
        tx = next(t for t in block["transactions"] if t["hash"] == tx_hash)
        tx = {**tx, "blockHash": block["hash"]}
        return copy.deepcopy(
            {
                "tx": tx,
                "receipt": {
                    "transactionHash": tx_hash,
                    "blockHash": block["hash"],
                    "blockNumber": block["number"],
                    "status": "0x1",
                    "logs": self.logs,
                },
                "block": {"hash": block["hash"], "timestamp": block["timestamp"]},
                "final_height": self.chain.head,
            }
        )

    def deliver(self, payload=None):
        app = FastAPI()
        app.include_router(router)
        body = json.dumps(
            payload or {"hints": [{"transactionHash": INCIDENT_TX, "blockNumber": N}]}
        ).encode()
        resp = TestClient(app).post(
            "/api/crypto/quicknode/webhook?chain=base",
            content=body,
            headers=_sign(body),
        )
        self.assertEqual(resp.status_code, 200)
        with self.factory() as s:  # hints are stamped with the wall clock
            for row in s.query(QuicknodeTxHint).filter_by(state="pending"):
                row.first_seen_at = row.next_check_at = NOW
            s.commit()

    def hint(self):
        (row,) = self.rows(QuicknodeTxHint)
        return row.state, row.reason

    async def test_stream_alert_becomes_one_payment(self):
        self.deliver()
        with patch.dict(os.environ, {"QUICKNODE_NATIVE_POST_CHAINS": "base"}):
            await verifier.run_verifier_once(NOW)
            self.assertEqual(self.hint(), ("rejected", "no_tracked_transfer"))
            (find,) = self.rows(QuicknodeNativeFind)
            self.assertEqual(find.tx_hash, INCIDENT_TX)
            self.assertEqual(int(find.delta_raw), DELTA)
            self.assertEqual(await nv.run_find_verifier_once(NOW), {"posted": 1})
            # QuickNode retries a delivery, and the poller sees the block too.
            self.deliver()
            await verifier.run_verifier_once(NOW)
            self.seed(N - 1, self.chain)
            await self.poll(self.chain)
            await nv.run_find_verifier_once(NOW)
        self.assertEqual(self.ingest.await_count, 1)
        self.assertTrue(self.ingest.await_args.kwargs["via_contract"])
        self.assertEqual(len(self.rows(CryptoPayment)), 1)
        self.assertEqual(len(self.rows(QuicknodeNativeFind)), 1)

    async def test_alert_only_mode_records_no_payment(self):
        self.deliver()
        await verifier.run_verifier_once(NOW)
        self.assertEqual(await nv.run_find_verifier_once(NOW), {"shadow": 1})
        self.ingest.assert_not_awaited()
        self.assertIn("[shadow] would post", self.alert.await_args.args[0])

    async def test_off_switch_changes_nothing(self):
        self.deliver()
        with patch.dict(os.environ, {"QUICKNODE_NATIVE_FINDS": ""}):
            await verifier.run_verifier_once(NOW)
        self.assertEqual(self.hint(), ("rejected", "no_tracked_transfer"))
        self.assertEqual(self.rows(QuicknodeNativeFind), [])
        self.assertEqual(self.chain.trace_calls, [])

    async def test_hint_without_a_balance_change_is_not_traced(self):
        self.chain.set_balance(W, N, BEFORE)
        self.chain.balance_steps[W] = [(0, BEFORE)]
        self.deliver()
        await verifier.run_verifier_once(NOW)
        self.assertEqual(self.chain.trace_calls, [])
        self.assertEqual(self.rows(QuicknodeNativeFind), [])

    async def test_trace_failure_retries_then_alerts(self):
        self.chain.trace_error = KeyError("unexpected shape")
        self.deliver()
        await verifier.run_verifier_once(NOW)
        self.assertEqual(self.hint(), ("pending", "native_check_failed"))
        self.alert.assert_not_awaited()
        late = NOW + qc.NATIVE_TRACE_GIVE_UP + timedelta(minutes=1)
        await verifier.run_verifier_once(late)
        self.assertEqual(self.hint()[0], "rejected")
        self.assertIn("could not trace", self.alert.await_args.args[0])

    async def test_recovers_after_a_trace_failure(self):
        self.chain.trace_error = RpcError("t", None, "timeout", permanent=False)
        self.deliver()
        await verifier.run_verifier_once(NOW)
        self.chain.trace_error = None
        await verifier.run_verifier_once(NOW + timedelta(minutes=2))
        self.assertEqual(len(self.rows(QuicknodeNativeFind)), 1)

    async def test_token_and_coin_in_one_tx_are_each_credited_once(self):
        self.logs = [
            {
                "address": USDC_BASE,
                "topics": [
                    "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef",
                    "0x" + "0" * 24 + STRANGER[2:],
                    "0x" + "0" * 24 + W[2:],
                ],
                "data": "0x" + format(50 * 10**6, "064x"),
            }
        ]
        # The trace fails first: the token must still be credited, and only once.
        self.chain.trace_error = RpcError("t", None, "timeout", permanent=False)
        self.deliver()
        quote = nv.historical_quote.return_value
        with (
            patch(
                "bot.services.quicknode.pricing.PriceBook.quote",
                AsyncMock(return_value=quote),
            ),
            patch.dict(os.environ, {"QUICKNODE_NATIVE_POST_CHAINS": "base"}),
        ):
            await verifier.run_verifier_once(NOW)
            self.assertEqual(self.main_ingest.await_count, 1)
            self.chain.trace_error = None
            await verifier.run_verifier_once(NOW + timedelta(minutes=2))
            await nv.run_find_verifier_once(NOW + timedelta(minutes=2))
        self.assertEqual(self.main_ingest.await_count, 1)
        self.assertEqual(self.ingest.await_count, 1)
        self.assertEqual(self.hint()[0], store.HINT_DONE)

    async def test_unbalanced_block_is_held_not_credited(self):
        self.chain.set_balance(W, N, AFTER + 5)
        self.chain.balance_steps[W] = [(0, BEFORE), (N, AFTER + 5)]
        self.deliver()
        await verifier.run_verifier_once(NOW)
        self.assertEqual(self.rows(QuicknodeNativeFind), [])
        self.assertIn("HELD block", self.alert.await_args.args[0])
        self.assertEqual(ns.latest_checkpoint("base"), None)


if __name__ == "__main__":
    unittest.main()
