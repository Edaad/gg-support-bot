"""Tests for deposit/cashout update-age staleness and actor gating."""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram.ext import ConversationHandler

from bot.handlers import cashout as co
from bot.services.club import CashoutGate
from bot.handlers import deposit as dep
from bot.handlers import flow_staleness as fs


def _message_update(
    *,
    age_seconds: float,
    text: str = "40",
    chat_id: int = -1003978131309,
    user_id: int = 7516419496,
    chat_type: str = "supergroup",
):
    now = datetime.now(timezone.utc)
    msg_date = now - timedelta(seconds=age_seconds)
    chat = SimpleNamespace(id=chat_id, type=chat_type, title="GTO / 4523-7293 / Ashley")
    user = SimpleNamespace(id=user_id)
    message = SimpleNamespace(
        text=text,
        date=msg_date,
        reply_text=AsyncMock(),
        chat=chat,
    )
    return SimpleNamespace(
        message=message,
        effective_message=message,
        effective_chat=chat,
        effective_user=user,
    )


def _callback_update(*, age_seconds: float, chat_id: int = -1003978131309):
    now = datetime.now(timezone.utc)
    msg_date = now - timedelta(seconds=age_seconds)
    chat = SimpleNamespace(id=chat_id, type="supergroup")
    message = SimpleNamespace(chat=chat, date=msg_date, message_id=99)
    query = SimpleNamespace(
        data="dep:29",
        message=message,
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=7516419496),
        edit_message_text=AsyncMock(),
    )
    return SimpleNamespace(
        callback_query=query,
        effective_message=message,
        effective_chat=chat,
    )


class TestFlowStalenessHelpers(unittest.TestCase):
    def test_parse_deposit_amount(self):
        self.assertEqual(fs.parse_deposit_amount("40"), Decimal("40"))
        self.assertEqual(fs.parse_deposit_amount("$200"), Decimal("200"))
        self.assertEqual(fs.parse_deposit_amount("$ 200"), Decimal("200"))
        self.assertEqual(fs.parse_deposit_amount("1,000"), Decimal("1000"))
        self.assertEqual(fs.parse_deposit_amount("100.50"), Decimal("100.50"))
        self.assertIsNone(fs.parse_deposit_amount("0"))
        self.assertIsNone(fs.parse_deposit_amount("-5"))
        self.assertIsNone(fs.parse_deposit_amount("abc"))
        self.assertIsNone(fs.parse_deposit_amount("40 debit card"))

    def test_looks_like_amount(self):
        self.assertTrue(fs.looks_like_amount("40"))
        self.assertTrue(fs.looks_like_amount("$100.50"))
        self.assertTrue(fs.looks_like_amount("1,000"))
        self.assertFalse(fs.looks_like_amount("0"))
        self.assertFalse(fs.looks_like_amount("40 debit card"))
        self.assertFalse(fs.looks_like_amount("It keeps saying link expired"))
        self.assertFalse(fs.looks_like_amount("abc"))
        self.assertFalse(fs.looks_like_amount("TakeYourStack"))
        self.assertFalse(fs.looks_like_amount("alvareznico"))

    def test_amount_text_filter(self):
        amount_msg = SimpleNamespace(text="50")
        username_msg = SimpleNamespace(text="TakeYourStack")
        self.assertTrue(fs.AMOUNT_TEXT.filter(amount_msg))
        self.assertFalse(fs.AMOUNT_TEXT.filter(username_msg))

    def test_deposit_amount_actor_admin_initiated(self):
        ctx = SimpleNamespace(
            chat_data={
                "deposit_admin_initiated": True,
                "deposit_admin_user_id": 7516419496,
            }
        )
        self.assertTrue(
            fs.deposit_amount_actor_allowed(ctx, sender_id=8132930521, text="100")
        )
        self.assertTrue(
            fs.deposit_amount_actor_allowed(ctx, sender_id=8132930521, text="$200")
        )
        self.assertTrue(
            fs.deposit_amount_actor_allowed(ctx, sender_id=7516419496, text="100")
        )
        self.assertFalse(
            fs.deposit_amount_actor_allowed(
                ctx, sender_id=8132930521, text="It keeps saying link expired"
            )
        )

    def test_cashout_amount_actor_admin_initiated(self):
        ctx = SimpleNamespace(
            chat_data={
                "cashout_admin_initiated": True,
                "cashout_admin_user_id": 7516419496,
            }
        )
        self.assertTrue(
            fs.cashout_amount_actor_allowed(ctx, sender_id=8132930521, text="100")
        )
        self.assertFalse(
            fs.cashout_amount_actor_allowed(ctx, sender_id=7516419496, text="100")
        )

    def test_is_update_too_old_rejects_four_minute_backlog(self):
        update = _message_update(age_seconds=240)
        now = datetime.now(timezone.utc)
        self.assertTrue(fs.is_update_too_old(update, now=now))

    def test_is_update_too_old_accepts_deploy_window_command(self):
        update = _message_update(age_seconds=20)
        now = datetime.now(timezone.utc)
        self.assertFalse(fs.is_update_too_old(update, now=now))

    def test_is_update_too_old_respects_env_override(self):
        update = _message_update(age_seconds=90)
        now = datetime.now(timezone.utc)
        with patch.dict(os.environ, {"BOT_UPDATE_MAX_AGE_SECONDS": "120"}):
            self.assertFalse(fs.is_update_too_old(update, now=now))
        with patch.dict(os.environ, {"BOT_UPDATE_MAX_AGE_SECONDS": "60"}):
            self.assertTrue(fs.is_update_too_old(update, now=now))


class TestDepositEntryStaleness(unittest.IsolatedAsyncioTestCase):
    async def test_stale_deposit_entry_is_silent(self):
        update = _message_update(age_seconds=240, text="/deposit")
        context = SimpleNamespace(chat_data={}, user_data={})
        with patch.object(dep, "get_club_for_chat", return_value=4):
            result = await dep.deposit_entry(update, context)
        self.assertEqual(result, ConversationHandler.END)
        update.message.reply_text.assert_not_called()

    @patch.object(dep, "get_club_simple_mode", return_value=None)
    @patch.object(dep, "_cancel_deposit_reminder")
    @patch.object(dep, "update_group_name")
    @patch.object(
        dep,
        "_ask_deposit_amount",
        new_callable=AsyncMock,
        return_value=dep.DEPOSIT_AMOUNT,
    )
    @patch.object(dep, "get_club_allows_admin_commands", return_value=True)
    @patch.object(dep, "get_club_for_chat", return_value=4)
    @patch.object(dep, "ADMIN_USER_IDS", {7516419496})
    @patch.object(dep, "is_test_bot_worker", return_value=False)
    @patch.object(
        dep,
        "block_if_group_money_flow_active",
        new_callable=AsyncMock,
        return_value=False,
    )
    @patch.object(dep.popup_keyboard_svc, "prepare_flow_entry_keyboard")
    @patch.object(dep, "record_activity")
    @patch.object(dep, "_init_deposit_flow_session", return_value="session-test")
    @patch.object(dep, "_record_funnel_from_context")
    async def test_fresh_deposit_entry_still_starts(self, *_mocks):
        update = _message_update(age_seconds=20, text="/deposit")
        context = SimpleNamespace(chat_data={}, user_data={})
        result = await dep.deposit_entry(update, context)
        self.assertEqual(result, dep.DEPOSIT_AMOUNT)
        dep._ask_deposit_amount.assert_awaited_once()


class TestDepositAmountActorGating(unittest.IsolatedAsyncioTestCase):
    def _admin_context(self):
        return SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_chat_id": -1003978131309,
                "deposit_admin_initiated": True,
                "deposit_admin_user_id": 7516419496,
                "deposit_awaiting_amount": True,
            },
            user_data={},
        )

    async def test_group_chatter_is_silent(self):
        update = _message_update(
            age_seconds=5,
            text="It keeps saying link expired",
            user_id=8132930521,
        )
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_AMOUNT)
        update.message.reply_text.assert_not_called()

    @patch.object(
        dep, "filter_deposit_methods_for_chat", side_effect=lambda _cid, ms: ms
    )
    @patch.object(dep, "_prompt_deposit_methods", new_callable=AsyncMock)
    @patch.object(dep, "deposit_unions_for_chat", return_value=None)
    @patch.object(
        dep,
        "get_methods_for_amount",
        return_value=[{"id": 29, "slug": "applepay", "name": "Apple Pay"}],
    )
    async def test_admin_amount_accepted(self, *_mocks):
        update = _message_update(age_seconds=5, text="40", user_id=7516419496)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_CHOOSE)
        self.assertEqual(context.chat_data["deposit_amount"], Decimal("40"))
        self.assertNotIn("deposit_user_id", context.chat_data)

    @patch.object(dep, "ADMIN_USER_IDS", {7516419496})
    async def test_admin_invalid_amount_is_silent(self):
        update = _message_update(age_seconds=5, text="0", user_id=7516419496)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_AMOUNT)
        update.message.reply_text.assert_not_called()
        self.assertNotIn("deposit_amount", context.chat_data)

    @patch.object(
        dep, "filter_deposit_methods_for_chat", side_effect=lambda _cid, ms: ms
    )
    @patch.object(dep, "_prompt_deposit_methods", new_callable=AsyncMock)
    @patch.object(dep, "deposit_unions_for_chat", return_value=None)
    @patch.object(
        dep,
        "get_methods_for_amount",
        return_value=[{"id": 29, "slug": "applepay", "name": "Apple Pay"}],
    )
    async def test_customer_amount_accepted(self, *_mocks):
        update = _message_update(age_seconds=5, text="40", user_id=8132930521)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_CHOOSE)
        self.assertEqual(context.chat_data["deposit_amount"], Decimal("40"))
        self.assertEqual(context.chat_data["deposit_user_id"], 8132930521)

    @patch.object(
        dep, "filter_deposit_methods_for_chat", side_effect=lambda _cid, ms: ms
    )
    @patch.object(dep, "_prompt_deposit_methods", new_callable=AsyncMock)
    @patch.object(dep, "deposit_unions_for_chat", return_value=None)
    @patch.object(
        dep,
        "get_methods_for_amount",
        return_value=[{"id": 29, "slug": "applepay", "name": "Apple Pay"}],
    )
    async def test_customer_dollar_amount_accepted(self, *_mocks):
        update = _message_update(age_seconds=5, text="$200", user_id=8132930521)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_CHOOSE)
        self.assertEqual(context.chat_data["deposit_amount"], Decimal("200"))

    @patch.object(dep, "ADMIN_USER_IDS", {7516419496})
    async def test_customer_invalid_amount_gets_retry_message(self):
        context = SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_chat_id": -1003978131309,
                "deposit_user_id": 8132930521,
                "deposit_awaiting_amount": True,
            },
            user_data={},
        )
        update = _message_update(age_seconds=5, text="two hundred", user_id=8132930521)
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, dep.DEPOSIT_AMOUNT)
        update.message.reply_text.assert_awaited_once_with(
            fs.DEPOSIT_AMOUNT_INVALID_REPLY
        )
        self.assertNotIn("deposit_amount", context.chat_data)

    async def test_stale_amount_update_is_silent(self):
        update = _message_update(age_seconds=240, text="40", user_id=7516419496)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, ConversationHandler.END)
        update.message.reply_text.assert_not_called()

    @patch.object(
        dep, "filter_deposit_methods_for_chat", side_effect=lambda _cid, ms: ms
    )
    @patch.object(dep, "get_lowest_minimum", return_value=Decimal("50"))
    @patch.object(dep, "get_methods_for_amount", return_value=[])
    async def test_below_minimum_cancels_and_prompts_deposit_again(self, *_mocks):
        update = _message_update(age_seconds=5, text="20", user_id=8132930521)
        context = self._admin_context()
        result = await dep.deposit_amount_received(update, context)
        self.assertEqual(result, ConversationHandler.END)
        update.message.reply_text.assert_awaited_once_with(
            "Sorry! The minimum deposit amount is $50.00. "
            "Use /deposit again to start a new deposit."
        )
        self.assertNotIn("deposit_club_id", context.chat_data)
        self.assertNotIn("deposit_amount", context.chat_data)


class TestCashoutAmountActorGating(unittest.IsolatedAsyncioTestCase):
    def _admin_context(self):
        return SimpleNamespace(
            chat_data={
                "cashout_club_id": 4,
                "cashout_chat_id": -1003978131309,
                "cashout_admin_initiated": True,
                "cashout_admin_user_id": 7516419496,
            },
            user_data={},
        )

    async def test_admin_amount_is_silent(self):
        update = _message_update(age_seconds=5, text="40", user_id=7516419496)
        context = self._admin_context()
        result = await co.cashout_amount_received(update, context)
        self.assertEqual(result, co.CASHOUT_AMOUNT)
        update.message.reply_text.assert_not_called()
        self.assertNotIn("cashout_amount", context.chat_data)

    @patch.object(co, "check_cashout_gate", return_value=CashoutGate(True))
    @patch.object(co, "is_club_staff", return_value=False)
    @patch.object(co, "get_cashout_max_amount", return_value=None)
    @patch.object(
        co,
        "_show_method_keyboard",
        new_callable=AsyncMock,
        return_value=co.CASHOUT_CHOOSE,
    )
    async def test_customer_amount_accepted(self, *_mocks):
        update = _message_update(age_seconds=5, text="40", user_id=8132930521)
        context = self._admin_context()
        result = await co.cashout_amount_received(update, context)
        self.assertEqual(result, co.CASHOUT_CHOOSE)
        self.assertEqual(context.chat_data["cashout_amount"], Decimal("40"))
        self.assertEqual(context.chat_data["cashout_user_id"], 8132930521)


class TestCashoutSimpleMinAmount(unittest.IsolatedAsyncioTestCase):
    def _context(self):
        return SimpleNamespace(
            chat_data={
                "cashout_club_id": 4,
                "cashout_chat_id": -1003978131309,
                "cashout_user_id": 8132930521,
                "cashout_simple_data": {
                    "type": "text",
                    "text": "Minimum cashout is $50 for all methods",
                },
            },
            user_data={},
        )

    @patch.object(co, "get_cashout_max_amount", return_value=None)
    @patch.object(co, "get_lowest_minimum", return_value=Decimal("50"))
    @patch.object(co, "_send_simple_response", new_callable=AsyncMock)
    @patch.object(co, "record_activity")
    async def test_below_minimum_is_rejected(
        self, record_activity, send_simple, *_mocks
    ):
        update = _message_update(age_seconds=5, text="30", user_id=8132930521)
        context = self._context()
        result = await co.cashout_simple_amount_received(update, context)
        self.assertEqual(result, co.CASHOUT_SIMPLE_AMOUNT)
        update.message.reply_text.assert_awaited_once_with(
            "Sorry! The minimum cashout amount is $50.00."
        )
        send_simple.assert_not_awaited()
        record_activity.assert_not_called()

    @patch.object(co, "get_cashout_soft_limit", return_value=None)
    @patch.object(co, "get_cashout_max_amount", return_value=None)
    @patch.object(co, "get_lowest_minimum", return_value=Decimal("50"))
    @patch.object(co, "_send_simple_response", new_callable=AsyncMock)
    @patch.object(co, "record_activity")
    @patch.object(co, "_cleanup")
    async def test_at_minimum_is_accepted(
        self, _cleanup, record_activity, send_simple, *_mocks
    ):
        update = _message_update(age_seconds=5, text="50", user_id=8132930521)
        context = self._context()
        result = await co.cashout_simple_amount_received(update, context)
        self.assertEqual(result, ConversationHandler.END)
        send_simple.assert_awaited_once()
        record_activity.assert_called_once()
        update.message.reply_text.assert_not_called()


class TestFlowCallbackStaleness(unittest.TestCase):
    def test_active_deposit_callback_ignores_message_age(self):
        update = _callback_update(age_seconds=240)
        context = SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_amount": Decimal("40"),
                "deposit_flow_message_ids": {99},
            },
            user_data={},
        )
        self.assertFalse(
            fs.is_flow_callback_stale(
                update, context, flow="deposit", handler="deposit_method_chosen"
            )
        )

    def test_orphan_deposit_callback_rejected_with_active_session(self):
        update = _callback_update(age_seconds=5)
        context = SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_amount": Decimal("40"),
                "deposit_flow_message_ids": {100},
            },
            user_data={},
        )
        self.assertTrue(
            fs.is_flow_callback_stale(
                update, context, flow="deposit", handler="deposit_method_chosen"
            )
        )

    def test_inactive_deposit_callback_uses_age_gate(self):
        update = _callback_update(age_seconds=240)
        context = SimpleNamespace(chat_data={}, user_data={})
        now = datetime.now(timezone.utc)
        self.assertTrue(
            fs.is_flow_callback_stale(
                update,
                context,
                flow="deposit",
                handler="deposit_method_chosen",
                now=now,
            )
        )


class TestDepositCallbackStaleness(unittest.IsolatedAsyncioTestCase):
    @patch.object(
        dep,
        "get_method_by_id",
        return_value={
            "id": 29,
            "name": "Cash App",
            "slug": "cashapp",
            "has_sub_options": False,
            "tracks_manual_requests": False,
        },
    )
    @patch.object(
        dep,
        "_run_normal_deposit_from_choice",
        new_callable=AsyncMock,
        return_value=ConversationHandler.END,
    )
    async def test_orphan_method_callback_rejected(self, *_mocks):
        update = _callback_update(age_seconds=240)
        context = SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_amount": Decimal("40"),
                "deposit_flow_message_ids": {100},
            },
            user_data={},
        )
        result = await dep.deposit_method_chosen(update, context)
        self.assertEqual(result, ConversationHandler.END)
        update.callback_query.answer.assert_awaited_once()
        self.assertIn(
            "expired", update.callback_query.answer.await_args.args[0].lower()
        )
        dep._run_normal_deposit_from_choice.assert_not_awaited()

    @patch.object(dep, "is_deposit_method_allowed_for_chat", return_value=True)
    @patch.object(dep, "is_chat_method_bound", return_value=True)
    @patch.object(dep, "bind_mode_for_method", return_value=None)
    @patch.object(
        dep,
        "get_method_by_id",
        return_value={
            "id": 29,
            "name": "Cash App",
            "slug": "cashapp",
            "has_sub_options": False,
            "tracks_manual_requests": False,
        },
    )
    @patch.object(
        dep,
        "_run_normal_deposit_from_choice",
        new_callable=AsyncMock,
        return_value=ConversationHandler.END,
    )
    async def test_current_session_method_callback_accepted(self, *_mocks):
        update = _callback_update(age_seconds=240)
        context = SimpleNamespace(
            chat_data={
                "deposit_club_id": 4,
                "deposit_amount": Decimal("40"),
                "deposit_flow_message_ids": {99},
            },
            user_data={},
        )
        await dep.deposit_method_chosen(update, context)
        dep._run_normal_deposit_from_choice.assert_awaited_once()
        update.callback_query.answer.assert_awaited()


if __name__ == "__main__":
    unittest.main()
