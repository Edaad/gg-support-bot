"""Contract-sent native coin: trace parsing, the block poller and the find verifier.

The incident fixture is the real Base block where an exchange batch payout sent
0.02495695 ETH to a club wallet inside a contract call. Every address and hash in
it is replaced with a synthetic value; balances, nonces and trace shapes are real.
"""

from __future__ import annotations

import copy
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bot.services.quicknode import native_poller as poller
from bot.services.quicknode import native_store as ns
from bot.services.quicknode import native_verifier as nv
from bot.services.quicknode.evm_rpc import RpcError
from bot.services.quicknode.native_trace import (
    BlockTx,
    TraceError,
    TxDelta,
    check_block,
    internal_inflows,
    parse_block_trace,
    parse_block_txs,
)
from bot.services.quicknode.pricing import Quote
from db.models import (
    QuicknodeHeldBlock,
    QuicknodeNativeFind,
    QuicknodePollCheckpoint,
    QuicknodeTxHint,
)
from tests.support.sqlite_db import get_db_for, make_sqlite_session_factory

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parent / "fixtures/quicknode/base_internal_block.json"
    ).read_text()
)
W = FIXTURE["wallet"]  # synthetic RT wallet
GTO = "0x000000000000000000000000000000000000beef"
INCIDENT_TX = FIXTURE["incident_tx"]
N = int(FIXTURE["block"]["number"], 16)
BEFORE = int(FIXTURE["balance"]["before"], 16)
AFTER = int(FIXTURE["balance"]["after"], 16)
DELTA = FIXTURE["expected_delta"]
BLOCK_TIME = int(FIXTURE["block"]["timestamp"], 16)
STRANGER = "0x00000000000000000000000000000000000d00d0"
EIP55 = {
    W: "0x000000000000000000000000000000000000c0DE",
    GTO: "0x000000000000000000000000000000000000bEEF",
}
NOW = datetime.fromtimestamp(BLOCK_TIME, timezone.utc) + timedelta(minutes=10)


def wallets_json() -> str:
    return json.dumps(
        [
            {"chain": "evm", "address": EIP55[W], "owner": "RT"},
            {"chain": "evm", "address": EIP55[GTO], "owner": "GTO"},
        ]
    )


def h(i: int) -> str:
    return "0x" + format(i, "064x")


def tx(i: int, frm: str, to: str | None, value: int = 0, tx_type: int = 2) -> dict:
    return {
        "hash": h(i),
        "from": frm,
        "to": to,
        "value": hex(value),
        "type": hex(tx_type),
    }


def diff(pre: dict, post: dict, tx_hash: str | None = None) -> dict:
    entry = {"result": {"pre": pre, "post": post}}
    if tx_hash:
        entry["txHash"] = tx_hash
    return entry


class TraceParseTests(unittest.TestCase):
    def test_incident_block_gives_exact_delta_to_the_right_tx(self):
        txs = parse_block_txs(FIXTURE["block"])
        deltas = parse_block_trace(FIXTURE["trace"], txs, {W, GTO})
        hits = [d for d in deltas if d.deltas]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].tx.hash, INCIDENT_TX)
        self.assertEqual(hits[0].deltas, {W: DELTA})
        self.assertEqual(hits[0].tx.value, 0)  # top-level value 0: invisible today
        check = check_block(
            deltas, wallet=W, balance_before=BEFORE, balance_after=AFTER, withdrawals=0
        )
        self.assertTrue(check.ok)
        self.assertEqual(
            [d.tx.hash for d in internal_inflows(deltas, wallet=W, tracked={W, GTO})],
            [INCIDENT_TX],
        )

    def test_shapes_we_do_not_trust_are_errors_never_zero(self):
        txs = [BlockTx(h(1), STRANGER, "0x" + "11" * 20, 0, 2)]
        cases = {
            "count mismatch": [],
            "per-tx error": [{"txHash": h(1), "error": "execution timeout"}],
            "diffMode ignored": [
                {"txHash": h(1), "result": {STRANGER: {"balance": "0x1"}}}
            ],
            "wallet only in post": [
                diff(
                    {STRANGER: {"balance": "0x9", "nonce": 1}},
                    {STRANGER: {"balance": "0x8", "nonce": 2}, W: {"balance": "0x5"}},
                    h(1),
                )
            ],
            "wallet only in pre": [diff({W: {"balance": "0x5"}}, {}, h(1))],
            "wallet in post without balance": [
                diff({W: {"balance": "0x5"}}, {W: {"nonce": 3}}, h(1))
            ],
            "hash mismatch": [diff({}, {}, h(99))],
        }
        for name, trace in cases.items():
            with self.subTest(name), self.assertRaises(TraceError):
                parse_block_trace(trace, txs, {W})

    def test_checksummed_keys_and_omitted_nonce_parse(self):
        txs = [BlockTx(h(1), STRANGER, "0x" + "22" * 20, 0, 2)]
        trace = [
            diff(
                {EIP55[W]: {"balance": "0x10"}, STRANGER: {"balance": "0x100"}},
                {
                    EIP55[W]: {"balance": "0x18"},
                    STRANGER: {"balance": "0xf0", "nonce": 1},
                },
                h(1),
            )
        ]
        (d,) = parse_block_trace(trace, txs, {W})
        self.assertEqual(d.deltas, {W: 8})

    def test_sender_nonce_rules(self):
        def trace(bump: int, tx_type: int):
            txs = [BlockTx(h(1), STRANGER, "0x" + "33" * 20, 0, tx_type)]
            t = [
                diff(
                    {W: {"balance": "0x1"}, STRANGER: {"balance": "0x9", "nonce": 5}},
                    {
                        W: {"balance": "0x2"},
                        STRANGER: {"balance": "0x8", "nonce": 5 + bump},
                    },
                    h(1),
                )
            ]
            return parse_block_trace(t, txs, {W})

        trace(1, 2)
        trace(2, 4)  # self-sponsored EIP-7702 moves the nonce by 2
        trace(0, 0x7E)  # Base deposit tx: nonce rule does not apply
        for bump, tx_type in ((0, 2), (2, 2), (3, 4)):
            with (
                self.subTest(bump=bump, tx_type=tx_type),
                self.assertRaises(TraceError),
            ):
                trace(bump, tx_type)

    def test_split_check_catches_swapped_direct_and_internal_amounts(self):
        direct = BlockTx(h(1), STRANGER, W, 10**18, 2)
        internal = BlockTx(h(2), STRANGER, "0x" + "44" * 20, 0, 2)
        swapped = [
            TxDelta(direct, {W: 5 * 10**17}),
            TxDelta(internal, {W: 10**18}),
        ]
        check = check_block(
            swapped,
            wallet=W,
            balance_before=0,
            balance_after=15 * 10**17,
            withdrawals=0,
        )
        self.assertFalse(check.ok)
        self.assertEqual(check.reason, "direct_send_mismatch")

    def test_conservation_mismatch(self):
        d = [TxDelta(BlockTx(h(1), STRANGER, "0x" + "55" * 20, 0, 2), {W: 100})]
        check = check_block(
            d, wallet=W, balance_before=0, balance_after=101, withdrawals=0
        )
        self.assertEqual(check.reason, "conservation_mismatch")
        ok = check_block(
            d, wallet=W, balance_before=0, balance_after=101, withdrawals=1
        )
        self.assertTrue(ok.ok)

    def test_own_wallet_transfer_is_never_an_inflow(self):
        from_gto = TxDelta(BlockTx(h(1), GTO, "0x" + "66" * 20, 0, 2), {W: 7})
        direct = TxDelta(BlockTx(h(2), STRANGER, W, 3, 2), {W: 3})
        self.assertEqual(
            internal_inflows([from_gto, direct], wallet=W, tracked={W, GTO}), []
        )


class FakeChain:
    """One chain as both sources see it: blocks, per-height wallet state, traces."""

    def __init__(self, head: int):
        self.head = head
        self.blocks: dict[int, dict] = {}
        self.traces: dict[int, list] = {}
        self.balance_steps: dict[str, list[tuple[int, int]]] = {
            W: [(0, BEFORE)],
            GTO: [(0, 5)],
        }
        self.nonce_steps: dict[str, list[tuple[int, int]]] = {
            W: [(0, 0)],
            GTO: [(0, 0)],
        }
        self.code_at: dict[str, str] = {}
        self.trace_calls: list[int] = []
        self.trace_error: Exception | None = None

    def set_balance(self, wallet: str, from_height: int, value: int) -> None:
        self.balance_steps[wallet].append((from_height, value))

    def _at(self, steps, height):
        value = None
        for start, v in sorted(steps):
            if start <= height:
                value = v
        return value

    def block_obj(self, number: int) -> dict:
        if number in self.blocks:
            return self.blocks[number]
        return {
            "number": hex(number),
            "hash": h(10**6 + number),
            "timestamp": hex(BLOCK_TIME),
            "transactions": [],
        }


class FakeRpc:
    def __init__(self, chain: FakeChain, *, label: str):
        self.chain = chain
        self.label = label
        self.balance_override: dict[tuple[str, int], int] = {}

    async def call(self, method, params, *, timeout=None):
        if method == "eth_blockNumber":
            return hex(self.chain.head)
        raise AssertionError(method)

    async def block(self, tag, *, full):
        number = self.chain.head if tag in ("safe", "finalized") else tag
        b = copy.deepcopy(self.chain.block_obj(number))
        if not full:
            b["transactions"] = [t["hash"] for t in b["transactions"]]
        return b

    async def balance(self, address, height):
        if (address, height) in self.balance_override:
            return self.balance_override[(address, height)]
        return self.chain._at(self.chain.balance_steps[address], height)

    async def nonce(self, address, height):
        return self.chain._at(self.chain.nonce_steps[address], height)

    async def code(self, address, height):
        return self.chain.code_at.get(address, "0x")

    async def trace_block_diff(self, height):
        self.chain.trace_calls.append(height)
        if self.chain.trace_error:
            raise self.chain.trace_error
        return copy.deepcopy(self.chain.traces.get(height, []))


def incident_chain(head: int = N + 20) -> FakeChain:
    chain = FakeChain(head)
    chain.blocks[N] = copy.deepcopy(FIXTURE["block"])
    chain.traces[N] = copy.deepcopy(FIXTURE["trace"])
    chain.set_balance(W, N, AFTER)
    return chain


class NativeDbTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.factory = make_sqlite_session_factory(
            [
                "clubs",
                "crypto_payments",
                "quicknode_tx_hints",
                "quicknode_transfers",
                "quicknode_poll_checkpoints",
                "quicknode_native_finds",
                "quicknode_held_blocks",
            ]
        )
        self.alert = AsyncMock()
        self.ingest = AsyncMock(side_effect=self._fake_ingest)
        getdb = get_db_for(self.factory)
        self.patches = [
            patch("bot.services.quicknode.store.get_db", getdb),
            patch("bot.services.quicknode.native_store.get_db", getdb),
            patch.dict(
                os.environ,
                {
                    "QUICKNODE_TRACKED_WALLETS": wallets_json(),
                    "QUICKNODE_NATIVE_FINDS": "1",
                    "QUICKNODE_NATIVE_POST_CHAINS": "",
                    "QUICKNODE_TEST_POSTS": "",
                },
            ),
            patch("bot.services.quicknode.verifier.alert", self.alert),
            patch(
                "bot.services.quicknode.native_poller.spot_prices",
                AsyncMock(return_value=(Decimal("1600"), Decimal("1601"))),
            ),
            patch(
                "bot.services.quicknode.native_verifier.historical_quote",
                AsyncMock(
                    return_value=Quote(ok=True, price=Decimal("1572.35"), sources="t")
                ),
            ),
            patch(
                "bot.services.quicknode.native_verifier.ingest_crypto_payment",
                self.ingest,
            ),
        ]
        for p in self.patches:
            p.start()
        poller._MISMATCH_RUNS.clear()
        poller._STALLED.clear()
        from bot.services.quicknode import config as qc

        self.wallets = qc.load_tracked_wallets()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()

    async def _fake_ingest(self, **kw):
        from db.models import CryptoPayment

        with self.factory() as s:
            row = CryptoPayment(
                method_owner=kw["method_owner"],
                amount_cents=int(Decimal(kw["amount"]) * 100),
                token_symbol=kw["token_symbol"],
                chain=kw["chain"],
                from_address=kw["from_address"],
                to_address=kw["to_address"],
                transaction_hash=kw["transaction_hash"],
                source_external_id=kw["source_external_id"],
                alert_scope="roundtable",
                via_contract=kw.get("via_contract", False),
            )
            s.add(row)
            s.commit()
            return SimpleNamespace(payment_id=int(row.id), created=True)

    def rows(self, model):
        with self.factory() as s:
            return s.query(model).all()

    def seed(self, height: int, chain: FakeChain):
        ns.seed_checkpoint("base", height, chain.block_obj(height)["hash"])

    async def poll(self, chain: FakeChain, *, now=NOW, b_rpc=None):
        return await poller.poll_chain(
            "base",
            self.wallets,
            a=FakeRpc(chain, label="A"),
            b=b_rpc or FakeRpc(chain, label="B"),
            now=now,
            deadline=datetime.now(timezone.utc) + timedelta(minutes=2),
        )


class PollerTests(NativeDbTestCase):
    async def test_first_run_seeds_without_backfill(self):
        chain = incident_chain()
        self.assertEqual(await self.poll(chain), {"seeded": 1})
        self.assertEqual(self.rows(QuicknodePollCheckpoint)[0].height, chain.head)
        self.assertEqual(chain.trace_calls, [])

    async def test_incident_block_becomes_one_find_and_only_that_block_is_traced(self):
        chain = incident_chain()
        self.seed(N - 500, chain)
        out = await self.poll(chain)
        self.assertEqual(chain.trace_calls, [N])
        self.assertEqual(out["finds"], 1)
        (find,) = self.rows(QuicknodeNativeFind)
        self.assertEqual(
            (find.tx_hash, find.wallet, find.owner), (INCIDENT_TX, W, "RT")
        )
        self.assertEqual(int(find.delta_raw), DELTA)
        self.assertEqual(find.state, ns.FIND_PENDING)
        self.assertEqual(
            max(r.height for r in self.rows(QuicknodePollCheckpoint)), chain.head
        )

    async def test_dust_only_window_is_never_traced(self):
        chain = FakeChain(head=N + 100)
        for i in range(1, 100):
            chain.set_balance(W, N + i, BEFORE + i)  # 1 wei every block
        self.seed(N, chain)
        out = await self.poll(chain)
        self.assertEqual(chain.trace_calls, [])
        self.assertEqual(out.get("blocks"), 0)

    async def test_direct_send_gets_a_hint_and_no_find(self):
        chain = FakeChain(head=N + 10)
        chain.blocks[N] = {
            "number": hex(N),
            "hash": h(777),
            "timestamp": hex(BLOCK_TIME),
            "transactions": [tx(1, STRANGER, W, 10**17)],
        }
        chain.traces[N] = [
            diff(
                {
                    W: {"balance": hex(BEFORE)},
                    STRANGER: {"balance": hex(10**19), "nonce": 4},
                },
                {
                    W: {"balance": hex(BEFORE + 10**17)},
                    STRANGER: {"balance": hex(10**19 - 10**17 - 21000), "nonce": 5},
                },
                h(1),
            )
        ]
        chain.set_balance(W, N, BEFORE + 10**17)
        self.seed(N - 5, chain)
        await self.poll(chain)
        self.assertEqual(self.rows(QuicknodeNativeFind), [])
        self.assertEqual([r.tx_hash for r in self.rows(QuicknodeTxHint)], [h(1)])

    async def test_trace_failure_blocks_advance_then_holds_after_six_hours(self):
        chain = incident_chain()
        chain.trace_error = RpcError(
            "debug_traceBlockByNumber", None, "timeout", permanent=False
        )
        self.seed(N - 50, chain)
        await self.poll(chain)
        self.assertEqual(
            max(r.height for r in self.rows(QuicknodePollCheckpoint)), N - 1
        )
        self.assertEqual(self.rows(QuicknodeNativeFind), [])
        await self.poll(chain, now=NOW + timedelta(hours=7))
        held = [r for r in self.rows(QuicknodeHeldBlock) if r.state == ns.HELD_OPEN]
        self.assertEqual(
            [(r.wallet, int(r.balance_delta_raw)) for r in held], [(W, DELTA)]
        )
        self.assertEqual(
            max(r.height for r in self.rows(QuicknodePollCheckpoint)), chain.head
        )
        self.assertEqual(self.rows(QuicknodeNativeFind), [])

    async def test_wallet_with_code_stalls_the_chain(self):
        chain = incident_chain()
        chain.code_at[W] = "0xef0100" + "ab" * 20  # EIP-7702 delegation
        self.seed(N - 50, chain)
        self.assertEqual(await self.poll(chain), {"stalled": 1})
        self.assertEqual(
            max(r.height for r in self.rows(QuicknodePollCheckpoint)), N - 50
        )
        self.alert.assert_awaited()

    async def test_sources_disagreeing_at_head_do_not_advance(self):
        chain = incident_chain()
        self.seed(N - 50, chain)
        b = FakeRpc(chain, label="B")
        b.balance_override[(W, chain.head)] = 1
        for _ in range(3):
            self.assertEqual(await self.poll(chain, b_rpc=b), {"source_mismatch": 1})
        self.assertEqual(self.alert.await_count, 1)

    async def test_reorg_rewinds_to_last_matching_checkpoint(self):
        chain = incident_chain()
        self.seed(N - 50, chain)
        with self.factory() as s:
            s.add(QuicknodePollCheckpoint(chain="base", height=N - 10, block_hash=h(5)))
            s.commit()
        await self.poll(chain)
        heights = sorted(r.height for r in self.rows(QuicknodePollCheckpoint))
        self.assertEqual(heights, [N - 50, chain.head])
        self.assertEqual(len(self.rows(QuicknodeNativeFind)), 1)

    async def test_conservation_failure_holds_block_without_finds(self):
        chain = incident_chain()
        chain.set_balance(W, N, AFTER + 1)  # one wei the trace does not explain
        self.seed(N - 50, chain)
        await self.poll(chain)
        self.assertEqual(self.rows(QuicknodeNativeFind), [])
        (held,) = self.rows(QuicknodeHeldBlock)
        self.assertEqual(
            (held.reason, held.state), ("conservation_mismatch", ns.HELD_OPEN)
        )

    async def test_retrace_never_changes_a_final_find(self):
        chain = incident_chain()
        self.seed(N - 50, chain)
        await self.poll(chain)
        with self.factory() as s:
            row = s.query(QuicknodeNativeFind).one()
            row.state = ns.FIND_POSTED
            row.block_hash = h(4242)
            s.commit()
            s.query(QuicknodePollCheckpoint).filter(
                QuicknodePollCheckpoint.height > N - 50
            ).delete()
            s.commit()
        await self.poll(chain)
        (row,) = self.rows(QuicknodeNativeFind)
        self.assertEqual((row.state, row.block_hash), (ns.FIND_POSTED, h(4242)))
        self.assertIn("not changed", str(self.alert.await_args_list[-1]))


class FindVerifierTests(NativeDbTestCase):
    async def found(self, chain: FakeChain) -> ns.ClaimedFind:
        self.seed(N - 50, chain)
        await self.poll(chain)
        (claimed,) = ns.claim_due_finds(NOW, limit=5, lease=timedelta(minutes=5))
        return claimed

    async def verify(
        self, chain: FakeChain, f: ns.ClaimedFind, b=None, *, now=NOW
    ) -> str:
        return await nv.process_find(
            f, b=b or FakeRpc(chain, label="B"), wallets=self.wallets, now=now
        )

    async def test_incident_verifies_and_is_shadowed_by_default(self):
        chain = incident_chain()
        f = await self.found(chain)
        self.assertEqual(await self.verify(chain, f), ns.FIND_SHADOW)
        (row,) = self.rows(QuicknodeNativeFind)
        self.assertEqual(row.amount_usd, "39.24")  # 0.02495695 ETH * 1572.35, down
        self.ingest.assert_not_awaited()

    async def test_posting_chain_credits_once_as_via_contract(self):
        chain = incident_chain()
        f = await self.found(chain)
        with patch.dict(os.environ, {"QUICKNODE_NATIVE_POST_CHAINS": "base"}):
            self.assertEqual(await self.verify(chain, f), ns.FIND_POSTED)
        kwargs = self.ingest.await_args.kwargs
        self.assertTrue(kwargs["via_contract"])
        self.assertFalse(kwargs["allow_auto_bind"])
        self.assertEqual(kwargs["source_external_id"], f"{INCIDENT_TX}_native_{W}")
        self.assertEqual((kwargs["token_symbol"], kwargs["to_address"]), ("ETH", W))

    async def test_already_credited_by_hand_is_not_credited_again(self):
        chain = incident_chain()
        f = await self.found(chain)
        from bot.services.quicknode import store

        store.insert_transfer(
            source_external_id=nv.find_key(INCIDENT_TX, W),
            chain="base",
            tx_hash=INCIDENT_TX,
            owner="RT",
            asset_symbol="ETH",
            to_address=W,
            raw_amount=str(DELTA),
            decimals=18,
            state="manual",
        )
        with patch.dict(os.environ, {"QUICKNODE_NATIVE_POST_CHAINS": "base"}):
            self.assertEqual(await self.verify(chain, f), ns.FIND_REJECTED)
        self.ingest.assert_not_awaited()

    async def test_native_index_violation_holds(self):
        from bot.services.crypto_payments import NativeDuplicateError

        chain = incident_chain()
        f = await self.found(chain)
        self.ingest.side_effect = NativeDuplicateError("dup")
        with patch.dict(os.environ, {"QUICKNODE_NATIVE_POST_CHAINS": "base"}):
            self.assertEqual(await self.verify(chain, f), ns.FIND_HELD)
        self.assertEqual(
            self.rows(QuicknodeNativeFind)[0].reason, "native_credit_exists"
        )

    async def test_source_b_balance_disagrees_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        b = FakeRpc(chain, label="B")
        b.balance_override[(W, N)] = AFTER + 5
        self.assertEqual(await self.verify(chain, f, b), ns.FIND_HELD)
        self.assertEqual(self.rows(QuicknodeNativeFind)[0].reason, "sources_disagree")

    async def test_own_send_in_same_block_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        chain.nonce_steps[W].append((N, 1))
        self.assertEqual(await self.verify(chain, f), ns.FIND_HELD)
        self.assertEqual(self.rows(QuicknodeNativeFind)[0].reason, "own_tx_same_block")

    async def test_other_club_wallet_sending_in_same_block_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        chain.blocks[N]["transactions"].append(tx(9, GTO, STRANGER, 1))
        self.assertEqual(await self.verify(chain, f), ns.FIND_HELD)
        self.assertEqual(
            self.rows(QuicknodeNativeFind)[0].reason, "tracked_sender_same_block"
        )

    async def test_second_inflow_in_block_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        with self.factory() as s:
            s.add(
                QuicknodeNativeFind(
                    chain="base",
                    tx_hash=h(31337),
                    wallet=W,
                    owner="RT",
                    block_number=N,
                    block_hash=f.block_hash,
                    delta_raw="5",
                    state="dust",
                )
            )
            s.commit()
        self.assertEqual(await self.verify(chain, f), ns.FIND_HELD)
        self.assertEqual(
            self.rows(QuicknodeNativeFind)[0].reason, "multi_inflow_same_block"
        )

    async def test_block_hash_mismatch_retries_then_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        chain.blocks[N]["hash"] = h(5150)
        self.assertEqual(await self.verify(chain, f), "retry")
        late = f.__class__(**{**f.__dict__, "first_seen_at": NOW - timedelta(hours=2)})
        self.assertEqual(await self.verify(chain, late), ns.FIND_HELD)

    async def test_permanent_source_b_error_holds_at_once(self):
        chain = incident_chain()
        f = await self.found(chain)
        b = FakeRpc(chain, label="B")

        async def pruned(*_a, **_k):
            raise RpcError(
                "eth_getBalance", -32000, "missing trie node", permanent=True
            )

        b.balance = pruned
        self.assertEqual(await self.verify(chain, f, b), ns.FIND_HELD)
        self.assertIn("missing trie node", self.rows(QuicknodeNativeFind)[0].reason)

    async def test_price_feeds_disagreeing_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        with patch(
            "bot.services.quicknode.native_verifier.historical_quote",
            AsyncMock(return_value=Quote(ok=False, reason="price_feeds_disagree")),
        ):
            self.assertEqual(await self.verify(chain, f), ns.FIND_HELD)

    async def test_price_feed_outage_retries_for_an_hour_then_holds(self):
        chain = incident_chain()
        f = await self.found(chain)
        with patch(
            "bot.services.quicknode.native_verifier.historical_quote",
            AsyncMock(return_value=Quote(ok=False, reason="price_feed_down")),
        ):
            self.assertEqual(await self.verify(chain, f), "retry")
            self.alert.assert_not_awaited()
            self.assertEqual(
                await self.verify(chain, f, now=NOW + timedelta(hours=2)), ns.FIND_HELD
            )

    async def test_largest_find_is_claimed_first(self):
        with self.factory() as s:
            for i, delta in enumerate(("9", "1000", "200")):
                s.add(
                    QuicknodeNativeFind(
                        chain="base",
                        tx_hash=h(i),
                        wallet=W,
                        owner="RT",
                        block_number=N + i,
                        block_hash=h(100 + i),
                        delta_raw=delta,
                        state="pending",
                        next_check_at=NOW - timedelta(minutes=1),
                    )
                )
            s.commit()
        claimed = ns.claim_due_finds(NOW, limit=3, lease=timedelta(minutes=5))
        self.assertEqual([c.delta for c in claimed], [1000, 200, 9])


class AttributionTests(unittest.TestCase):
    def test_via_contract_payment_gets_no_candidates(self):
        from bot.services.payment_bind_candidates import candidates_for_payment

        payment = SimpleNamespace(
            via_contract=True, from_address="0xabc", alert_scope="x"
        )
        self.assertEqual(candidates_for_payment(None, payment, "crypto"), [])


class StaffAddCandidateTests(unittest.IsolatedAsyncioTestCase):
    async def test_staff_cannot_remember_a_via_contract_sender(self):
        from notification import bind_actions

        payment = SimpleNamespace(via_contract=True, from_address="0xabc")
        with patch.object(bind_actions, "load_payment", return_value=payment):
            ok, err = await bind_actions.confirm_add_candidate(
                method_slug="crypto",
                payment_id=1,
                target_chat_id=-1,
                actor_telegram_user_id=1,
            )
        self.assertFalse(ok)
        self.assertIn("payout contract", err)


if __name__ == "__main__":
    unittest.main()
