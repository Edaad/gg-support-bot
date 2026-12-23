"""Postgres state for the contract-sent native-coin poller and find verifier."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, or_

from bot.services.quicknode.store import HINT_PENDING, _insert_for, utc
from db.connection import get_db
from db.models import (
    QuicknodeHeldBlock,
    QuicknodeNativeFind,
    QuicknodePollCheckpoint,
    QuicknodeTxHint,
)

FIND_PENDING = "pending"
FIND_DUST = "dust"
FIND_SHADOW = "shadow"
FIND_POSTED = "posted"
FIND_HELD = "held"
FIND_REJECTED = "rejected"
# A find that already moved money (or is waiting on a person) is never reset by
# a re-trace; only pending/dust rows follow a reorg.
FIND_FINAL_STATES = frozenset({FIND_SHADOW, FIND_POSTED, FIND_HELD, FIND_REJECTED})

HELD_FAILING = "failing"
HELD_OPEN = "open"
HELD_RESOLVED = "resolved"
WHOLE_BLOCK = "*"


@dataclass(frozen=True)
class Checkpoint:
    height: int
    block_hash: str


@dataclass(frozen=True)
class NewFind:
    tx_hash: str
    wallet: str
    owner: str
    from_address: str | None
    block_number: int
    block_hash: str
    block_time: int | None
    delta: int
    dust: bool


@dataclass(frozen=True)
class NewHeld:
    block_number: int
    block_hash: str
    wallet: str
    balance_delta: int | None
    reason: str


@dataclass(frozen=True)
class ClaimedFind:
    id: int
    chain: str
    tx_hash: str
    wallet: str
    owner: str
    from_address: str | None
    block_number: int
    block_hash: str
    block_time: int | None
    delta: int
    attempts: int
    first_seen_at: datetime
    alerted_at: datetime | None


# ----------------------------------------------------------------- checkpoints


def latest_checkpoint(chain: str) -> Checkpoint | None:
    with get_db() as session:
        row = (
            session.query(QuicknodePollCheckpoint)
            .filter_by(chain=chain)
            .order_by(QuicknodePollCheckpoint.height.desc())
            .first()
        )
        return Checkpoint(int(row.height), row.block_hash) if row else None


def checkpoints_desc(chain: str, limit: int) -> list[Checkpoint]:
    with get_db() as session:
        rows = (
            session.query(QuicknodePollCheckpoint)
            .filter_by(chain=chain)
            .order_by(QuicknodePollCheckpoint.height.desc())
            .limit(limit)
            .all()
        )
        return [Checkpoint(int(r.height), r.block_hash) for r in rows]


def seed_checkpoint(chain: str, height: int, block_hash: str) -> bool:
    """First checkpoint for a chain. False if one already exists."""
    with get_db() as session:
        if session.query(QuicknodePollCheckpoint.id).filter_by(chain=chain).first():
            return False
        session.add(
            QuicknodePollCheckpoint(chain=chain, height=height, block_hash=block_hash)
        )
        return True


def rewind_to(chain: str, height: int) -> int:
    """Drop checkpoints above ``height`` (after a reorg). Returns rows dropped."""
    with get_db() as session:
        return (
            session.query(QuicknodePollCheckpoint)
            .filter(
                QuicknodePollCheckpoint.chain == chain,
                QuicknodePollCheckpoint.height > height,
            )
            .delete(synchronize_session=False)
        )


# ------------------------------------------------------------- block failures


def record_block_failure(
    chain: str, block_number: int, block_hash: str, reason: str, now: datetime
) -> tuple[datetime, int]:
    """Count a failed trace/parse of a whole block. Returns (first_seen, failures)."""
    with get_db() as session:
        row = (
            session.query(QuicknodeHeldBlock)
            .filter_by(chain=chain, block_hash=block_hash, wallet=WHOLE_BLOCK)
            .one_or_none()
        )
        if row is None:
            row = QuicknodeHeldBlock(
                chain=chain,
                block_number=block_number,
                block_hash=block_hash,
                wallet=WHOLE_BLOCK,
                reason=reason,
                state=HELD_FAILING,
                failures=0,
                first_seen_at=now,
            )
            session.add(row)
        row.failures = int(row.failures or 0) + 1
        row.reason = reason
        session.flush()
        return utc(row.first_seen_at), int(row.failures)


# ----------------------------------------------------------------- the window


def _insert_hints(session, chain: str, tx_hashes: list[str], now: datetime) -> int:
    if not tx_hashes:
        return 0
    insert = _insert_for(session)
    stmt = (
        insert(QuicknodeTxHint)
        .values(
            [
                {
                    "chain": chain,
                    "tx_hash": h,
                    "state": HINT_PENDING,
                    "attempts": 0,
                    "first_seen_at": now,
                    "next_check_at": now,
                }
                for h in sorted(set(tx_hashes))
            ]
        )
        .on_conflict_do_nothing(index_elements=["chain", "tx_hash"])
    )
    return int(session.execute(stmt).rowcount or 0)


def _upsert_find(session, chain: str, f: NewFind, now: datetime) -> str | None:
    """Insert or follow a reorg. Returns a conflict note for a final-state row."""
    row = (
        session.query(QuicknodeNativeFind)
        .filter_by(chain=chain, tx_hash=f.tx_hash, wallet=f.wallet)
        .one_or_none()
    )
    state = FIND_DUST if f.dust else FIND_PENDING
    if row is None:
        session.add(
            QuicknodeNativeFind(
                chain=chain,
                tx_hash=f.tx_hash,
                wallet=f.wallet,
                owner=f.owner,
                from_address=f.from_address,
                block_number=f.block_number,
                block_hash=f.block_hash,
                block_time=f.block_time,
                delta_raw=str(f.delta),
                state=state,
                attempts=0,
                first_seen_at=now,
                next_check_at=now,
            )
        )
        return None
    if row.block_hash == f.block_hash and row.delta_raw == str(f.delta):
        return None
    if row.state in FIND_FINAL_STATES:
        return (
            f"find {chain} {f.tx_hash} -> {f.wallet} is {row.state} at block "
            f"{row.block_number} but re-traced at {f.block_number} with delta "
            f"{f.delta} (was {row.delta_raw}); not changed"
        )
    row.block_number = f.block_number
    row.block_hash = f.block_hash
    row.block_time = f.block_time
    row.delta_raw = str(f.delta)
    row.from_address = f.from_address
    row.state = state
    row.reason = "reorg_reset"
    row.attempts = 0
    row.first_seen_at = now
    row.next_check_at = now
    row.claimed_at = None
    return None


def _upsert_held(session, chain: str, h: NewHeld, now: datetime) -> bool:
    """True when the hold is new (so it should alert)."""
    row = (
        session.query(QuicknodeHeldBlock)
        .filter_by(chain=chain, block_hash=h.block_hash, wallet=h.wallet)
        .one_or_none()
    )
    if row is None:
        session.add(
            QuicknodeHeldBlock(
                chain=chain,
                block_number=h.block_number,
                block_hash=h.block_hash,
                wallet=h.wallet,
                balance_delta_raw=None
                if h.balance_delta is None
                else str(h.balance_delta),
                reason=h.reason,
                state=HELD_OPEN,
                failures=0,
                first_seen_at=now,
            )
        )
        return True
    if row.state == HELD_FAILING:
        row.state = HELD_OPEN
        row.reason = h.reason
        if h.balance_delta is not None:
            row.balance_delta_raw = str(h.balance_delta)
        return True
    return False


@dataclass
class WindowResult:
    committed: bool
    new_hints: int = 0
    conflicts: list[str] | None = None
    new_holds: list[NewHeld] | None = None


def commit_window(
    chain: str,
    *,
    expected: Checkpoint,
    new_height: int,
    new_hash: str,
    hints: list[str],
    finds: list[NewFind],
    held: list[NewHeld],
    traced_blocks: list[str],
    now: datetime,
    keep: int,
) -> WindowResult:
    """Write a processed window and advance the checkpoint, all or nothing.

    Compare-and-set: the expected checkpoint row is locked and must still be the
    newest; a concurrent run that advanced first makes this one a no-op.
    """
    with get_db() as session:
        locked = (
            session.query(QuicknodePollCheckpoint)
            .filter_by(
                chain=chain, height=expected.height, block_hash=expected.block_hash
            )
            .with_for_update()
            .one_or_none()
        )
        newest = (
            session.query(func.max(QuicknodePollCheckpoint.height))
            .filter_by(chain=chain)
            .scalar()
        )
        if locked is None or int(newest or 0) != expected.height:
            return WindowResult(committed=False)
        new_hints = _insert_hints(session, chain, hints, now)
        conflicts = [
            c for c in (_upsert_find(session, chain, f, now) for f in finds) if c
        ]
        new_holds = [h for h in held if _upsert_held(session, chain, h, now)]
        if traced_blocks:
            # Blocks that failed earlier and traced fine now.
            (
                session.query(QuicknodeHeldBlock)
                .filter(
                    QuicknodeHeldBlock.chain == chain,
                    QuicknodeHeldBlock.wallet == WHOLE_BLOCK,
                    QuicknodeHeldBlock.state == HELD_FAILING,
                    QuicknodeHeldBlock.block_hash.in_(traced_blocks),
                )
                .delete(synchronize_session=False)
            )
        session.add(
            QuicknodePollCheckpoint(chain=chain, height=new_height, block_hash=new_hash)
        )
        session.flush()
        cutoff = (
            session.query(QuicknodePollCheckpoint.height)
            .filter_by(chain=chain)
            .order_by(QuicknodePollCheckpoint.height.desc())
            .offset(keep)
            .limit(1)
            .scalar()
        )
        if cutoff is not None:
            (
                session.query(QuicknodePollCheckpoint)
                .filter(
                    QuicknodePollCheckpoint.chain == chain,
                    QuicknodePollCheckpoint.height <= cutoff,
                )
                .delete(synchronize_session=False)
            )
        return WindowResult(
            committed=True,
            new_hints=new_hints,
            conflicts=conflicts,
            new_holds=new_holds,
        )


def record_block(
    chain: str,
    *,
    hints: list[str],
    finds: list[NewFind],
    held: list[NewHeld],
    now: datetime,
) -> WindowResult:
    """Write one traced block without touching the poller's checkpoint.

    Rows are keyed like the poller's, so whichever path sees a block second
    changes nothing.
    """
    with get_db() as session:
        return WindowResult(
            committed=True,
            new_hints=_insert_hints(session, chain, hints, now),
            conflicts=[
                c for c in (_upsert_find(session, chain, f, now) for f in finds) if c
            ],
            new_holds=[h for h in held if _upsert_held(session, chain, h, now)],
        )


# ---------------------------------------------------------------------- finds


def claim_due_finds(
    now: datetime, *, limit: int, lease: timedelta
) -> list[ClaimedFind]:
    """Largest amounts first, so a flood of small finds cannot delay a real one."""
    with get_db() as session:
        rows = (
            session.query(QuicknodeNativeFind)
            .filter(
                QuicknodeNativeFind.state == FIND_PENDING,
                QuicknodeNativeFind.next_check_at <= now,
                or_(
                    QuicknodeNativeFind.claimed_at.is_(None),
                    QuicknodeNativeFind.claimed_at < now - lease,
                ),
            )
            # delta_raw is a decimal string without leading zeros: longer is larger.
            .order_by(
                func.length(QuicknodeNativeFind.delta_raw).desc(),
                QuicknodeNativeFind.delta_raw.desc(),
                QuicknodeNativeFind.id,
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
            .all()
        )
        out = []
        for row in rows:
            row.claimed_at = now
            out.append(
                ClaimedFind(
                    id=int(row.id),
                    chain=row.chain,
                    tx_hash=row.tx_hash,
                    wallet=row.wallet,
                    owner=row.owner,
                    from_address=row.from_address,
                    block_number=int(row.block_number),
                    block_hash=row.block_hash,
                    block_time=int(row.block_time)
                    if row.block_time is not None
                    else None,
                    delta=int(row.delta_raw),
                    attempts=int(row.attempts or 0),
                    first_seen_at=utc(row.first_seen_at),
                    alerted_at=utc(row.alerted_at),
                )
            )
        return out


def other_inflows_in_block(
    chain: str, block_number: int, wallet: str, exclude_id: int
) -> int:
    """Other finds (any state, dust included) for this wallet in this block."""
    with get_db() as session:
        return int(
            session.query(func.count(QuicknodeNativeFind.id))
            .filter(
                QuicknodeNativeFind.chain == chain,
                QuicknodeNativeFind.block_number == block_number,
                QuicknodeNativeFind.wallet == wallet,
                QuicknodeNativeFind.id != exclude_id,
            )
            .scalar()
            or 0
        )


def finish_find(
    find_id: int,
    *,
    state: str,
    reason: str | None,
    attempts: int | None = None,
    next_check_at: datetime | None = None,
    alerted_at: datetime | None = None,
    **priced,
) -> None:
    with get_db() as session:
        row = session.query(QuicknodeNativeFind).filter_by(id=find_id).one()
        row.state = state
        row.reason = reason
        row.claimed_at = None
        if attempts is not None:
            row.attempts = attempts
        if next_check_at is not None:
            row.next_check_at = next_check_at
        if alerted_at is not None:
            row.alerted_at = alerted_at
        for key in ("usd_price", "price_sources", "amount_usd", "crypto_payment_id"):
            if key in priced:
                setattr(row, key, priced[key])
