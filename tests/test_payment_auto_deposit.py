"""Tests for payment auto-deposit orchestration."""

from __future__ import annotations

import unittest
from contextlib import ExitStack
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from bot.services import payment_auto_deposit as pad
from bot.services.clubgg_deposit_api import (
    _claim_request,
    request_id_for_payment,
    request_id_with_part,
)

CHAT_ID = -1001234567890
CLUB_ID_CREATOR = 3
CLUB_ID_RT = 1


CLUB_ID_CLUBGTO = 2


def _enter_eligible(stack: ExitStack) -> None:
    stack.enter_context(
        patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True)
    )
    stack.enter_context(
        patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True)
    )
    stack.enter_context(
        patch.object(pad, "has_recent_add_command_in_chat", return_value=False)
    )
    stack.enter_context(
        patch.object(pad, "manual_add_covers_payment", return_value=False)
    )
    stack.enter_context(
        patch.object(
            pad,
            "_run_payment_chip_match_after_attempt",
            new_callable=AsyncMock,
        )
    )


class RequestIdPaymentTestCase(unittest.TestCase):
    def test_payment_request_id(self) -> None:
        self.assertEqual(request_id_for_payment("venmo", 42), "payment-venmo-42")

    def test_payment_request_id_with_bonus_part(self) -> None:
        self.assertEqual(
            request_id_with_part("payment-venmo-42", part="bonus"),
            "payment-venmo-42-bonus",
        )


class AutoDepositIneligibleReasonTestCase(unittest.TestCase):
    def test_eligible_returns_none(self) -> None:
        with ExitStack() as stack:
            _enter_eligible(stack)
            self.assertIsNone(
                pad.auto_deposit_ineligible_reason(
                    club_id=CLUB_ID_CREATOR,
                    telegram_chat_id=CHAT_ID,
                    auto_bound=True,
                    group_title="CC / 1234-5678 / Jacob",
                )
            )

    def test_toggle_off(self) -> None:
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=False
        ):
            self.assertEqual(
                pad.auto_deposit_ineligible_reason(
                    club_id=CLUB_ID_CREATOR,
                    telegram_chat_id=CHAT_ID,
                    auto_bound=True,
                ),
                "auto_deposit_on_payment_disabled",
            )

    def test_no_recent_deposit_command(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=False),
        ):
            self.assertEqual(
                pad.auto_deposit_ineligible_reason(
                    club_id=CLUB_ID_CREATOR,
                    telegram_chat_id=CHAT_ID,
                    auto_bound=True,
                    group_title="CC / 1234-5678 / Jacob",
                ),
                "no_recent_deposit_command",
            )

    def test_no_player_id_in_title(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False),
            patch.object(pad, "manual_add_covers_payment", return_value=False),
        ):
            self.assertEqual(
                pad.auto_deposit_ineligible_reason(
                    club_id=CLUB_ID_CREATOR,
                    telegram_chat_id=CHAT_ID,
                    auto_bound=True,
                    group_title="CC / / @wywyrobro",
                ),
                "no_player_id_in_title",
            )

    def test_recent_add_command(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=True),
        ):
            self.assertEqual(
                pad.auto_deposit_ineligible_reason(
                    club_id=CLUB_ID_CREATOR,
                    telegram_chat_id=CHAT_ID,
                    auto_bound=True,
                    group_title="CC / 1234-5678 / Jacob",
                ),
                "recent_add_command",
            )


class MaybeAutoDepositGatingTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._record_event_patch = patch.object(pad, "record_auto_deposit_event")
        self._record_event_patch.start()
        self._chip_match_patch = patch.object(
            pad,
            "_run_payment_chip_match_after_attempt",
            new_callable=AsyncMock,
        )
        self._chip_match_patch.start()

    def tearDown(self) -> None:
        self._chip_match_patch.stop()
        self._record_event_patch.stop()

    async def test_skips_when_not_auto_bound(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=False,
                payment_method_slug="venmo",
                payment_id=1,
            )
        mock_run.assert_not_awaited()

    async def test_logs_skip_reason_when_toggle_on_but_ineligible(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=False),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad.logger, "info") as mock_log,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="zelle",
                payment_id=1115,
                group_title="GTO / 1234-5678 / Player",
            )
        mock_run.assert_not_awaited()
        mock_log.assert_any_call(
            "payment_auto_deposit: skipped method=%s payment_id=%s "
            "chat_id=%s club_id=%s auto_bound=%s reason=%s",
            "zelle",
            1115,
            CHAT_ID,
            CLUB_ID_CLUBGTO,
            True,
            "no_recent_deposit_command",
        )

    async def test_skips_refund_required(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=8000,
                auto_bound=True,
                payment_method_slug="paypal",
                payment_id=2,
                requires_refund=True,
            )
        mock_run.assert_not_awaited()

    async def test_skips_goods_and_services(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=1,
                goods_or_services=True,
            )
        mock_run.assert_not_awaited()

    async def test_runs_for_any_club_when_toggle_on(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False),
            patch.object(pad, "manual_add_covers_payment", return_value=False),
            patch.object(
                pad,
                "run_auto_chip_add",
                new_callable=AsyncMock,
                return_value=(True, "success"),
            ) as mock_run,
            patch.object(pad, "record_auto_deposit_event"),
            patch.object(pad, "record_activity_for_chat"),
            patch.object(pad, "invalidate_pending_one_time_bypasses"),
            patch.object(pad, "_send_add_confirmation", new_callable=AsyncMock),
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_RT,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=1,
                group_title="RT / 1234-5678 / Player",
            )
        mock_run.assert_awaited_once()

    async def test_skips_when_auto_deposit_on_payment_disabled(self) -> None:
        with (
            patch.object(
                pad, "get_auto_deposit_on_payment_enabled", return_value=False
            ),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad, "record_auto_deposit_event") as mock_record_event,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=1,
            )
        mock_run.assert_not_awaited()
        mock_record_event.assert_not_called()

    async def test_skips_when_no_player_id_in_title(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad.logger, "info") as mock_log,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=2000,
                auto_bound=True,
                payment_method_slug="stripe",
                payment_id=77,
                group_title="CC / / @wywyrobro",
            )
        mock_run.assert_not_awaited()
        mock_log.assert_any_call(
            "payment_auto_deposit: skipped method=%s payment_id=%s "
            "chat_id=%s club_id=%s auto_bound=%s reason=%s",
            "stripe",
            77,
            CHAT_ID,
            CLUB_ID_CREATOR,
            True,
            "no_player_id_in_title",
        )

    async def test_skips_when_recent_add_command(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad.logger, "info") as mock_log,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=88,
                group_title="CC / 1234-5678 / Jacob",
            )
        mock_run.assert_not_awaited()
        mock_log.assert_any_call(
            "payment_auto_deposit: skipped method=%s payment_id=%s "
            "chat_id=%s club_id=%s auto_bound=%s reason=%s",
            "venmo",
            88,
            CHAT_ID,
            CLUB_ID_CREATOR,
            True,
            "recent_add_command",
        )

    async def test_skips_when_ids_missing(self) -> None:
        with patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run:
            await pad.maybe_auto_deposit_from_payment(
                club_id=None,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=1,
            )
        mock_run.assert_not_awaited()


class MaybeAutoDepositSuccessTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_success_records_activity_and_sends_confirmation(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False),
            patch.object(pad, "manual_add_covers_payment", return_value=False),
            patch.object(
                pad,
                "run_auto_chip_add",
                new_callable=AsyncMock,
                return_value=(True, "success"),
            ) as mock_run,
            patch.object(
                pad, "_run_payment_chip_match_after_attempt", new_callable=AsyncMock
            ),
            patch.object(pad, "record_auto_deposit_event") as mock_record_event,
            patch.object(pad, "record_activity_for_chat") as mock_record,
            patch.object(
                pad, "invalidate_pending_one_time_bypasses"
            ) as mock_invalidate,
            patch.object(
                pad, "_send_add_confirmation", new_callable=AsyncMock
            ) as mock_confirm,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=99,
                group_title="CC / 1234-5678 / Jacob",
            )

        mock_run.assert_awaited_once()
        call_kwargs = mock_run.await_args.kwargs
        self.assertEqual(call_kwargs["club_id"], CLUB_ID_CREATOR)
        self.assertEqual(call_kwargs["chat_id"], CHAT_ID)
        self.assertEqual(call_kwargs["amount"], Decimal(50))
        self.assertEqual(call_kwargs["request_id"], "payment-venmo-99")
        mock_record.assert_called_once_with(CLUB_ID_CREATOR, CHAT_ID, "deposit")
        mock_invalidate.assert_called_once_with(CLUB_ID_CREATOR, CHAT_ID)
        mock_confirm.assert_awaited_once()
        mock_record_event.assert_called_once()
        event_kwargs = mock_record_event.call_args.kwargs
        self.assertEqual(event_kwargs["status"], "succeeded")
        self.assertEqual(event_kwargs["chip_add_status"], "success")

    async def test_failure_skips_activity_and_confirmation(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False),
            patch.object(pad, "manual_add_covers_payment", return_value=False),
            patch.object(
                pad,
                "run_auto_chip_add",
                new_callable=AsyncMock,
                return_value=(False, "failed"),
            ),
            patch.object(
                pad, "_run_payment_chip_match_after_attempt", new_callable=AsyncMock
            ),
            patch.object(pad, "record_auto_deposit_event") as mock_record_event,
            patch.object(pad, "record_activity_for_chat") as mock_record,
            patch.object(
                pad, "_send_add_confirmation", new_callable=AsyncMock
            ) as mock_confirm,
            patch.object(
                pad, "_send_auto_deposit_delay_notice", new_callable=AsyncMock
            ) as mock_delay,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="zelle",
                payment_id=2,
                group_title="CC / 1234-5678 / Player",
            )

        mock_record.assert_not_called()
        mock_confirm.assert_not_awaited()
        mock_delay.assert_awaited_once_with(telegram_chat_id=CHAT_ID)
        mock_record_event.assert_called_once()
        event_kwargs = mock_record_event.call_args.kwargs
        self.assertEqual(event_kwargs["status"], "failed")
        self.assertEqual(event_kwargs["skip_reason"], "chip_add_failed")

    async def test_unstarted_chip_add_does_not_send_delay_notice(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False),
            patch.object(pad, "manual_add_covers_payment", return_value=False),
            patch.object(
                pad,
                "run_auto_chip_add",
                new_callable=AsyncMock,
                return_value=(False, "config_missing"),
            ),
            patch.object(
                pad, "_run_payment_chip_match_after_attempt", new_callable=AsyncMock
            ),
            patch.object(pad, "record_auto_deposit_event"),
            patch.object(
                pad, "_send_auto_deposit_delay_notice", new_callable=AsyncMock
            ) as mock_delay,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="zelle",
                payment_id=3,
                group_title="CC / 1234-5678 / Player",
            )

        mock_delay.assert_not_awaited()


class RecordAutoDepositEventOnSkipTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_skip_records_event(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad, "record_auto_deposit_event") as mock_record_event,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=False,
                payment_method_slug="venmo",
                payment_id=42,
            )
        mock_run.assert_not_awaited()
        mock_record_event.assert_called_once()
        event_kwargs = mock_record_event.call_args.kwargs
        self.assertEqual(event_kwargs["status"], "skipped")
        self.assertEqual(event_kwargs["skip_reason"], "auto_bound_false")
        self.assertEqual(event_kwargs["payment_id"], 42)

    async def test_skip_records_event_for_recent_add(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=True),
            patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock) as mock_run,
            patch.object(pad, "record_auto_deposit_event") as mock_record_event,
        ):
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount_cents=5000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=43,
                group_title="CC / 1234-5678 / Jacob",
            )
        mock_run.assert_not_awaited()
        mock_record_event.assert_called_once()
        event_kwargs = mock_record_event.call_args.kwargs
        self.assertEqual(event_kwargs["status"], "skipped")
        self.assertEqual(event_kwargs["skip_reason"], "recent_add_command")


class SendAddConfirmationTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_mtproto_path_used_when_configured(self) -> None:
        cfg = MagicMock()
        with (
            patch.object(pad, "get_club_gc_config_by_link_club_id", return_value=cfg),
            patch.object(
                pad,
                "_send_add_confirmation_once",
                new_callable=AsyncMock,
            ) as mock_mtproto,
            patch.object(
                pad,
                "format_add_confirmation",
                return_value="Added 50 credits, good luck!!",
            ),
        ):
            await pad._send_add_confirmation(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount=Decimal(50),
                group_title="CC / 1234-5678 / Jacob",
            )
        mock_mtproto.assert_awaited_once_with(
            cfg,
            CHAT_ID,
            "Added 50 credits, good luck!!",
            audit_kind="auto_add_confirmation",
        )

    async def test_bot_fallback_when_mtproto_unavailable(self) -> None:
        mock_bot = MagicMock()
        mock_bot.send_message = AsyncMock()
        with (
            patch.object(pad, "get_club_gc_config_by_link_club_id", return_value=None),
            patch.object(
                pad,
                "format_add_confirmation",
                return_value="Added 50 credits, good luck!!",
            ),
            patch.object(pad, "support_bot_tokens_to_try", return_value=["token"]),
            patch.object(pad, "Bot", return_value=mock_bot),
        ):
            await pad._send_add_confirmation(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                amount=Decimal(50),
                group_title=None,
            )
        mock_bot.send_message.assert_awaited_once_with(
            chat_id=CHAT_ID,
            text="Added 50 credits, good luck!!",
        )


class SendAutoDepositDelayNoticeTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_bot_sends_delay_notice(self) -> None:
        mock_bot = MagicMock()
        mock_bot.send_message = AsyncMock()
        with (
            patch.object(pad, "support_bot_tokens_to_try", return_value=["token"]),
            patch.object(pad, "Bot", return_value=mock_bot),
        ):
            await pad._send_auto_deposit_delay_notice(telegram_chat_id=CHAT_ID)
        mock_bot.send_message.assert_awaited_once_with(
            chat_id=CHAT_ID,
            text=pad.AUTO_DEPOSIT_DELAY_NOTICE,
        )


class PaymentRequestIdempotencyTestCase(unittest.TestCase):
    def test_claim_request_prevents_duplicate_payment_id(self) -> None:
        rid = request_id_for_payment("venmo", 12345)
        self.assertTrue(_claim_request(rid))
        self.assertFalse(_claim_request(rid))


class PlayerLabelFromTitleTestCase(unittest.TestCase):
    def test_extracts_tail_label(self) -> None:
        self.assertEqual(
            pad._player_label_from_title("CC / 1234-5678 / Jacob"),
            "Jacob",
        )

    def test_returns_none_without_tail(self) -> None:
        self.assertIsNone(pad._player_label_from_title("CC / 1234-5678"))


class CreatorStaffFooterTestCase(unittest.TestCase):
    def test_manual_footer_when_no_player_id_in_title(self) -> None:
        with ExitStack() as stack:
            _enter_eligible(stack)
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / / @wywyrobro",
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_MANUAL)

    def test_eligible_footer(self) -> None:
        with ExitStack() as stack:
            _enter_eligible(stack)
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / 1234-5678 / Jacob",
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_AUTO)

    def test_no_recent_deposit_footer(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=False),
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / 1234-5678 / Jacob",
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_NO_RECENT_DEPOSIT)

    def test_recent_add_footer(self) -> None:
        with (
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True),
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True),
            patch.object(pad, "has_recent_add_command_in_chat", return_value=True),
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / 1234-5678 / Jacob",
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_RECENT_ADD)

    def test_manual_footer_when_not_auto_bound(self) -> None:
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=True
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=False,
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_MANUAL)

    def test_manual_footer_when_goods_and_services(self) -> None:
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=True
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                goods_or_services=True,
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_MANUAL)

    def test_manual_footer_when_auto_deposit_disabled(self) -> None:
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=False
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / 1234-5678 / Jacob",
            )
        self.assertIsNone(footer)

    def test_no_footer_when_toggle_off(self) -> None:
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=False
        ):
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_RT,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
            )
        self.assertIsNone(footer)

    def test_footer_for_clubgto_when_toggle_on(self) -> None:
        with ExitStack() as stack:
            _enter_eligible(stack)
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="GTO / 1234-5678 / Player",
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_AUTO)

    def test_append_preserves_body(self) -> None:
        body = "🔔 Venmo Payment Notification\n\nAmount: $50"
        with ExitStack() as stack:
            _enter_eligible(stack)
            out = pad.append_creator_club_staff_footer(
                body,
                club_id=CLUB_ID_CREATOR,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="CC / 1234-5678 / Jacob",
            )
        self.assertTrue(out.startswith(body))
        self.assertIn(pad.CREATOR_STAFF_FOOTER_AUTO, out)

    def test_append_unchanged_when_toggle_off(self) -> None:
        body = "🔔 Venmo Payment Notification"
        with patch.object(
            pad, "get_auto_deposit_on_payment_enabled", return_value=False
        ):
            out = pad.append_creator_club_staff_footer(
                body,
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
            )
        self.assertEqual(out, body)


if __name__ == "__main__":
    unittest.main()


class ManualAddAlreadyCreditedTestCase(unittest.IsolatedAsyncioTestCase):
    """Staff /added off a screenshot before the payment notification arrived."""

    def _base(self, stack: ExitStack, *, covered: bool) -> MagicMock:
        stack.enter_context(
            patch.object(pad, "get_auto_deposit_on_payment_enabled", return_value=True)
        )
        stack.enter_context(
            patch.object(pad, "has_recent_deposit_command_in_chat", return_value=True)
        )
        stack.enter_context(
            patch.object(pad, "has_recent_add_command_in_chat", return_value=False)
        )
        return stack.enter_context(
            patch.object(pad, "manual_add_covers_payment", return_value=covered)
        )

    def test_reason_when_manual_add_covers_payment(self) -> None:
        with ExitStack() as stack:
            mock_covers = self._base(stack, covered=True)
            reason = pad.auto_deposit_ineligible_reason(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="GTO / 8440-9623 / GS7755",
                amount_cents=30000,
                payment_method_slug="venmo",
                payment_id=6062,
            )
        self.assertEqual(reason, pad.SKIP_REASON_MANUAL_ADD)
        mock_covers.assert_called_once_with(
            telegram_chat_id=CHAT_ID,
            amount_cents=30000,
            payment_method_slug="venmo",
            payment_id=6062,
        )

    def test_no_amount_skips_the_check(self) -> None:
        with ExitStack() as stack:
            mock_covers = self._base(stack, covered=True)
            reason = pad.auto_deposit_ineligible_reason(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="GTO / 8440-9623 / GS7755",
            )
        self.assertIsNone(reason)
        mock_covers.assert_not_called()

    def test_footer_says_already_credited(self) -> None:
        with ExitStack() as stack:
            self._base(stack, covered=True)
            footer = pad.format_creator_club_staff_footer(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                auto_bound=True,
                group_title="GTO / 8440-9623 / GS7755",
                amount_cents=30000,
                payment_method_slug="venmo",
                payment_id=6062,
            )
        self.assertEqual(footer, pad.CREATOR_STAFF_FOOTER_MANUAL_ADD)

    async def test_skip_links_payment_and_never_chip_adds(self) -> None:
        with ExitStack() as stack:
            self._base(stack, covered=True)
            mock_run = stack.enter_context(
                patch.object(pad, "run_auto_chip_add", new_callable=AsyncMock)
            )
            mock_link = stack.enter_context(
                patch.object(pad, "link_payment_to_unmatched_staff_add")
            )
            mock_record = stack.enter_context(
                patch.object(pad, "record_auto_deposit_event")
            )
            stack.enter_context(patch.object(pad, "_close_unsent_chip_add"))
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                amount_cents=30000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=6062,
                group_title="GTO / 8440-9623 / GS7755",
            )
        mock_run.assert_not_awaited()
        mock_link.assert_called_once_with(
            telegram_chat_id=CHAT_ID,
            amount_cents=30000,
            payment_method_slug="venmo",
            payment_id=6062,
        )
        self.assertEqual(
            mock_record.call_args.kwargs["skip_reason"], pad.SKIP_REASON_MANUAL_ADD
        )

    async def test_runs_when_no_manual_add(self) -> None:
        with ExitStack() as stack:
            self._base(stack, covered=False)
            mock_run = stack.enter_context(
                patch.object(
                    pad,
                    "run_auto_chip_add",
                    new_callable=AsyncMock,
                    return_value=(False, "config_missing"),
                )
            )
            stack.enter_context(
                patch.object(
                    pad,
                    "_run_payment_chip_match_after_attempt",
                    new_callable=AsyncMock,
                )
            )
            stack.enter_context(patch.object(pad, "record_auto_deposit_event"))
            await pad.maybe_auto_deposit_from_payment(
                club_id=CLUB_ID_CLUBGTO,
                telegram_chat_id=CHAT_ID,
                amount_cents=30000,
                auto_bound=True,
                payment_method_slug="venmo",
                payment_id=6062,
                group_title="GTO / 8440-9623 / GS7755",
            )
        mock_run.assert_awaited_once()
