"""Pure parsing of ``prestateTracer`` diffMode block traces into per-tx native deltas.

A tracked wallet is a codeless EOA. Its balance changes in a tx it did not send
only because value reached it (a direct send, an internal call, SELFDESTRUCT or a
mint). Reverted subcalls, CALLCODE and DELEGATECALL leave no balance change, so
the state diff is the right primitive: it reports what actually moved.

Every shape we do not fully understand is a ``TraceError``, never a delta of 0,
so a silent tracer failure can never turn into a missed or invented deposit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HEX_ADDR = re.compile(r"^0x[0-9a-f]{40}$")
_HEX_HASH = re.compile(r"^0x[0-9a-f]{64}$")

# Base / OP Stack deposit txs (L1 -> L2). Their sender nonce rules differ.
DEPOSIT_TX_TYPE = 0x7E
SET_CODE_TX_TYPE = 0x04


class TraceError(Exception):
    """The trace cannot be trusted for this block."""


@dataclass(frozen=True)
class BlockTx:
    hash: str
    from_address: str
    to_address: str | None
    value: int
    tx_type: int


@dataclass(frozen=True)
class TxDelta:
    tx: BlockTx
    deltas: dict[str, int] = field(default_factory=dict)  # wallet -> wei (non-zero)


def _int(value, *, what: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return int(value, 16) if value.lower().startswith("0x") else int(value)
        except ValueError as exc:
            raise TraceError(f"bad {what}: {value!r}") from exc
    raise TraceError(f"bad {what}: {value!r}")


def _addr(value, *, what: str) -> str:
    text = str(value or "").lower()
    if not _HEX_ADDR.match(text):
        raise TraceError(f"bad {what} address: {value!r}")
    return text


def parse_block_txs(block: dict) -> list[BlockTx]:
    """Tx list from ``eth_getBlockByNumber(n, true)``."""
    out = []
    for raw in block.get("transactions") or []:
        if not isinstance(raw, dict):
            raise TraceError("block has tx hashes, not tx objects")
        tx_hash = str(raw.get("hash") or "").lower()
        if not _HEX_HASH.match(tx_hash):
            raise TraceError(f"bad tx hash {raw.get('hash')!r}")
        to = raw.get("to")
        out.append(
            BlockTx(
                hash=tx_hash,
                from_address=_addr(raw.get("from"), what="from"),
                to_address=_addr(to, what="to") if to else None,
                value=_int(raw.get("value") or "0x0", what="value"),
                tx_type=_int(raw.get("type") or "0x0", what="type"),
            )
        )
    return out


def withdrawals_to(block: dict, wallet: str) -> int:
    """Ethereum validator withdrawals credited to ``wallet`` in this block, in wei."""
    total = 0
    for w in block.get("withdrawals") or []:
        if str(w.get("address") or "").lower() == wallet:
            total += _int(w.get("amount"), what="withdrawal amount") * 10**9
    return total


def _accounts(side) -> dict[str, dict]:
    if not isinstance(side, dict):
        raise TraceError("diff side is not an object")
    out = {}
    for key, acct in side.items():
        if not isinstance(acct, dict):
            raise TraceError("account entry is not an object")
        out[_addr(key, what="account")] = acct
    return out


def _nonce(acct: dict | None) -> int:
    """geth omits ``nonce`` when it is 0."""
    if acct is None or "nonce" not in acct:
        return 0
    return _int(acct["nonce"], what="nonce")


def _wallet_delta(pre: dict, post: dict, wallet: str) -> int:
    in_pre, in_post = wallet in pre, wallet in post
    if not in_pre and not in_post:
        return 0
    if in_pre and in_post:
        if "balance" not in pre[wallet]:
            raise TraceError("wallet in pre without balance")
        if "balance" not in post[wallet]:
            # diffMode lists only changed fields; a codeless EOA that did not send
            # can only change balance. Anything else is a shape we do not trust.
            raise TraceError("wallet in post without balance")
        return _int(post[wallet]["balance"], what="balance") - _int(
            pre[wallet]["balance"], what="balance"
        )
    # Only in post: the account was empty before (geth omits it from pre).
    # Only in pre: the account was deleted. Neither should happen to a funded EOA.
    raise TraceError("wallet in only one side of the diff")


def _check_sender(tx: BlockTx, pre: dict, post: dict) -> None:
    """Sanity check on a tx that touched a tracked wallet: its sender paid for it."""
    if tx.tx_type == DEPOSIT_TX_TYPE:
        return
    if tx.from_address not in post:
        raise TraceError(f"sender missing from post for {tx.hash}")
    bump = _nonce(post[tx.from_address]) - _nonce(pre.get(tx.from_address))
    allowed = {1, 2} if tx.tx_type == SET_CODE_TX_TYPE else {1}
    if bump not in allowed:
        raise TraceError(f"sender nonce moved by {bump} in {tx.hash}")


def parse_block_trace(
    trace: list, txs: list[BlockTx], wallets: set[str]
) -> list[TxDelta]:
    """Per-tx deltas for ``wallets`` (lowercase) from a diffMode block trace."""
    if not isinstance(trace, list):
        raise TraceError("trace is not a list")
    if len(trace) != len(txs):
        raise TraceError(f"trace has {len(trace)} entries for {len(txs)} txs")
    by_hash = {}
    has_hashes = all(isinstance(e, dict) and e.get("txHash") for e in trace)
    if has_hashes:
        for entry in trace:
            by_hash[str(entry["txHash"]).lower()] = entry
        if set(by_hash) != {t.hash for t in txs}:
            raise TraceError("trace tx hashes do not match the block")
    out = []
    for index, tx in enumerate(txs):
        entry = by_hash[tx.hash] if has_hashes else trace[index]
        if not isinstance(entry, dict) or entry.get("error"):
            raise TraceError(f"trace error for {tx.hash}")
        result = entry.get("result")
        if not isinstance(result, dict) or "pre" not in result or "post" not in result:
            raise TraceError(f"no diff for {tx.hash} (diffMode ignored?)")
        pre, post = _accounts(result["pre"]), _accounts(result["post"])
        deltas = {}
        for wallet in wallets:
            delta = _wallet_delta(pre, post, wallet)
            if delta:
                deltas[wallet] = delta
        if deltas:
            _check_sender(tx, pre, post)
        out.append(TxDelta(tx=tx, deltas=deltas))
    return out


@dataclass(frozen=True)
class BlockCheck:
    ok: bool
    reason: str | None = None


def check_block(
    tx_deltas: list[TxDelta],
    *,
    wallet: str,
    balance_before: int,
    balance_after: int,
    withdrawals: int,
) -> BlockCheck:
    """Conservation and split checks for one wallet in one block (on source A data).

    - every wei of the wallet's balance change is explained by a traced tx or a
      withdrawal;
    - a direct send (``to == wallet``) changed the wallet by exactly ``tx.value``,
      so the direct (hint) path and the internal (find) path can never both claim
      the same money.
    """
    traced = sum(d.deltas.get(wallet, 0) for d in tx_deltas)
    if traced + withdrawals != balance_after - balance_before:
        return BlockCheck(False, "conservation_mismatch")
    for d in tx_deltas:
        tx = d.tx
        if tx.to_address == wallet and tx.from_address != wallet:
            if d.deltas.get(wallet, 0) != tx.value:
                return BlockCheck(False, "direct_send_mismatch")
    return BlockCheck(True)


def internal_inflows(
    tx_deltas: list[TxDelta], *, wallet: str, tracked: set[str]
) -> list[TxDelta]:
    """Txs that put native coin into ``wallet`` other than as a direct send.

    Skips direct sends (credited by the hint path) and anything sent by one of our
    own wallets (a transfer between our wallets is never a deposit).
    """
    return [
        d
        for d in tx_deltas
        if d.deltas.get(wallet, 0) > 0
        and d.tx.to_address != wallet
        and d.tx.from_address not in tracked
    ]
