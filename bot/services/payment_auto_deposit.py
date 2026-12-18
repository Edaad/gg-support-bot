"""E2e auto-deposit: chip-add on non-ambiguous payment auto-bind when club toggle is on."""

from __future__ import annotations

import asyncio
import logging
from decimal import Decimal, ROUND_HALF_UP

from telegram import Bot

from bot.services.club import (
    get_auto_deposit_on_payment_enabled,
    get_group_title_for_chat,
    has_recent_add_command_in_chat,
    has_recent_deposit_command_in_chat,
    invalidate_pending_one_time_bypasses,
    record_activity_for_chat,
)
from bot.services.clubgg_deposit_api import (
    request_id_for_payment,
    run_auto_chip_add,
)
from bot.services.mtproto_group_add import (
    _send_add_confirmation_once,
    format_add_confirmation,
)
from bot.services.payment_auto_deposit_events import record_auto_deposit_event
from bot.services.payment_chip_match import (
    link_payment_to_unmatched_staff_add,
    manual_add_covers_payment,
)
from bot.services.deposit_funnel_events import (
    record_chips_credited_funnel,
    record_payment_funnel_from_ingest,
)
from bot.services.automated_staff_messages import KIND_AUTO_ADD_CONFIRMATION
from bot.services.payment_group_notify import support_bot_tokens_to_try
from bot.services.player_details import gg_player_id_from_title, parse_group_title_parts
from club_gc_settings import get_club_gc_config_by_link_club_id

logger = logging.getLogger(__name__)

DEPOSIT_COMMAND_WINDOW_MINUTES = 10

AUTO_DEPOSIT_DELAY_NOTICE = (
    "Seems like your credits are taking a second to add. "
    "You will see them in your account in just a second!"
)

# Chip-add never started, so there is nothing for the player to wait on.
_NO_DELAY_NOTICE_STATUSES = frozenset(
    {
        "config_missing",
        "request_claim_failed",
        "no_transactions",
        "owned",
        "expired",
    }
)

CREATOR_STAFF_FOOTER_AUTO = (
    "<b>Auto-add:</b> Fully automatic — chips will load and the player will be "
    "notified. No action needed unless you receive an error alert; then /add manually."
)
CREATOR_STAFF_FOOTER_MANUAL = "<b>Manual action required</b> — bind and /add as usual."
CREATOR_STAFF_FOOTER_NO_RECENT_DEPOSIT = (
    "<b>Manual action required</b> — did not see /deposit in this group in the "
    f"last {DEPOSIT_COMMAND_WINDOW_MINUTES} minutes. Bind and /add as usual."
)
SKIP_REASON_MANUAL_ADD = "manual_add_already_credited"

CREATOR_STAFF_FOOTER_MANUAL_ADD = (
    "<b>Auto-add skipped</b> — staff already used /add for this amount in this "
    "group before the payment arrived. Chips were already added; do not /add again."
)
CREATOR_STAFF_FOOTER_RECENT_ADD = (
    "<b>Auto-add skipped</b> — /add was used in this group in the "
    f"last {DEPOSIT_COMMAND_WINDOW_MINUTES} minutes. Chips may already have been "
    "added for this payment; verify before acting."
)


def is_manual_action_staff_notification(text: str | None) -> bool:
    """True when the staff notification carries a *Manual action required* footer."""
    body = text or ""
    return (
        CREATOR_STAFF_FOOTER_MANUAL in body
        or CREATOR_STAFF_FOOTER_NO_RECENT_DEPOSIT in body
    )


def is_fully_automatic_staff_notification(text: str | None) -> bool:
    """True when the staff notification includes the fully automatic Auto-add footer."""
    body = text or ""
    return (
        "Auto-add:</b> Fully automatic" in body or "Auto-add: Fully automatic" in body
    )


def auto_deposit_ineligible_reason(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    auto_bound: bool,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    group_title: str | None = None,
    amount_cents: int | None = None,
    payment_method_slug: str | None = None,
    payment_id: int | None = None,
) -> str | None:
    """Return why e2e auto-deposit was skipped, or None when eligible.

    With ``amount_cents``, also skips when staff already /added this payment
    (see ``manual_add_covers_payment``).
    """
    if not auto_bound:
        return "auto_bound_false"
    if goods_or_services or requires_refund:
        return "refund_required"
    if club_id is None or telegram_chat_id is None:
        return "missing_club_or_chat"
    if not get_auto_deposit_on_payment_enabled(int(club_id)):
        return "auto_deposit_on_payment_disabled"
    if group_title is not None and not gg_player_id_from_title(group_title):
        return "no_player_id_in_title"
    if not has_recent_deposit_command_in_chat(
        int(telegram_chat_id),
        within_minutes=DEPOSIT_COMMAND_WINDOW_MINUTES,
    ):
        return "no_recent_deposit_command"
    if has_recent_add_command_in_chat(
        int(telegram_chat_id),
        within_minutes=DEPOSIT_COMMAND_WINDOW_MINUTES,
    ):
        return "recent_add_command"
    if amount_cents is not None and manual_add_covers_payment(
        telegram_chat_id=int(telegram_chat_id),
        amount_cents=int(amount_cents),
        payment_method_slug=payment_method_slug,
        payment_id=payment_id,
    ):
        return SKIP_REASON_MANUAL_ADD
    return None


def is_creator_club_auto_deposit_eligible(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    auto_bound: bool,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    group_title: str | None = None,
    amount_cents: int | None = None,
    payment_method_slug: str | None = None,
    payment_id: int | None = None,
) -> bool:
    """True when payment will run full auto chip-add on ingest."""
    return (
        auto_deposit_ineligible_reason(
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            auto_bound=auto_bound,
            goods_or_services=goods_or_services,
            requires_refund=requires_refund,
            group_title=group_title,
            amount_cents=amount_cents,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
        )
        is None
    )


def format_creator_club_staff_footer(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    auto_bound: bool,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    group_title: str | None = None,
    amount_cents: int | None = None,
    payment_method_slug: str | None = None,
    payment_id: int | None = None,
) -> str | None:
    """Return staff footer when e2e auto-deposit is enabled for the club."""
    if club_id is None:
        return None
    try:
        if not get_auto_deposit_on_payment_enabled(int(club_id)):
            return None
    except Exception:
        logger.debug(
            "payment_auto_deposit: footer skipped; auto-deposit toggle lookup failed",
            exc_info=True,
        )
        return None
    reason = auto_deposit_ineligible_reason(
        club_id=club_id,
        telegram_chat_id=telegram_chat_id,
        auto_bound=auto_bound,
        goods_or_services=goods_or_services,
        requires_refund=requires_refund,
        group_title=group_title,
        amount_cents=amount_cents,
        payment_method_slug=payment_method_slug,
        payment_id=payment_id,
    )
    if reason is None:
        return CREATOR_STAFF_FOOTER_AUTO
    if reason == "no_recent_deposit_command":
        return CREATOR_STAFF_FOOTER_NO_RECENT_DEPOSIT
    if reason == "recent_add_command":
        return CREATOR_STAFF_FOOTER_RECENT_ADD
    if reason == SKIP_REASON_MANUAL_ADD:
        return CREATOR_STAFF_FOOTER_MANUAL_ADD
    return CREATOR_STAFF_FOOTER_MANUAL


def append_creator_club_staff_footer(
    text: str,
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    auto_bound: bool,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    group_title: str | None = None,
    amount_cents: int | None = None,
    payment_method_slug: str | None = None,
    payment_id: int | None = None,
) -> str:
    """Append e2e auto-deposit staff footer when applicable."""
    footer = format_creator_club_staff_footer(
        club_id=club_id,
        telegram_chat_id=telegram_chat_id,
        auto_bound=auto_bound,
        goods_or_services=goods_or_services,
        requires_refund=requires_refund,
        group_title=group_title,
        amount_cents=amount_cents,
        payment_method_slug=payment_method_slug,
        payment_id=payment_id,
    )
    if not footer:
        return text
    return f"{text.rstrip()}\n\n{footer}"


def _amount_from_cents(amount_cents: int) -> Decimal:
    return (Decimal(int(amount_cents)) / Decimal(100)).quantize(
        Decimal("1"),
        rounding=ROUND_HALF_UP,
    )


def _player_label_from_title(group_title: str | None) -> str | None:
    parsed = parse_group_title_parts(group_title)
    if not parsed or not parsed.tail:
        return None
    return parsed.tail.strip() or None


async def _send_add_confirmation(
    *,
    club_id: int,
    telegram_chat_id: int,
    amount: Decimal,
    group_title: str | None,
) -> None:
    """Post /add-style confirmation from club MTProto user, with bot fallback."""
    name = _player_label_from_title(group_title)
    text = format_add_confirmation(amount, bonus=None, name=name)

    cfg = get_club_gc_config_by_link_club_id(int(club_id))
    if cfg:
        try:
            await _send_add_confirmation_once(
                cfg,
                int(telegram_chat_id),
                text,
                audit_kind=KIND_AUTO_ADD_CONFIRMATION,
            )
            logger.info(
                "payment_auto_deposit: MTProto confirmation sent chat_id=%s club_id=%s",
                telegram_chat_id,
                club_id,
            )
            return
        except Exception:
            logger.warning(
                "payment_auto_deposit: MTProto confirmation failed chat_id=%s; "
                "falling back to support bot",
                telegram_chat_id,
                exc_info=True,
            )

    tokens = support_bot_tokens_to_try(is_test=False)
    for token in tokens:
        try:
            bot = Bot(token=token)
            await bot.send_message(chat_id=int(telegram_chat_id), text=text)
            logger.info(
                "payment_auto_deposit: bot confirmation sent chat_id=%s club_id=%s",
                telegram_chat_id,
                club_id,
            )
            return
        except Exception:
            logger.warning(
                "payment_auto_deposit: bot send failed chat_id=%s",
                telegram_chat_id,
                exc_info=True,
            )
    logger.error(
        "payment_auto_deposit: all confirmation sends failed chat_id=%s club_id=%s",
        telegram_chat_id,
        club_id,
    )


async def _send_auto_deposit_delay_notice(*, telegram_chat_id: int) -> None:
    """Tell the player chips are still landing when auto chip-add did not succeed."""
    tokens = support_bot_tokens_to_try(is_test=False)
    for token in tokens:
        try:
            bot = Bot(token=token)
            await bot.send_message(
                chat_id=int(telegram_chat_id),
                text=AUTO_DEPOSIT_DELAY_NOTICE,
            )
            logger.info(
                "payment_auto_deposit: delay notice sent chat_id=%s",
                telegram_chat_id,
            )
            return
        except Exception:
            logger.warning(
                "payment_auto_deposit: delay notice bot send failed chat_id=%s",
                telegram_chat_id,
                exc_info=True,
            )
    logger.error(
        "payment_auto_deposit: delay notice not sent chat_id=%s",
        telegram_chat_id,
    )


def schedule_auto_deposit_from_payment(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    amount_cents: int,
    auto_bound: bool,
    payment_method_slug: str,
    payment_id: int,
    group_title: str | None = None,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    bind_attempt_id: int | None = None,
    stripe_checkout_session_id: str | None = None,
) -> None:
    """Schedule background auto-deposit if eligible (non-blocking for ingest)."""
    try:
        record_payment_funnel_from_ingest(
            telegram_chat_id=telegram_chat_id,
            club_id=club_id,
            amount_cents=amount_cents,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            auto_bound=auto_bound,
            bind_attempt_id=bind_attempt_id,
            stripe_checkout_session_id=stripe_checkout_session_id,
        )
    except Exception:
        logger.debug(
            "payment_auto_deposit: funnel ingest record failed payment_id=%s",
            payment_id,
            exc_info=True,
        )
    try:
        _persist_payment_chip_add(
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            amount_cents=amount_cents,
            auto_bound=auto_bound,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            group_title=group_title,
            goods_or_services=goods_or_services,
            requires_refund=requires_refund,
        )
    except Exception:
        logger.exception(
            "payment_auto_deposit: persist chip-add failed payment_id=%s",
            payment_id,
        )
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning(
            "payment_auto_deposit: no running loop; chip-add left pending payment_id=%s",
            payment_id,
        )
        return
    loop.create_task(
        maybe_auto_deposit_from_payment(
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            amount_cents=amount_cents,
            auto_bound=auto_bound,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            group_title=group_title,
            goods_or_services=goods_or_services,
            requires_refund=requires_refund,
            bind_attempt_id=bind_attempt_id,
            stripe_checkout_session_id=stripe_checkout_session_id,
        ),
        name=f"payment-auto-deposit-{payment_method_slug}-{payment_id}",
    )


def _persist_payment_chip_add(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    amount_cents: int,
    auto_bound: bool,
    payment_method_slug: str,
    payment_id: int,
    group_title: str | None,
    goods_or_services: bool,
    requires_refund: bool,
) -> None:
    """Write the chip-add before the in-memory task starts. The worker can finish it."""
    from bot.services.clubgg_rpa_events import enqueue_pending_chip_add

    title = (group_title or "").strip() or None
    if not title and telegram_chat_id is not None:
        try:
            title, _ = get_group_title_for_chat(int(telegram_chat_id))
            title = (title or "").strip() or None
        except Exception:
            logger.debug(
                "payment_auto_deposit: title lookup failed payment_id=%s",
                payment_id,
                exc_info=True,
            )
    if (
        auto_deposit_ineligible_reason(
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            auto_bound=auto_bound,
            goods_or_services=goods_or_services,
            requires_refund=requires_refund,
            group_title=title,
            amount_cents=amount_cents,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
        )
        is not None
    ):
        return
    enqueue_pending_chip_add(
        request_id=request_id_for_payment(payment_method_slug, payment_id),
        club_id=club_id,
        telegram_chat_id=telegram_chat_id,
        amount=_amount_from_cents(amount_cents),
        group_title=title,
    )


def _close_unsent_chip_add(
    payment_method_slug: str, payment_id: int, detail: str
) -> None:
    from bot.services.clubgg_rpa_events import fail_pending_chip_add

    fail_pending_chip_add(
        request_id_for_payment(payment_method_slug, payment_id),
        detail=detail,
    )


def _record_skip_event(
    *,
    payment_method_slug: str,
    payment_id: int,
    club_id: int | None,
    telegram_chat_id: int | None,
    amount_cents: int,
    auto_bound: bool,
    goods_or_services: bool,
    group_title: str | None,
    skip_reason: str,
) -> None:
    if skip_reason == SKIP_REASON_MANUAL_ADD and telegram_chat_id is not None:
        try:
            link_payment_to_unmatched_staff_add(
                telegram_chat_id=int(telegram_chat_id),
                amount_cents=int(amount_cents),
                payment_method_slug=payment_method_slug,
                payment_id=int(payment_id),
            )
        except Exception:
            logger.exception(
                "payment_auto_deposit: link to earlier /add failed payment_id=%s",
                payment_id,
            )
    record_auto_deposit_event(
        payment_method_slug=payment_method_slug,
        payment_id=payment_id,
        club_id=club_id,
        telegram_chat_id=telegram_chat_id,
        amount_cents=amount_cents,
        auto_bound=auto_bound,
        goods_or_services=goods_or_services,
        group_title=group_title,
        status="skipped",
        skip_reason=skip_reason,
    )


async def _run_payment_chip_match_after_attempt(
    *,
    telegram_chat_id: int,
    amount_cents: int,
    club_id: int | None,
    payment_method_slug: str,
    payment_id: int,
) -> None:
    """Best-effort match after a chip-add attempt (independent of RPA outcome)."""
    from bot.services.payment_chip_match import (
        VIA_AUTO_DEPOSIT,
        run_payment_chip_match,
    )

    await run_payment_chip_match(
        telegram_chat_id=int(telegram_chat_id),
        amount_cents=int(amount_cents),
        via=VIA_AUTO_DEPOSIT,
        club_id=int(club_id) if club_id is not None else None,
        prefer_method_slug=(payment_method_slug or "").strip().lower() or None,
        prefer_payment_id=int(payment_id),
    )


async def maybe_auto_deposit_from_payment(
    *,
    club_id: int | None,
    telegram_chat_id: int | None,
    amount_cents: int,
    auto_bound: bool,
    payment_method_slug: str,
    payment_id: int,
    group_title: str | None = None,
    goods_or_services: bool = False,
    requires_refund: bool = False,
    bind_attempt_id: int | None = None,
    stripe_checkout_session_id: str | None = None,
    already_queued: bool = False,
) -> None:
    """Auto chip-add on auto-bound payment when club e2e toggle is on.

    ``already_queued`` is the worker finishing a row saved before the ttl. The
    eligibility checks already passed when that row was written.
    """
    if (
        not already_queued
        and club_id is not None
        and not get_auto_deposit_on_payment_enabled(int(club_id))
    ):
        _close_unsent_chip_add(
            payment_method_slug, payment_id, "auto_deposit_on_payment_disabled"
        )
        return

    title = (group_title or "").strip() or None

    if not already_queued:
        pre_reason = auto_deposit_ineligible_reason(
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            auto_bound=auto_bound,
            goods_or_services=goods_or_services,
            requires_refund=requires_refund,
            group_title=title,
            amount_cents=amount_cents,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
        )
        if pre_reason is not None:
            logger.info(
                "payment_auto_deposit: skipped method=%s payment_id=%s "
                "chat_id=%s club_id=%s auto_bound=%s reason=%s",
                payment_method_slug,
                payment_id,
                telegram_chat_id,
                club_id,
                auto_bound,
                pre_reason,
            )
            _close_unsent_chip_add(payment_method_slug, payment_id, pre_reason)
            _record_skip_event(
                payment_method_slug=payment_method_slug,
                payment_id=payment_id,
                club_id=club_id,
                telegram_chat_id=telegram_chat_id,
                amount_cents=amount_cents,
                auto_bound=auto_bound,
                goods_or_services=goods_or_services,
                group_title=title,
                skip_reason=pre_reason,
            )
            return

        if not title and telegram_chat_id is not None:
            title, _ = await asyncio.to_thread(
                get_group_title_for_chat, int(telegram_chat_id)
            )
            title = (title or "").strip() or None
            skip_reason = auto_deposit_ineligible_reason(
                club_id=club_id,
                telegram_chat_id=telegram_chat_id,
                auto_bound=auto_bound,
                goods_or_services=goods_or_services,
                requires_refund=requires_refund,
                group_title=title,
                amount_cents=amount_cents,
                payment_method_slug=payment_method_slug,
                payment_id=payment_id,
            )
            if skip_reason is not None:
                logger.info(
                    "payment_auto_deposit: skipped method=%s payment_id=%s "
                    "chat_id=%s club_id=%s auto_bound=%s reason=%s",
                    payment_method_slug,
                    payment_id,
                    telegram_chat_id,
                    club_id,
                    auto_bound,
                    skip_reason,
                )
                _close_unsent_chip_add(payment_method_slug, payment_id, skip_reason)
                _record_skip_event(
                    payment_method_slug=payment_method_slug,
                    payment_id=payment_id,
                    club_id=club_id,
                    telegram_chat_id=telegram_chat_id,
                    amount_cents=amount_cents,
                    auto_bound=auto_bound,
                    goods_or_services=goods_or_services,
                    group_title=title,
                    skip_reason=skip_reason,
                )
                return
    elif not title and telegram_chat_id is not None:
        title, _ = await asyncio.to_thread(
            get_group_title_for_chat, int(telegram_chat_id)
        )
        title = (title or "").strip() or None

    amount = _amount_from_cents(amount_cents)
    request_id = request_id_for_payment(payment_method_slug, payment_id)

    logger.info(
        "payment_auto_deposit: starting method=%s payment_id=%s chat_id=%s "
        "club_id=%s amount=%s",
        payment_method_slug,
        payment_id,
        telegram_chat_id,
        club_id,
        amount,
    )

    try:
        ok, chip_status = await run_auto_chip_add(
            club_id=int(club_id),
            chat_id=int(telegram_chat_id),
            amount=amount,
            request_id=request_id,
            bonus=None,
            group_title=title,
            ptb_bot=None,
        )
        if chip_status == "owned":
            return
    except Exception:
        logger.exception(
            "payment_auto_deposit: unexpected error payment_id=%s chat_id=%s",
            payment_id,
            telegram_chat_id,
        )
        record_auto_deposit_event(
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            amount_cents=amount_cents,
            auto_bound=auto_bound,
            goods_or_services=goods_or_services,
            group_title=title,
            status="failed",
            skip_reason="chip_add_failed",
            chip_add_status="unexpected_error",
        )
        if telegram_chat_id is not None:
            await _send_auto_deposit_delay_notice(
                telegram_chat_id=int(telegram_chat_id)
            )
        return

    # Best-effort payment↔chip-add match (independent of RPA outcome).
    try:
        await _run_payment_chip_match_after_attempt(
            telegram_chat_id=int(telegram_chat_id),
            amount_cents=int(amount_cents),
            club_id=club_id,
            payment_method_slug=payment_method_slug,
            payment_id=int(payment_id),
        )
    except Exception:
        logger.exception(
            "payment_auto_deposit: chip match failed payment_id=%s chat_id=%s",
            payment_id,
            telegram_chat_id,
        )

    if not ok:
        logger.info(
            "payment_auto_deposit: chip-add failed or skipped payment_id=%s chat_id=%s",
            payment_id,
            telegram_chat_id,
        )
        record_auto_deposit_event(
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            club_id=club_id,
            telegram_chat_id=telegram_chat_id,
            amount_cents=amount_cents,
            auto_bound=auto_bound,
            goods_or_services=goods_or_services,
            group_title=title,
            status="failed",
            skip_reason="chip_add_failed",
            chip_add_status=chip_status,
        )
        if (
            telegram_chat_id is not None
            and chip_status not in _NO_DELAY_NOTICE_STATUSES
        ):
            await _send_auto_deposit_delay_notice(
                telegram_chat_id=int(telegram_chat_id)
            )
        return

    try:
        await asyncio.to_thread(
            record_activity_for_chat,
            int(club_id),
            int(telegram_chat_id),
            "deposit",
        )
        await asyncio.to_thread(
            invalidate_pending_one_time_bypasses,
            int(club_id),
            int(telegram_chat_id),
        )
    except Exception:
        logger.exception(
            "payment_auto_deposit: record_activity failed club_id=%s chat_id=%s",
            club_id,
            telegram_chat_id,
        )

    await _send_add_confirmation(
        club_id=int(club_id),
        telegram_chat_id=int(telegram_chat_id),
        amount=amount,
        group_title=title,
    )

    record_auto_deposit_event(
        payment_method_slug=payment_method_slug,
        payment_id=payment_id,
        club_id=club_id,
        telegram_chat_id=telegram_chat_id,
        amount_cents=amount_cents,
        auto_bound=auto_bound,
        goods_or_services=goods_or_services,
        group_title=title,
        status="succeeded",
        chip_add_status=chip_status,
    )
    try:
        record_chips_credited_funnel(
            telegram_chat_id=int(telegram_chat_id),
            club_id=club_id,
            amount_cents=amount_cents,
            payment_method_slug=payment_method_slug,
            payment_id=payment_id,
            chip_add_status=chip_status,
            path="e2e_auto_deposit",
            bind_attempt_id=bind_attempt_id,
            stripe_checkout_session_id=stripe_checkout_session_id,
        )
    except Exception:
        logger.debug(
            "payment_auto_deposit: funnel chips_credited failed payment_id=%s",
            payment_id,
            exc_info=True,
        )

    logger.info(
        "payment_auto_deposit: completed payment_id=%s chat_id=%s amount=%s",
        payment_id,
        telegram_chat_id,
        amount,
    )
