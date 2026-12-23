"""Find native coin that reached a tracked EVM wallet inside a contract call.

Webhooks only see direct sends and token logs. This job walks final blocks per
chain and asks "did any tracked wallet's (balance, nonce) change?". For a
codeless EOA the nonce only rises, so equal nonces mean nothing left the wallet,
and then equal balances mean nothing arrived either. Bisection therefore finds
every block where a wallet changed. Those blocks alone are traced
(``prestateTracer`` diffMode) on source A, each tx's balance change is read for
every tracked wallet, and the per-block numbers must add up exactly before any
find is recorded. Finds are verified on source B by ``native_verifier``.

Nothing here credits money.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from bot.services.quicknode import config as qc
from bot.services.quicknode import native_store as ns
from bot.services.quicknode.evm_rpc import EvmRpc, RpcError, final_height
from bot.services.quicknode.native_trace import (
    TraceError,
    check_block,
    internal_inflows,
    parse_block_trace,
    parse_block_txs,
    withdrawals_to,
)
from bot.services.quicknode.pricing import spot_prices

logger = logging.getLogger(__name__)

# chain -> consecutive runs where A and B disagreed on a wallet at H1
_MISMATCH_RUNS: dict[str, int] = {}
# chain -> reason the chain is stalled (one alert per stall)
_STALLED: dict[str, str] = {}


async def _alert(text: str) -> None:
    from bot.services.quicknode.verifier import alert

    await alert(text)


@dataclass(frozen=True)
class Pair:
    balance: int
    nonce: int


class PairCache:
    """(balance, nonce) per (wallet, height) on source A, fetched once."""

    def __init__(self, rpc: EvmRpc):
        self._rpc = rpc
        self._cache: dict[tuple[str, int], Pair] = {}

    async def get(self, wallet: str, height: int) -> Pair:
        key = (wallet, height)
        if key not in self._cache:
            self._cache[key] = Pair(
                await self._rpc.balance(wallet, height),
                await self._rpc.nonce(wallet, height),
            )
        return self._cache[key]


async def dust_floor_wei(chain: str) -> int:
    """$0.50 of native coin at the *higher* feed price, capped. 0 disables pruning.

    Using the higher price and a hard cap keeps one bad feed (too low a price)
    from raising the floor enough to hide a real deposit.
    """
    symbol = qc.NATIVES[chain].symbol
    cb, cg = await spot_prices(symbol)
    if cb is None or cg is None:
        return 0
    price = max(cb, cg)
    floor = int(Decimal(qc.NATIVE_DUST_FLOOR_USD) / price * Decimal(10**18))
    return max(0, min(floor, qc.NATIVE_DUST_FLOOR_CAP_WEI[chain]))


async def changed_blocks(
    pairs: PairCache, wallet: str, lo: int, hi: int, floor: int
) -> list[int]:
    """Blocks in (lo, hi] where the wallet's (balance, nonce) changed.

    A sub-range whose nonce did not move and whose balance rose by less than
    ``floor`` holds only inflow below the floor, so it is skipped untraced.
    """
    out: list[int] = []
    stack = [(lo, hi, await pairs.get(wallet, lo), await pairs.get(wallet, hi))]
    while stack:
        a, b, pa, pb = stack.pop()
        if pa == pb:
            continue
        if pa.nonce == pb.nonce and 0 <= pb.balance - pa.balance < floor:
            continue
        if b - a == 1:
            out.append(b)
            continue
        mid = (a + b) // 2
        pm = await pairs.get(wallet, mid)
        stack.append((a, mid, pa, pm))
        stack.append((mid, b, pm, pb))
    return sorted(out)


@dataclass
class BlockOutcome:
    block_hash: str
    hints: list[str]
    finds: list[ns.NewFind]
    held: list[ns.NewHeld]


async def process_block(
    chain: str,
    number: int,
    changed: set[str],
    *,
    a: EvmRpc,
    b: EvmRpc,
    pairs: PairCache,
    wallets: qc.WalletMap,
    floor: int,
) -> BlockOutcome:
    """Trace one block. Raises TraceError / RpcError when it cannot be trusted yet."""
    tracked = {w.address for w in wallets.for_chain(chain)}
    a_head = await a.block(number, full=False)
    block = await b.block(number, full=True)
    block_hash = str(block["hash"]).lower()
    if str(a_head["hash"]).lower() != block_hash:
        raise TraceError("sources disagree on block hash")
    txs = parse_block_txs(block)
    # Direct sends get a hint even before the trace: it recovers a dropped webhook.
    hints = [
        t.hash for t in txs if t.to_address in tracked and t.from_address not in tracked
    ]
    trace = await a.trace_block_diff(number)
    deltas = parse_block_trace(trace, txs, tracked)
    block_time = int(block["timestamp"], 16) if block.get("timestamp") else None

    finds: list[ns.NewFind] = []
    held: list[ns.NewHeld] = []
    for wallet in sorted(changed):
        before = await pairs.get(wallet, number - 1)
        after = await pairs.get(wallet, number)
        balance_delta = after.balance - before.balance
        check = check_block(
            deltas,
            wallet=wallet,
            balance_before=before.balance,
            balance_after=after.balance,
            withdrawals=withdrawals_to(block, wallet),
        )
        if not check.ok:
            held.append(
                ns.NewHeld(
                    number, block_hash, wallet, balance_delta, check.reason or "check"
                )
            )
            continue
        inflows = internal_inflows(deltas, wallet=wallet, tracked=tracked)
        real = [d for d in inflows if d.deltas[wallet] >= floor]
        if len(real) > qc.NATIVE_MAX_FINDS_PER_BLOCK:
            held.append(
                ns.NewHeld(number, block_hash, wallet, balance_delta, "too_many_finds")
            )
            continue
        owner = wallets.get(chain, wallet).owner
        for d in inflows:
            finds.append(
                ns.NewFind(
                    tx_hash=d.tx.hash,
                    wallet=wallet,
                    owner=owner,
                    from_address=d.tx.from_address,
                    block_number=number,
                    block_hash=block_hash,
                    block_time=block_time,
                    delta=d.deltas[wallet],
                    dust=d.deltas[wallet] < floor,
                )
            )
    return BlockOutcome(block_hash, hints, finds, held)


async def _announce(chain: str, result: ns.WindowResult) -> None:
    for note in result.conflicts or []:
        await _alert(f"[quicknode] native find conflict: {note}")
    for h in result.new_holds or []:
        delta = "unknown" if h.balance_delta is None else f"{h.balance_delta} wei"
        await _alert(
            f"[quicknode] HELD block ({h.reason}): {chain} block {h.block_number} "
            f"wallet {h.wallet} balance change {delta}. Not credited; a person must "
            f"split it into per-tx credits. {qc.explorer_block_url(chain, h.block_number)}"
        )


async def check_hinted_block(
    chain: str, number: int, *, wallets: qc.WalletMap, now: datetime
) -> int:
    """Look for contract-sent native coin in one final block. Returns new real finds.

    Called for a tx hash that a webhook or Stream reported. The block is traced
    only when a tracked wallet's balance moved in it, and recorded exactly as the
    poller would. Raises TraceError / RpcError when it cannot be decided yet.
    """
    async with (
        EvmRpc(qc.source_a_url(chain)) as a,
        EvmRpc(qc.state_rpc_url(chain)) as b,
    ):
        pairs = PairCache(a)
        floor = await dust_floor_wei(chain)
        changed = {
            w.address
            for w in wallets.for_chain(chain)
            if await changed_blocks(pairs, w.address, number - 1, number, floor)
        }
        if not changed:
            return 0
        outcome = await process_block(
            chain, number, changed, a=a, b=b, pairs=pairs, wallets=wallets, floor=floor
        )
    result = ns.record_block(
        chain, hints=outcome.hints, finds=outcome.finds, held=outcome.held, now=now
    )
    await _announce(chain, result)
    return sum(1 for f in outcome.finds if not f.dust)


async def _rewind_if_reorged(
    chain: str, cp: ns.Checkpoint, a: EvmRpc
) -> ns.Checkpoint | None:
    head = await a.block(cp.height, full=False)
    if str(head["hash"]).lower() == cp.block_hash:
        return cp
    for older in ns.checkpoints_desc(chain, qc.NATIVE_CHECKPOINTS_KEPT)[1:]:
        h = await a.block(older.height, full=False)
        if str(h["hash"]).lower() == older.block_hash:
            dropped = ns.rewind_to(chain, older.height)
            await _alert(
                f"[quicknode] reorg on {chain}: block {cp.height} hash changed; "
                f"rewound {dropped} checkpoint(s) to {older.height}."
            )
            return older
    await _alert(
        f"[quicknode] reorg on {chain} deeper than every kept checkpoint "
        f"(from {cp.height}). Native poller stalled for {chain}; needs a person."
    )
    return None


async def _stall(chain: str, reason: str) -> dict:
    if _STALLED.get(chain) != reason:
        _STALLED[chain] = reason
        await _alert(f"[quicknode] native poller stalled on {chain}: {reason}")
    return {"stalled": 1}


async def poll_chain(
    chain: str,
    wallets: qc.WalletMap,
    *,
    a: EvmRpc,
    b: EvmRpc,
    now: datetime,
    deadline: datetime,
) -> dict:
    tracked = sorted(w.address for w in wallets.for_chain(chain))
    if not tracked:
        return {}
    head = await final_height(a, chain, eth_confirmations=qc.ETH_CONFIRMATIONS)
    cp = ns.latest_checkpoint(chain)
    if cp is None:
        block = await a.block(head, full=False)
        ns.seed_checkpoint(chain, head, str(block["hash"]).lower())
        logger.info("quicknode native: seeded %s at %s", chain, head)
        return {"seeded": 1}
    cp = await _rewind_if_reorged(chain, cp, a)
    if cp is None:
        return {"stalled": 1}
    if head <= cp.height:
        return {"idle": 1}
    h1 = min(head, cp.height + qc.NATIVE_MAX_WINDOW_BLOCKS)

    # Invariant 4: a wallet with code could move funds without a nonce change.
    for wallet in tracked:
        for src, label in ((a, "A"), (b, "B")):
            if (await src.code(wallet, h1)) not in ("0x", "0x0", ""):
                return await _stall(
                    chain, f"wallet {wallet} has code on source {label}"
                )

    pairs = PairCache(a)
    for wallet in tracked:
        pa = await pairs.get(wallet, h1)
        pb = Pair(await b.balance(wallet, h1), await b.nonce(wallet, h1))
        if pa != pb:
            runs = _MISMATCH_RUNS.get(chain, 0) + 1
            _MISMATCH_RUNS[chain] = runs
            if runs == qc.NATIVE_SOURCE_MISMATCH_RUNS:
                await _alert(
                    f"[quicknode] native poller on {chain}: sources disagree on {wallet} "
                    f"at {h1} for {runs} runs (A={pa}, B={pb}). Not advancing."
                )
            return {"source_mismatch": 1}
    _MISMATCH_RUNS.pop(chain, None)
    _STALLED.pop(chain, None)

    floor = await dust_floor_wei(chain)
    changed: dict[int, set[str]] = {}
    for wallet in tracked:
        for number in await changed_blocks(pairs, wallet, cp.height, h1, floor):
            changed.setdefault(number, set()).add(wallet)

    hints: list[str] = []
    finds: list[ns.NewFind] = []
    held: list[ns.NewHeld] = []
    traced: list[str] = []
    end = h1
    for number in sorted(changed):
        if datetime.now(timezone.utc) > deadline:
            end = number - 1
            break
        try:
            outcome = await process_block(
                chain,
                number,
                changed[number],
                a=a,
                b=b,
                pairs=pairs,
                wallets=wallets,
                floor=floor,
            )
        except (TraceError, RpcError) as exc:
            reason = f"{type(exc).__name__}: {exc}"[:300]
            head_a = await a.block(number, full=False)
            block_hash = str(head_a["hash"]).lower()
            first_seen, failures = ns.record_block_failure(
                chain, number, block_hash, reason, now
            )
            logger.warning(
                "quicknode native: %s block %s failed (%s) x%s",
                chain,
                number,
                reason,
                failures,
            )
            if now - first_seen < qc.NATIVE_TRACE_GIVE_UP:
                end = number - 1
                break
            # Give up on this block after hours of failures: hold it for a person,
            # with each changed wallet's known balance change, and move on. Direct
            # sends in it still get hints if source B can list the block.
            try:
                listed = parse_block_txs(await b.block(number, full=True))
                tracked_set = set(tracked)
                hints += [
                    t.hash
                    for t in listed
                    if t.to_address in tracked_set and t.from_address not in tracked_set
                ]
            except (TraceError, RpcError):
                logger.warning(
                    "quicknode native: %s block %s not listable", chain, number
                )
            for wallet in sorted(changed[number]):
                before = await pairs.get(wallet, number - 1)
                after = await pairs.get(wallet, number)
                held.append(
                    ns.NewHeld(
                        number,
                        block_hash,
                        wallet,
                        after.balance - before.balance,
                        f"untraceable: {reason}"[:300],
                    )
                )
            continue
        traced.append(outcome.block_hash)
        hints += outcome.hints
        finds += outcome.finds
        held += outcome.held

    if end <= cp.height:
        return {"blocked": 1}
    end_block = await a.block(end, full=False)
    result = ns.commit_window(
        chain,
        expected=cp,
        new_height=end,
        new_hash=str(end_block["hash"]).lower(),
        hints=hints,
        finds=finds,
        held=held,
        traced_blocks=traced,
        now=now,
        keep=qc.NATIVE_CHECKPOINTS_KEPT,
    )
    if not result.committed:
        return {"lost_race": 1}
    await _announce(chain, result)
    real = sum(1 for f in finds if not f.dust)
    return {
        "blocks": len(changed),
        "finds": real,
        "dust": len(finds) - real,
        "held": len(held),
        "hints": result.new_hints,
        "advanced_to": end,
    }


async def run_poller_once(now: datetime | None = None) -> dict[str, dict]:
    current = now or datetime.now(timezone.utc)
    deadline = current + qc.NATIVE_RUN_BUDGET
    try:
        wallets = qc.load_tracked_wallets()
    except ValueError:
        return {}
    out: dict[str, dict] = {}
    for chain in qc.EVM_CHAINS:
        a_url = qc.source_a_url(chain)
        if not a_url or not wallets.for_chain(chain):
            continue
        try:
            async with EvmRpc(a_url) as a, EvmRpc(qc.state_rpc_url(chain)) as b:
                out[chain] = await poll_chain(
                    chain, wallets, a=a, b=b, now=current, deadline=deadline
                )
        except RpcError as exc:
            logger.warning("quicknode native: %s poll rpc error %s", chain, exc)
            out[chain] = {"rpc_error": 1}
        except Exception:
            logger.exception("quicknode native: %s poll failed", chain)
            out[chain] = {"error": 1}
    return out


async def native_poller_job_callback(context) -> None:
    del context
    try:
        result = await run_poller_once()
        if any(v for v in result.values()):
            logger.info("quicknode native poller %s", result)
    except Exception:
        logger.exception("quicknode native poller job failed")
