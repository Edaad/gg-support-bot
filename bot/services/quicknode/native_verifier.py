"""Verify a native find on source B, price it at block time, then shadow or post.

Source A (QuickNode's block trace) said "tx T put X wei into wallet W in block N".
Source B is an independent node that never traces. It confirms the same money
from plain state: W's balance change across block N, minus every direct send to
W listed in that block, minus withdrawals, must equal X exactly. That pins the
per-tx amount only when T is W's *only* other inflow in the block, so any block
where it might not be (W also sent a tx, another of our wallets sent a tx, or a
second inflow) is held for a person instead of guessed.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from bot.services.crypto_payments import NativeDuplicateError, ingest_crypto_payment
from bot.services.quicknode import config as qc
from bot.services.quicknode import native_store as ns
from bot.services.quicknode import store
from bot.services.quicknode.evm_rpc import EvmRpc, RpcError
from bot.services.quicknode.native_trace import (
    TraceError,
    parse_block_txs,
    withdrawals_to,
)
from bot.services.quicknode.pricing import DUST_USD, historical_quote, usd_cents_string

logger = logging.getLogger(__name__)

RETRY_BASE = timedelta(seconds=60)
RETRY_MAX = timedelta(minutes=15)


def find_key(tx_hash: str, wallet: str) -> str:
    return f"{tx_hash.lower()}_native_{wallet.lower()}"


def _backoff(attempts: int) -> timedelta:
    return min(RETRY_BASE * (2 ** min(attempts, 10)), RETRY_MAX)


async def _alert(text: str) -> None:
    from bot.services.quicknode.verifier import alert

    await alert(text)


def _describe(f: ns.ClaimedFind, amount_usd: str | None = None) -> str:
    symbol = qc.NATIVES[f.chain].symbol
    eth = format(Decimal(f.delta).scaleb(-18).normalize(), "f")
    usd = f" (${amount_usd})" if amount_usd else ""
    return (
        f"{f.owner} {f.chain} {eth} {symbol}{usd} to {f.wallet} via contract, "
        f"tx from {f.from_address or '?'}"
    )


def already_credited(tx_hash: str, wallet: str) -> bool:
    """Any credit for this native money under the direct or the internal key."""
    for key in (f"{tx_hash.lower()}_native", find_key(tx_hash, wallet)):
        if store.transfer_exists(key) or store.crypto_payment_id_for(key) is not None:
            return True
    return False


async def _hold(f: ns.ClaimedFind, reason: str, now: datetime, **priced) -> str:
    alerted = None
    if f.alerted_at is None:
        await _alert(
            f"[quicknode] HELD native find ({reason}): {_describe(f, priced.get('amount_usd'))}. "
            f"Not credited. {qc.explorer_url(f.chain, f.tx_hash)}"
        )
        alerted = now
    ns.finish_find(
        f.id,
        state=ns.FIND_HELD,
        reason=reason,
        attempts=f.attempts + 1,
        alerted_at=alerted,
        **priced,
    )
    return ns.FIND_HELD


def _retry(f: ns.ClaimedFind, reason: str, now: datetime) -> str:
    ns.finish_find(
        f.id,
        state=ns.FIND_PENDING,
        reason=reason,
        attempts=f.attempts + 1,
        next_check_at=now + _backoff(f.attempts),
    )
    return "retry"


async def check_on_source_b(
    f: ns.ClaimedFind, *, b: EvmRpc, tracked: set[str]
) -> str | None:
    """None when B confirms the find exactly; else the reason it can't."""
    n = f.block_number
    block = await b.block(n, full=True)
    if str(block["hash"]).lower() != f.block_hash:
        return "block_hash_mismatch"
    if (await b.code(f.wallet, n)) not in ("0x", "0x0", ""):
        return "wallet_has_code"
    if await b.nonce(f.wallet, n - 1) != await b.nonce(f.wallet, n):
        return "own_tx_same_block"
    txs = parse_block_txs(block)
    if any(t.from_address in tracked for t in txs):
        return "tracked_sender_same_block"
    mine = [t for t in txs if t.hash == f.tx_hash]
    if len(mine) != 1:
        return "tx_not_in_block"
    if mine[0].to_address == f.wallet:
        return "direct_send"
    direct = sum(t.value for t in txs if t.to_address == f.wallet)
    balance_change = await b.balance(f.wallet, n) - await b.balance(f.wallet, n - 1)
    inflow = balance_change - direct - withdrawals_to(block, f.wallet)
    if inflow != f.delta:
        return "sources_disagree"
    return None


async def process_find(
    f: ns.ClaimedFind, *, b: EvmRpc, wallets: qc.WalletMap, now: datetime
) -> str:
    tracked = {w.address for w in wallets.for_chain(f.chain)}
    if f.from_address in tracked:
        ns.finish_find(
            f.id,
            state=ns.FIND_REJECTED,
            reason="self_transfer",
            attempts=f.attempts + 1,
        )
        return ns.FIND_REJECTED
    if ns.other_inflows_in_block(f.chain, f.block_number, f.wallet, f.id):
        return await _hold(f, "multi_inflow_same_block", now)

    try:
        problem = await check_on_source_b(f, b=b, tracked=tracked)
    except RpcError as exc:
        if exc.permanent:
            return await _hold(f, f"source_b: {exc}"[:200], now)
        if now - f.first_seen_at >= qc.GIVE_UP_WINDOW:
            return await _hold(f, "source_b_timeout", now)
        return _retry(f, f"source_b_error: {exc.code}", now)
    except TraceError as exc:
        return await _hold(f, f"bad_block: {exc}"[:200], now)

    if (
        problem == "block_hash_mismatch"
        and now - f.first_seen_at < qc.NATIVE_FIND_HASH_GRACE
    ):
        return _retry(f, problem, now)  # the poller re-traces after a reorg
    if problem == "direct_send":
        store.record_hints(f.chain, [f.tx_hash], now)
        ns.finish_find(
            f.id, state=ns.FIND_REJECTED, reason="direct_send", attempts=f.attempts + 1
        )
        return ns.FIND_REJECTED
    if problem:
        return await _hold(f, problem, now)

    if f.block_time is None:
        return await _hold(f, "no_block_time", now)
    symbol = qc.NATIVES[f.chain].symbol
    quote = await historical_quote(symbol, f.block_time)
    if (
        quote.reason == "price_feed_down"
        and now - f.first_seen_at < qc.NATIVE_PRICE_GIVE_UP
    ):
        # The price is the one at block time, so waiting out a rate limit is safe.
        return _retry(f, "price_feed_down", now)
    if not quote.ok or quote.price is None:
        return await _hold(
            f, quote.reason or "price_unavailable", now, price_sources=quote.sources
        )
    amount_usd = usd_cents_string(f.delta, 18, quote.price)
    priced = dict(
        usd_price=str(quote.price), price_sources=quote.sources, amount_usd=amount_usd
    )
    if Decimal(amount_usd) < DUST_USD:
        ns.finish_find(
            f.id,
            state=ns.FIND_REJECTED,
            reason="dust",
            attempts=f.attempts + 1,
            **priced,
        )
        return ns.FIND_REJECTED

    if f.chain not in qc.native_post_chains():
        ns.finish_find(
            f.id, state=ns.FIND_SHADOW, reason=None, attempts=f.attempts + 1, **priced
        )
        await _alert(
            f"[shadow] would post native find {_describe(f, amount_usd)}. "
            f"{qc.explorer_url(f.chain, f.tx_hash)}"
        )
        return ns.FIND_SHADOW

    return await _post(f, now=now, symbol=symbol, amount_usd=amount_usd, priced=priced)


async def _post(
    f: ns.ClaimedFind, *, now: datetime, symbol: str, amount_usd: str, priced: dict
) -> str:
    key = find_key(f.tx_hash, f.wallet)
    if already_credited(f.tx_hash, f.wallet):
        ns.finish_find(
            f.id,
            state=ns.FIND_REJECTED,
            reason="already_credited",
            attempts=f.attempts + 1,
            **priced,
        )
        return ns.FIND_REJECTED
    paid_at = datetime.fromtimestamp(f.block_time, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    try:
        result = await ingest_crypto_payment(
            amount=amount_usd,
            token_symbol=symbol,
            chain=f.chain,
            from_address=f.from_address or "unknown",
            to_address=f.wallet,
            transaction_hash=f.tx_hash,
            alert_name=f"QuickNode {f.owner} {f.chain}",
            method_owner=qc.OWNER_METHOD[f.owner],
            paid_at=paid_at,
            source_external_id=key,
            test=qc.test_posts(),
            allow_auto_bind=False,
            via_contract=True,
        )
    except NativeDuplicateError:
        return await _hold(f, "native_credit_exists", now, **priced)
    except Exception as exc:
        payment_id = store.crypto_payment_id_for(key)
        if payment_id is None:
            logger.warning(
                "quicknode native: post failed tx=%s err=%s",
                f.tx_hash,
                type(exc).__name__,
            )
            return _retry(f, f"post_failed:{type(exc).__name__}", now)
        logger.exception("quicknode native: ingest raised after commit key=%s", key)
        result_state, reason = store.TRANSFER_NOTIFY_FAILED, type(exc).__name__
        await _alert(
            f"[quicknode] NOTIFY FAILED: payment #{payment_id} saved but the Telegram "
            f"post failed ({reason}); it will not be re-sent. {_describe(f, amount_usd)}."
        )
    else:
        payment_id = result.payment_id
        result_state = store.TRANSFER_POSTED
        reason = None if result.created else "already_ingested"
    store.insert_transfer(
        source_external_id=key,
        chain=f.chain,
        tx_hash=f.tx_hash,
        owner=f.owner,
        asset_symbol=symbol,
        contract=None,
        to_address=f.wallet,
        from_address=f.from_address,
        raw_amount=str(f.delta),
        decimals=18,
        explorer_url=qc.explorer_url(f.chain, f.tx_hash),
        block_number=f.block_number,
        block_hash=f.block_hash,
        state=result_state,
        reason=reason,
        crypto_payment_id=payment_id,
        **priced,
    )
    ns.finish_find(
        f.id,
        state=ns.FIND_POSTED,
        reason=reason,
        attempts=f.attempts + 1,
        crypto_payment_id=payment_id,
        **priced,
    )
    return ns.FIND_POSTED


async def run_find_verifier_once(now: datetime | None = None) -> dict[str, int]:
    current = now or datetime.now(timezone.utc)
    try:
        wallets = qc.load_tracked_wallets()
    except ValueError:
        return {}
    finds = ns.claim_due_finds(
        current, limit=qc.NATIVE_FIND_BATCH, lease=qc.CLAIM_LEASE
    )
    counts: dict[str, int] = {}
    deadline = current + qc.NATIVE_RUN_BUDGET
    for f in finds:
        if datetime.now(timezone.utc) > deadline:
            _retry(f, "run_budget", current)
            continue
        try:
            async with EvmRpc(qc.state_rpc_url(f.chain)) as b:
                outcome = await process_find(f, b=b, wallets=wallets, now=current)
        except Exception:
            logger.exception("quicknode native: find failed id=%s", f.id)
            outcome = _retry(f, "internal_error", current)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


async def native_find_verifier_job_callback(context) -> None:
    del context
    try:
        counts = await run_find_verifier_once()
        if counts:
            logger.info("quicknode native find verifier %s", counts)
    except Exception:
        logger.exception("quicknode native find verifier job failed")


def schedule_native_jobs(app) -> None:
    """Poller and find verifier, as jobs separate from the hint verifier."""
    if not qc.native_finds_enabled():
        logger.info("quicknode native finds: off (QUICKNODE_NATIVE_FINDS unset)")
        return
    if app.job_queue is None:
        logger.warning("quicknode native finds: job_queue unavailable")
        return
    from bot.services.quicknode.native_poller import native_poller_job_callback

    app.job_queue.run_repeating(
        native_poller_job_callback,
        interval=qc.NATIVE_POLL_INTERVAL,
        first=timedelta(seconds=90),
        name="quicknode_native_poller",
    )
    app.job_queue.run_repeating(
        native_find_verifier_job_callback,
        interval=qc.NATIVE_FIND_INTERVAL,
        first=timedelta(seconds=120),
        name="quicknode_native_find_verifier",
    )
    logger.info(
        "quicknode native finds scheduled post_chains=%s",
        ",".join(sorted(qc.native_post_chains())) or "none (shadow)",
    )
