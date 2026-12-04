"""Crypto payment ingest, Telegram notifications, and manual group binding."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from api.method_owner import resolve_ingest_method_owner
from bot.services.group_chat_invite_links import resolve_group_chat_url_for_payment
from bot.services.payment_binding_events import (
    record_payment_bound,
    sync_payment_notification_edit,
    track_ingest_notification,
)
from bot.services.payment_group_notify import maybe_notify_player_on_auto_bound
from bot.services.payment_method_binding import (
    BOUND_VIA_MANUAL_DASHBOARD,
    BOUND_VIA_MANUAL_NOTIFICATION,
)
from bot.services.venmo_payments import (
    BindResult,
    BoundGroup,
    IngestResult,
    escape_notification_html,
    format_amount_display,
    format_paid_at_display,
    parse_amount_cents,
    resolve_bound_group,
    resolve_display_group_title,
    TEST_NOTIFICATION_BANNER,
)
from sqlalchemy.exc import IntegrityError

from db.connection import get_db
from db.models import Club, CryptoPayment
from notification.formatting import (
    format_group_chat_line,
    format_player_id_line,
    resolve_notification_linked_chat_id,
)

logger = logging.getLogger(__name__)

WEBHOOK_SECRET_ENV = "CRYPTO_ZAPIER_WEBHOOK_SECRET"


def chat_has_bound_crypto_deposit(chat_id: int) -> bool:
    """True if this support group has a non-test bound crypto_payments row.

    Fail-closed: any lookup error returns False so crypto cashout stays hidden.
    """
    try:
        with get_db() as session:
            row = (
                session.query(CryptoPayment.id)
                .filter(
                    CryptoPayment.telegram_chat_id == int(chat_id),
                    CryptoPayment.is_test.is_(False),
                )
                .first()
            )
            return row is not None
    except Exception:
        logger.exception(
            "chat_has_bound_crypto_deposit failed chat_id=%s; hiding crypto cashout",
            chat_id,
        )
        return False


ALERT_NAME_CLUBGTO = "ClubGTO Crypto Payment"
ALERT_NAME_RT_AT_CC = "RT/AT/CC Crypto Payment"

ALERT_SCOPE_CLUBGTO = "clubgto"
ALERT_SCOPE_RT_AT_CC = "rt_at_cc"

ALERT_NAME_TO_SCOPE: dict[str, str] = {
    ALERT_NAME_CLUBGTO.lower(): ALERT_SCOPE_CLUBGTO,
    ALERT_NAME_RT_AT_CC.lower(): ALERT_SCOPE_RT_AT_CC,
}

_GTO_MARKERS = frozenset({"gto", "clubgto"})
_RT_AT_CC_MARKERS = frozenset({"rt", "at", "cc"})


def _alert_name_tokens(alert_name: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z0-9]+", (alert_name or "").strip().lower()))


CLUB_NAME_TO_ALERT_SCOPE: dict[str, str] = {
    "ClubGTO": ALERT_SCOPE_CLUBGTO,
    "Round Table": ALERT_SCOPE_RT_AT_CC,
    "Creator Club": ALERT_SCOPE_RT_AT_CC,
}

ALERT_SCOPE_LABELS: dict[str, str] = {
    ALERT_SCOPE_CLUBGTO: "ClubGTO",
    ALERT_SCOPE_RT_AT_CC: "Round Table / AT / CC",
}


def resolve_alert_scope(alert_name: str) -> str:
    """Map Arkham alert name to clubgto or rt_at_cc bucket."""
    key = (alert_name or "").strip().lower()
    if not key:
        raise ValueError("alert_name is required")
    scope = ALERT_NAME_TO_SCOPE.get(key)
    if scope is not None:
        return scope

    tokens = _alert_name_tokens(key)
    if tokens & _GTO_MARKERS or any("gto" in token for token in tokens):
        return ALERT_SCOPE_CLUBGTO
    if tokens & _RT_AT_CC_MARKERS:
        return ALERT_SCOPE_RT_AT_CC

    raise ValueError(
        f"Unknown alert_name {alert_name!r}; "
        "expected a name containing GTO (ClubGTO) or RT/AT/CC"
    )


def alert_scope_for_club_name(club_name: str | None) -> Optional[str]:
    if not club_name:
        return None
    return CLUB_NAME_TO_ALERT_SCOPE.get(club_name.strip())


def alert_scope_for_club_id(club_id: int) -> Optional[str]:
    with get_db() as session:
        club = session.query(Club).filter_by(id=int(club_id)).one_or_none()
        if club is None:
            return None
        return alert_scope_for_club_name(club.name)


def validate_bind_alert_scope(
    payment: CryptoPayment,
    *,
    bound_club_id: int,
) -> Optional[BindResult]:
    """Return BindResult error when group club does not match payment alert scope."""
    payment_scope = (payment.alert_scope or "").strip()
    with get_db() as session:
        club = session.query(Club).filter_by(id=int(bound_club_id)).one_or_none()
        if club is None:
            return BindResult(ok=False, error="Club not found.")
        bound_scope = alert_scope_for_club_name(club.name)

    if bound_scope == payment_scope:
        return None

    if payment_scope == ALERT_SCOPE_CLUBGTO:
        return BindResult(
            ok=False,
            error=(
                "This payment is for ClubGTO only. "
                "Reply with a GTO / PLAYER_ID / NAME group title."
            ),
        )
    return BindResult(
        ok=False,
        error=(
            "This payment is for RT/AT/CC only. "
            "Reply with an RT, AT, or CC group title."
        ),
    )


def sender_is_exchange(from_entity_name: str | None) -> bool:
    """Arkham labeled the sender, so this deposit is a shared exchange wallet."""
    return bool((from_entity_name or "").strip())


def normalize_from_address(address: str) -> str:
    """Normalize wallet address for binding lookup (EVM addresses are case-insensitive)."""
    return (address or "").strip().lower()


def shorten_address(address: str) -> str:
    raw = (address or "").strip()
    if len(raw) <= 12:
        return raw
    return f"{raw[:6]}…{raw[-4:]}"


EXCHANGE_WALLET_LINE = "Wallet: Exchange — verify which group this payment came from"


def format_from_label(payment: CryptoPayment) -> str:
    entity = (payment.from_entity_name or "").strip()
    addr = shorten_address(payment.from_address)
    if entity:
        return f"{entity} ({addr})"
    return payment.from_address


def format_notification_text(
    payment: CryptoPayment,
    *,
    group_title: Optional[str] = None,
    telegram_chat_id: Optional[int] = None,
    group_chat_url: Optional[str] = None,
) -> str:
    chain = escape_notification_html((payment.chain or "").strip().upper())
    amount_line = format_amount_display(payment.amount_cents, bold=True)

    lines = [
        "🔔 Crypto Payment Notification",
    ]
    alert = (payment.alert_name or "").strip()
    if alert:
        lines.append(escape_notification_html(alert))
    lines.extend(
        [
            "",
            format_group_chat_line(
                group_title=group_title,
                telegram_chat_id=resolve_notification_linked_chat_id(
                    payment,
                    telegram_chat_id=telegram_chat_id,
                ),
                group_chat_url=group_chat_url,
            ),
        ]
    )
    player_line = format_player_id_line(group_title)
    if player_line:
        lines.append(player_line)
    lines.extend(
        [
            "",
            f"Amount: {amount_line}",
            f"Chain: {chain}",
            f"From: {escape_notification_html(format_from_label(payment))}",
        ]
    )
    if sender_is_exchange(payment.from_entity_name):
        lines.append(EXCHANGE_WALLET_LINE)
    tx_hash = (payment.transaction_hash or "").strip()
    if tx_hash:
        lines.append(f"Tx: <code>{escape_notification_html(tx_hash)}</code>")
    if payment.paid_at:
        lines.append(
            f"Paid: {escape_notification_html(format_paid_at_display(payment.paid_at))}"
        )

    body = "\n".join(lines)
    if getattr(payment, "is_test", False):
        return f"{TEST_NOTIFICATION_BANNER}\n\n{body}"
    return body


def _apply_binding_to_payment(
    payment: CryptoPayment,
    *,
    telegram_chat_id: int,
    club_id: int,
    bound_group_title_at_bind: str,
    auto_bound: bool,
    bound_by_telegram_user_id: Optional[int] = None,
) -> None:
    now = datetime.now(timezone.utc)
    payment.telegram_chat_id = int(telegram_chat_id)
    payment.club_id = int(club_id)
    payment.bound_group_title_at_bind = bound_group_title_at_bind[:255]
    payment.auto_bound = auto_bound
    payment.bound_at = now
    payment.bound_by_telegram_user_id = bound_by_telegram_user_id


def _upsert_wallet_binding(
    session,
    *,
    from_address: str,
    alert_scope: str,
    telegram_chat_id: int,
    club_id: int,
    bound_group_title_at_bind: str,
    bound_by_telegram_user_id: Optional[int],
) -> None:
    from bot.services.payment_bind_candidates import upsert_candidate_on_bind

    upsert_candidate_on_bind(
        session,
        "crypto",
        from_address=from_address,
        alert_scope=alert_scope,
        telegram_chat_id=telegram_chat_id,
        club_id=club_id,
        bound_group_title_at_bind=bound_group_title_at_bind,
        bound_by_telegram_user_id=bound_by_telegram_user_id,
    )


def find_crypto_payment_by_notification_message(
    notification_chat_id: int,
    notification_message_id: int,
) -> Optional[CryptoPayment]:
    from notification.payment_lookup import find_payment_by_notification

    ref = find_payment_by_notification(
        int(notification_chat_id),
        int(notification_message_id),
    )
    if ref is None or ref.method_slug != "crypto":
        return None
    with get_db() as session:
        return (
            session.query(CryptoPayment).filter_by(id=int(ref.payment_id)).one_or_none()
        )


NATIVE_TX_INDEX = "uq_crypto_payments_evm_native_tx_to"


class NativeDuplicateError(Exception):
    """An EVM native credit for this (chain, tx, recipient) already exists under
    another source_external_id. Never retry: a person has to look."""


def _is_native_index_violation(exc: IntegrityError) -> bool:
    diag = getattr(getattr(exc, "orig", None), "diag", None)
    name = getattr(diag, "constraint_name", None)
    return name == NATIVE_TX_INDEX or NATIVE_TX_INDEX in str(exc)


async def ingest_crypto_payment(
    *,
    amount: str | int | float | Decimal,
    token_symbol: str,
    chain: str,
    from_address: str,
    to_address: str,
    transaction_hash: str,
    alert_name: str,
    method_owner: str,
    token_name: Optional[str] = None,
    from_entity_name: Optional[str] = None,
    paid_at: Optional[str] = None,
    source_external_id: Optional[str] = None,
    test: bool = False,
    allow_auto_bind: bool = True,
    via_contract: bool = False,
) -> IngestResult:
    """Create payment row, auto-bind known wallet+scope, send Telegram notification.

    ``allow_auto_bind=False`` never binds on its own: every candidate group is
    shown, even a single match, and staff pick one. QuickNode deposits use it
    because they carry no exchange label for a shared hot wallet.

    ``via_contract=True`` marks native coin that arrived inside a contract call.
    Its sender is shared (an exchange's payout wallet), so it gets no candidates
    and is never written to bind history.

    Raises ``NativeDuplicateError`` when another row already credits the same EVM
    native (chain, tx, recipient).
    """
    symbol = (token_symbol or "").strip().upper()
    if not symbol:
        raise ValueError("token_symbol is required")
    chain_norm = (chain or "").strip().lower()
    if not chain_norm:
        raise ValueError("chain is required")
    from_addr = (from_address or "").strip()
    if not from_addr:
        raise ValueError("from_address is required")
    to_addr = (to_address or "").strip()
    if not to_addr:
        raise ValueError("to_address is required")
    tx_hash = (transaction_hash or "").strip()
    if not tx_hash:
        raise ValueError("transaction_hash is required")
    amount_cents = parse_amount_cents(amount)
    alert = (alert_name or "").strip()
    alert_scope = resolve_alert_scope(alert)
    club_slug = "clubgto" if alert_scope == "clubgto" else ""
    owner = resolve_ingest_method_owner(
        source="deposit_crypto",
        variant=symbol,
        method_owner=method_owner,
        club_slug=club_slug,
    )

    ext_id = (source_external_id or "").strip() or None
    auto_bound = False
    group_title: Optional[str] = None
    ambiguous_candidates: list = []

    with get_db() as session:
        if ext_id:
            existing = (
                session.query(CryptoPayment)
                .filter_by(source_external_id=ext_id)
                .one_or_none()
            )
            if existing is not None:
                logger.info(
                    "crypto ingest: idempotent reject source_external_id=%r "
                    "existing_payment_id=%s (skipping create and telegram send)",
                    ext_id,
                    existing.id,
                )
                return IngestResult(
                    payment_id=int(existing.id),
                    status="bound" if existing.telegram_chat_id else "unbound",
                    auto_bound=bool(existing.auto_bound),
                    created=False,
                )

        payment = CryptoPayment(
            method_owner=owner,
            amount_cents=amount_cents,
            token_symbol=symbol,
            token_name=(token_name or "").strip() or None,
            chain=chain_norm,
            from_address=from_addr,
            from_entity_name=(from_entity_name or "").strip() or None,
            to_address=to_addr,
            transaction_hash=tx_hash,
            paid_at=(paid_at or "").strip() or None,
            source_external_id=ext_id,
            alert_name=alert,
            alert_scope=alert_scope,
            is_test=bool(test),
            via_contract=bool(via_contract),
        )
        session.add(payment)
        try:
            session.flush()
        except IntegrityError as exc:
            if _is_native_index_violation(exc):
                raise NativeDuplicateError(
                    f"native credit exists for {chain_norm} {tx_hash} -> {to_addr}"
                ) from exc
            if not ext_id:
                raise
            logger.info(
                "crypto ingest: duplicate insert race source_external_id=%r",
                ext_id,
            )
            existing = (
                session.query(CryptoPayment)
                .filter_by(source_external_id=ext_id)
                .one_or_none()
            )
            if existing is None:
                raise
            return IngestResult(
                payment_id=int(existing.id),
                status="bound" if existing.telegram_chat_id else "unbound",
                auto_bound=bool(existing.auto_bound),
                created=False,
            )

        from bot.services.payment_bind_candidates import candidates_for_payment
        from notification.payment_bind_helpers import auto_bind_from_candidates

        ambiguous_candidates = candidates_for_payment(
            session,
            payment,
            "crypto",
            filter_alert_scope=alert_scope,
        )
        if sender_is_exchange(from_entity_name) or not allow_auto_bind:
            # A labeled sender is a shared exchange wallet, or the caller cannot
            # tell. Show every known group, including a single match, and wait
            # for a staff tap.
            ambiguous_candidates = list(ambiguous_candidates)
        else:
            single = auto_bind_from_candidates(ambiguous_candidates)
            if single is not None:
                auto_bound = True
                group_title = single.group_title
                _apply_binding_to_payment(
                    payment,
                    telegram_chat_id=int(single.telegram_chat_id),
                    club_id=int(single.club_id),
                    bound_group_title_at_bind=single.group_title,
                    auto_bound=True,
                )
            elif len(ambiguous_candidates) > 1:
                ambiguous_candidates = list(ambiguous_candidates)
            else:
                ambiguous_candidates = []

        payment_id = int(payment.id)
        session.flush()
        session.expunge(payment)

    from notification.bind_keyboards import candidate_picker_markup
    from notification.payment_bind_helpers import format_payment_notification

    group_chat_url = await resolve_group_chat_url_for_payment(
        payment,
        group_title=group_title,
    )
    text = format_payment_notification(
        "crypto",
        payment,
        group_title=group_title,
        group_chat_url=group_chat_url,
        ambiguous_candidates=ambiguous_candidates if not auto_bound else None,
        auto_bound=auto_bound,
    )

    notif_markup: dict | None = None
    if ambiguous_candidates and not auto_bound:
        notif_markup = candidate_picker_markup(
            "crypto", int(payment.id), ambiguous_candidates
        )

    from notification.payment_notification_delivery import deliver_payment_notification
    from notification.payment_notification_routing import (
        resolve_ingest_notification_chat_ids,
    )

    bind_chat_ids = resolve_ingest_notification_chat_ids(
        group_title=group_title,
        auto_bound=auto_bound,
        ambiguous_candidates=ambiguous_candidates,
    )

    notif_posts = await deliver_payment_notification(
        text,
        reply_markup=notif_markup,
        bind_chat_ids=bind_chat_ids,
        support_chat_id=getattr(payment, "telegram_chat_id", None),
        support_club_id=getattr(payment, "club_id", None),
        support_group_title=group_title,
    )
    from notification.payment_notification_posts import (
        record_payment_notification_posts,
    )

    record_payment_notification_posts(
        payment_method_slug="crypto",
        payment_id=payment_id,
        posts=notif_posts,
    )
    notif_chat_id, notif_message_id = notif_posts[0]

    from bot.services.payment_bind_candidates import identity_label
    from notification.payment_bind_helpers import log_ingest_bind_delivery

    log_ingest_bind_delivery(
        method_slug="crypto",
        payment_id=payment_id,
        identity_label=identity_label(
            "crypto",
            from_address=payment.from_address,
            alert_scope=payment.alert_scope,
        ),
        candidate_count=1 if auto_bound else len(ambiguous_candidates),
        auto_bound=auto_bound,
        bound_chat_id=payment.telegram_chat_id,
        bound_title=group_title,
        setup_blocked=False,
        setup_target_chat_id=None,
        notif_markup=notif_markup,
        notification_chat_id=notif_chat_id,
        notification_message_id=notif_message_id,
    )

    with get_db() as session:
        payment = session.query(CryptoPayment).filter_by(id=payment_id).one()
        payment.notification_chat_id = notif_chat_id
        payment.notification_message_id = notif_message_id
        bound_chat_id = payment.telegram_chat_id
        bound_club_id = payment.club_id
        bound_title = payment.bound_group_title_at_bind

    track_ingest_notification(
        payment_method_slug="crypto",
        payment_id=payment_id,
        notification_chat_id=notif_chat_id,
        notification_message_id=notif_message_id,
        telegram_chat_id=int(bound_chat_id) if bound_chat_id is not None else None,
        club_id=int(bound_club_id) if bound_club_id is not None else None,
        bound_group_title=bound_title or group_title,
        auto_bound=auto_bound,
    )
    await maybe_notify_player_on_auto_bound(
        telegram_chat_id=bound_chat_id,
        amount_cents=amount_cents,
        auto_bound=auto_bound,
        is_test=bool(test),
    )

    if bound_chat_id is not None:
        from bot.services.referrals import maybe_notify_referral_deposit

        await maybe_notify_referral_deposit(
            int(bound_chat_id),
            already_over_counts=False,
            bound_amount_cents=int(amount_cents),
            bound_is_test=bool(test),
        )

    from bot.services.payment_auto_deposit import schedule_auto_deposit_from_payment

    schedule_auto_deposit_from_payment(
        club_id=int(bound_club_id) if bound_club_id is not None else None,
        telegram_chat_id=int(bound_chat_id) if bound_chat_id is not None else None,
        amount_cents=amount_cents,
        auto_bound=auto_bound,
        payment_method_slug="crypto",
        payment_id=payment_id,
        group_title=bound_title or group_title,
    )

    status = "bound" if auto_bound else "unbound"
    logger.info(
        "crypto payment ingested id=%s amount_cents=%s token=%s chain=%s "
        "alert_scope=%s auto_bound=%s",
        payment_id,
        amount_cents,
        symbol,
        chain_norm,
        alert_scope,
        auto_bound,
    )
    from bot.services.deposit_method_alerts import maybe_evaluate_after_ingest

    await maybe_evaluate_after_ingest(
        method="crypto",
        variant=to_addr,
        created=True,
        is_test=bool(test),
    )
    return IngestResult(
        payment_id=payment_id,
        status=status,
        auto_bound=auto_bound,
        created=True,
    )


async def bind_crypto_payment_by_id(
    *,
    payment_id: int,
    group_title_input: str,
    bound_by_telegram_user_id: Optional[int] = None,
    bound_via: str = BOUND_VIA_MANUAL_DASHBOARD,
) -> BindResult:
    """Bind or rebind a crypto payment to a support group."""
    result = resolve_bound_group(group_title_input)
    if not result.ok or result.bound_group is None:
        return result

    group = result.bound_group
    notif_chat_id: Optional[int] = None
    notif_message_id: Optional[int] = None
    text: Optional[str] = None
    live_title = group.group_title
    previous_telegram_chat_id: Optional[int] = None

    with get_db() as session:
        payment = (
            session.query(CryptoPayment).filter_by(id=int(payment_id)).one_or_none()
        )
        if payment is None:
            return BindResult(ok=False, error="Payment not found.")

        previous_telegram_chat_id = payment.telegram_chat_id

        scope_err = validate_bind_alert_scope(
            payment,
            bound_club_id=group.club_id,
        )
        if scope_err is not None:
            return scope_err

        _apply_binding_to_payment(
            payment,
            telegram_chat_id=group.telegram_chat_id,
            club_id=group.club_id,
            bound_group_title_at_bind=group.group_title,
            auto_bound=False,
            bound_by_telegram_user_id=bound_by_telegram_user_id,
        )
        if not sender_is_exchange(payment.from_entity_name) and not bool(
            getattr(payment, "via_contract", False)
        ):
            _upsert_wallet_binding(
                session,
                from_address=payment.from_address,
                alert_scope=payment.alert_scope,
                telegram_chat_id=group.telegram_chat_id,
                club_id=group.club_id,
                bound_group_title_at_bind=group.group_title,
                bound_by_telegram_user_id=bound_by_telegram_user_id,
            )

        live_title = (
            resolve_display_group_title(group.telegram_chat_id) or group.group_title
        )
        if payment.notification_chat_id and payment.notification_message_id:
            notif_chat_id = int(payment.notification_chat_id)
            notif_message_id = int(payment.notification_message_id)
        session.flush()
        session.expunge(payment)

    if notif_chat_id and notif_message_id:
        group_chat_url = await resolve_group_chat_url_for_payment(
            payment,
            group_title=live_title,
        )
        text = format_notification_text(
            payment,
            group_title=live_title,
            group_chat_url=group_chat_url,
        )

    record_payment_bound(
        payment_method_slug="crypto",
        payment_id=payment_id,
        telegram_chat_id=group.telegram_chat_id,
        club_id=group.club_id,
        bound_group_title=live_title,
        bound_via=bound_via,
        auto_bound=False,
        actor_telegram_user_id=bound_by_telegram_user_id,
        notification_chat_id=notif_chat_id,
        notification_message_id=notif_message_id,
        previous_telegram_chat_id=int(previous_telegram_chat_id)
        if previous_telegram_chat_id is not None
        else None,
    )

    if notif_chat_id and notif_message_id and text:
        try:
            from notification.bind_keyboards import empty_markup

            await sync_payment_notification_edit(
                payment_method_slug="crypto",
                payment_id=payment_id,
                notification_chat_id=notif_chat_id,
                notification_message_id=notif_message_id,
                text=text,
                bound_via=bound_via,
                actor_telegram_user_id=bound_by_telegram_user_id,
                telegram_chat_id=group.telegram_chat_id,
                club_id=group.club_id,
                bound_group_title=live_title,
                auto_bound=False,
                reply_markup=empty_markup(),
            )
        except Exception:
            logger.exception(
                "crypto bind: notification edit failed payment_id=%s chat_id=%s message_id=%s",
                payment_id,
                notif_chat_id,
                notif_message_id,
            )

    from bot.services.referrals import maybe_notify_referral_deposit

    await maybe_notify_referral_deposit(
        int(group.telegram_chat_id),
        already_over_counts=False,
        bound_amount_cents=int(payment.amount_cents),
        bound_is_test=bool(getattr(payment, "is_test", False)),
    )

    return BindResult(
        ok=True,
        bound_group=BoundGroup(
            telegram_chat_id=group.telegram_chat_id,
            club_id=group.club_id,
            group_title=live_title,
        ),
    )


async def bind_crypto_payment_from_reply(
    *,
    notification_chat_id: int,
    notification_message_id: int,
    group_title_input: str,
    bound_by_telegram_user_id: int,
) -> BindResult:
    """Bind or rebind a crypto payment from a reply in the notification group."""
    from notification.payment_lookup import find_payment_by_notification

    ref = find_payment_by_notification(
        int(notification_chat_id),
        int(notification_message_id),
    )
    if ref is None or ref.method_slug != "crypto":
        return BindResult(ok=False, error="No payment found for this notification.")

    return await bind_crypto_payment_by_id(
        payment_id=int(ref.payment_id),
        group_title_input=group_title_input,
        bound_by_telegram_user_id=int(bound_by_telegram_user_id),
        bound_via=BOUND_VIA_MANUAL_NOTIFICATION,
    )
