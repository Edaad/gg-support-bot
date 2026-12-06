"""Per-method cashout cooldown: methods with applies_cashout_cooldown off skip it."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telegram.ext import ConversationHandler

from bot.handlers import cashout as co
from bot.services import club as club_svc
from bot.services.club import CashoutGate

VENMO = {"id": 1, "name": "Venmo", "slug": "venmo", "applies_cashout_cooldown": True}
CRYPTO = {
    "id": 2,
    "name": "Crypto",
    "slug": "crypto",
    "applies_cashout_cooldown": False,
}


def _settings(*, cooldown=True, hours=False):
    return {
        "cooldown_enabled": cooldown,
        "cooldown_hours": 24,
        "hours_enabled": hours,
        "hours_start": "08:00",
        "hours_end": "23:00",
    }


def _in_cooldown():
    return datetime.now(timezone.utc) - timedelta(hours=1)


class CheckCashoutGateTests(unittest.TestCase):
    def _gate(self, *, exempt, allow=True, last=None, cooldown=True):
        with (
            patch.object(
                club_svc,
                "get_cooldown_settings",
                return_value=_settings(cooldown=cooldown),
            ),
            patch.object(club_svc, "check_and_consume_bypass", return_value=None),
            patch.object(
                club_svc,
                "get_last_activity",
                return_value=_in_cooldown() if last is None else last,
            ),
            patch.object(
                club_svc, "has_cooldown_exempt_cashout_methods", return_value=exempt
            ),
        ):
            return club_svc.check_cashout_gate(1, -100, allow_exempt_methods=allow)

    def test_cooldown_without_exempt_methods_denies(self):
        gate = self._gate(exempt=False)
        self.assertFalse(gate.eligible)
        self.assertIn("must wait", gate.message)

    def test_cooldown_with_exempt_methods_continues_with_denial_kept(self):
        gate = self._gate(exempt=True)
        self.assertTrue(gate.eligible)
        self.assertIsNone(gate.message)
        self.assertIn("must wait", gate.cooldown_denial)

    def test_no_method_picker_ignores_exempt_methods(self):
        gate = self._gate(exempt=True, allow=False)
        self.assertFalse(gate.eligible)

    def test_cooldown_passed_has_no_denial(self):
        old = datetime.now(timezone.utc) - timedelta(hours=30)
        gate = self._gate(exempt=True, last=old)
        self.assertTrue(gate.eligible)
        self.assertIsNone(gate.cooldown_denial)

    def test_cooldown_off_has_no_denial(self):
        gate = self._gate(exempt=False, cooldown=False)
        self.assertTrue(gate.eligible)
        self.assertIsNone(gate.cooldown_denial)

    def test_legacy_eligibility_still_denies_with_exempt_methods(self):
        with (
            patch.object(club_svc, "get_cooldown_settings", return_value=_settings()),
            patch.object(club_svc, "check_and_consume_bypass", return_value=None),
            patch.object(club_svc, "get_last_activity", return_value=_in_cooldown()),
            patch.object(
                club_svc, "has_cooldown_exempt_cashout_methods", return_value=True
            ),
        ):
            ok, msg = club_svc.check_cashout_eligibility(1, -100)
        self.assertFalse(ok)
        self.assertIn("must wait", msg)


class HasCooldownExemptMethodsTests(unittest.TestCase):
    def test_true_when_exempt_method_visible(self):
        with (
            patch.object(club_svc, "get_club_simple_mode", return_value=None),
            patch.object(
                club_svc, "get_methods_for_amount", return_value=[VENMO, CRYPTO]
            ),
            patch(
                "bot.services.deposit_method_access.filter_cashout_methods_for_chat",
                side_effect=lambda chat_id, methods: list(methods),
            ) as visible,
        ):
            self.assertTrue(club_svc.has_cooldown_exempt_cashout_methods(1, -100))
        self.assertEqual(visible.call_args.args[1], [CRYPTO])

    def test_false_when_exempt_method_hidden_for_group(self):
        """Crypto cashout stays hidden until the group has a crypto deposit."""
        with (
            patch.object(club_svc, "get_club_simple_mode", return_value=None),
            patch.object(
                club_svc, "get_methods_for_amount", return_value=[VENMO, CRYPTO]
            ),
            patch(
                "bot.services.deposit_method_access.filter_cashout_methods_for_chat",
                return_value=[],
            ),
        ):
            self.assertFalse(club_svc.has_cooldown_exempt_cashout_methods(1, -100))

    def test_false_when_every_method_follows_cooldown(self):
        with (
            patch.object(club_svc, "get_club_simple_mode", return_value=None),
            patch.object(club_svc, "get_methods_for_amount", return_value=[VENMO]),
        ):
            self.assertFalse(club_svc.has_cooldown_exempt_cashout_methods(1, -100))

    def test_false_in_simple_mode(self):
        with (
            patch.object(club_svc, "get_club_simple_mode", return_value={"x": 1}),
            patch.object(club_svc, "get_methods_for_amount") as methods,
        ):
            self.assertFalse(club_svc.has_cooldown_exempt_cashout_methods(1, -100))
        methods.assert_not_called()

    def test_errors_fail_closed(self):
        with patch.object(
            club_svc, "get_club_simple_mode", side_effect=RuntimeError("db down")
        ):
            self.assertFalse(club_svc.has_cooldown_exempt_cashout_methods(1, -100))


class PopupKeyboardExemptTests(unittest.TestCase):
    def _shown(self, exempt):
        with (
            patch.object(club_svc, "has_permanent_cashout_bypass", return_value=False),
            patch.object(club_svc, "get_cooldown_settings", return_value=_settings()),
            patch.object(club_svc, "get_last_activity", return_value=_in_cooldown()),
            patch.object(
                club_svc, "has_cooldown_exempt_cashout_methods", return_value=exempt
            ),
        ):
            return club_svc.cashout_shown_on_popup_keyboard(1, -100)

    def test_in_cooldown_with_exempt_methods_shows_cashout(self):
        self.assertTrue(self._shown(True))

    def test_in_cooldown_without_exempt_methods_hides_cashout(self):
        self.assertFalse(self._shown(False))


def _ctx(chat_data):
    return SimpleNamespace(chat_data=chat_data, job_queue=None)


def _message_update(chat_id=-100):
    message = MagicMock()
    message.reply_text = AsyncMock(return_value=SimpleNamespace(message_id=9))
    return SimpleNamespace(
        message=message,
        callback_query=None,
        effective_chat=SimpleNamespace(id=chat_id),
    )


class MethodKeyboardTests(unittest.IsolatedAsyncioTestCase):
    def _chat_data(self, denial):
        data = {
            "cashout_club_id": 1,
            "cashout_chat_id": -100,
            "cashout_amount": Decimal("100"),
            "cashout_selected": [],
            "cashout_multi": False,
        }
        if denial:
            data["cashout_cooldown_denial"] = denial
        return data

    async def _show(self, denial, methods):
        update = _message_update()
        context = _ctx(self._chat_data(denial))
        with (
            patch.object(co, "get_methods_for_amount", return_value=methods),
            patch.object(
                co,
                "filter_cashout_methods_for_chat",
                side_effect=lambda chat_id, ms: list(ms),
            ),
            patch.object(co, "get_lowest_minimum", return_value=None),
            patch.object(co, "register_flow_callback_message"),
            patch.object(co, "_cleanup_after_flow") as cleanup,
        ):
            result = await co._show_method_keyboard(update, context, first_pick=True)
        return result, update.message.reply_text, cleanup

    @staticmethod
    def _button_ids(reply):
        markup = reply.call_args.kwargs["reply_markup"]
        return [b.callback_data for row in markup.inline_keyboard for b in row]

    async def test_no_cooldown_offers_every_method(self):
        result, reply, _ = await self._show(None, [VENMO, CRYPTO])
        self.assertEqual(result, co.CASHOUT_CHOOSE)
        self.assertEqual(self._button_ids(reply), ["co:1", "co:2"])

    async def test_cooldown_offers_only_exempt_methods(self):
        result, reply, _ = await self._show("wait!", [VENMO, CRYPTO])
        self.assertEqual(result, co.CASHOUT_CHOOSE)
        self.assertEqual(self._button_ids(reply), ["co:2"])

    async def test_cooldown_with_only_cooldown_methods_sends_denial(self):
        result, reply, cleanup = await self._show("wait!", [VENMO])
        self.assertEqual(result, ConversationHandler.END)
        reply.assert_awaited_once_with("wait!")
        cleanup.assert_called_once()


class MethodChosenDuringCooldownTests(unittest.IsolatedAsyncioTestCase):
    async def test_cooldown_method_pick_is_refused(self):
        query = MagicMock()
        query.data = "co:1"
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message = SimpleNamespace(chat=SimpleNamespace(id=-100))
        update = SimpleNamespace(callback_query=query)
        context = _ctx({"cashout_cooldown_denial": "wait!"})
        with (
            patch.object(
                co, "handle_stale_flow_callback", new=AsyncMock(return_value=False)
            ),
            patch.object(co, "get_method_by_id", return_value=VENMO),
            patch.object(co, "is_cashout_method_allowed_for_chat", return_value=True),
            patch.object(co, "_cleanup_after_flow") as cleanup,
        ):
            result = await co.cashout_method_chosen(update, context)
        self.assertEqual(result, ConversationHandler.END)
        query.edit_message_text.assert_awaited_once_with("wait!")
        cleanup.assert_called_once()


class AutoEligibleMethodsTests(unittest.TestCase):
    def test_cooldown_keeps_only_exempt_automatable_methods(self):
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=-100))
        context = _ctx({"cashout_cooldown_denial": "wait!"})
        with (
            patch.object(co, "get_methods_for_amount", return_value=[VENMO, CRYPTO]),
            patch.object(
                co,
                "filter_cashout_methods_for_chat",
                side_effect=lambda chat_id, ms: list(ms),
            ),
        ):
            result = co._auto_eligible_methods(update, context, 1, Decimal("100"))
        self.assertEqual([m["id"] for m in result], [2])


class GateCashoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_stores_denial_when_exempt_methods_let_flow_continue(self):
        message = MagicMock()
        message.reply_text = AsyncMock()
        context = _ctx({})
        gate = CashoutGate(True, None, "wait!")
        with patch.object(co, "check_cashout_gate", return_value=gate) as check:
            ok = await co._gate_cashout(message, context, 1, -100)
        self.assertTrue(ok)
        self.assertEqual(context.chat_data["cashout_cooldown_denial"], "wait!")
        message.reply_text.assert_not_called()
        self.assertTrue(check.call_args.kwargs["allow_exempt_methods"])

    async def test_denied_replies_and_stops(self):
        message = MagicMock()
        message.reply_text = AsyncMock()
        context = _ctx({})
        with patch.object(
            co, "check_cashout_gate", return_value=CashoutGate(False, "wait!")
        ):
            ok = await co._gate_cashout(message, context, 1, -100, has_methods=False)
        self.assertFalse(ok)
        message.reply_text.assert_awaited_once_with("wait!")
        self.assertNotIn("cashout_cooldown_denial", context.chat_data)


if __name__ == "__main__":
    unittest.main()
