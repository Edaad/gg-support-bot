"""Tests for automated cashout: handle validation, claim union override, and
the /cashout mode-precedence (simple > auto > canned)."""

from __future__ import annotations

import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bot.services import cashout_handle_validation as cv
from bot.services import cashout_previous_tags as prev
from bot.services import clubgg_deposit_api as api
from bot.handlers import cashout as co
from bot.services.club import CashoutGate


class HandleValidationTests(unittest.TestCase):
    def test_venmo_accepts_handle_and_link(self):
        # A bare handle is stored as the payment link it maps to.
        self.assertEqual(
            cv.validate_cashout_handle("venmo", "@John_Doe"),
            "https://venmo.com/u/john_doe",
        )
        self.assertEqual(
            cv.validate_cashout_handle("venmo", "my venmo is @jane."),
            "https://venmo.com/u/jane",
        )
        self.assertEqual(
            cv.validate_cashout_handle("venmo", "pay https://venmo.com/u/jane"),
            "https://venmo.com/u/jane",
        )

    def test_venmo_payout_as_link(self):
        for stored, expected in [
            ("@John-Doe", "https://venmo.com/u/john-doe"),
            ("  @jane. ", "https://venmo.com/u/jane"),
            ("https://venmo.com/u/jane", "https://venmo.com/u/jane"),
            ("https://account.venmo.com/u/jane", "https://account.venmo.com/u/jane"),
            ("john@gmail.com", "john@gmail.com"),
            ("johnny", "johnny"),
            ("", ""),
        ]:
            with self.subTest(stored=stored):
                self.assertEqual(cv.venmo_payout_as_link(stored), expected)
        self.assertIsNone(cv.venmo_payout_as_link(None))

    def test_venmo_link_is_recorded_whole(self):
        # The link is the destination, not a wrapper to pull a handle out of.
        for sent, expected in [
            ("https://venmo.com/u/John-Doe", "https://venmo.com/u/John-Doe"),
            ("venmo.com/u/jane", "https://venmo.com/u/jane"),
            ("https://account.venmo.com/u/jane", "https://account.venmo.com/u/jane"),
            ("https://venmo.com/u/jane?txn=pay", "https://venmo.com/u/jane?txn=pay"),
            ("here: https://venmo.com/u/jane.", "https://venmo.com/u/jane"),
        ]:
            with self.subTest(sent=sent):
                self.assertEqual(cv.validate_cashout_handle("venmo", sent), expected)

    def test_venmo_rejects_bare_word(self):
        self.assertIsNone(cv.validate_cashout_handle("venmo", "my venmo is john"))

    def test_venmo_rejects_lookalike_domain(self):
        self.assertIsNone(cv.validate_cashout_handle("venmo", "fakevenmo.com/jane"))

    def test_cashapp_accepts_tag_and_link(self):
        self.assertEqual(cv.validate_cashout_handle("cashapp", "$Johnny"), "$johnny")
        self.assertEqual(
            cv.validate_cashout_handle("cashapp", "https://cash.app/$jane"),
            "https://cash.app/$jane",
        )

    def test_cashapp_link_is_recorded_whole(self):
        self.assertEqual(
            cv.validate_cashout_handle("cashapp", "cash.app/$Jane"),
            "https://cash.app/$Jane",
        )

    def test_cashapp_rejects_bare_word(self):
        self.assertIsNone(cv.validate_cashout_handle("cashapp", "cashapp john"))

    def test_zelle_accepts_phone_and_email(self):
        self.assertEqual(
            cv.validate_cashout_handle("zelle", "555-123-4567"), "5551234567"
        )
        self.assertEqual(
            cv.validate_cashout_handle("zelle", "Me@Example.com"), "me@example.com"
        )

    def test_zelle_rejects_prose(self):
        self.assertIsNone(cv.validate_cashout_handle("zelle", "please call me"))

    def test_crypto_accepts_address_tokens(self):
        self.assertEqual(
            cv.validate_cashout_handle("crypto", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"),
            "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",
        )
        # ETH addresses are case-sensitive (checksum) — preserved.
        self.assertEqual(
            cv.validate_cashout_handle(
                "crypto", "0x52908400098527886E0F7030069857D2E4169EE7"
            ),
            "0x52908400098527886E0F7030069857D2E4169EE7",
        )

    def test_crypto_rejects_sentence(self):
        self.assertIsNone(cv.validate_cashout_handle("crypto", "send it here please"))

    def test_paypal_accepts_email_and_link(self):
        self.assertEqual(
            cv.validate_cashout_handle("paypal", "me@example.com"), "me@example.com"
        )
        self.assertEqual(
            cv.validate_cashout_handle("paypal", "https://paypal.me/john"),
            "https://paypal.me/john",
        )
        self.assertEqual(
            cv.validate_cashout_handle("paypal", "paypal.me/John"),
            "https://paypal.me/John",
        )
        # The share link PayPal gives players today, not just the legacy short one.
        self.assertEqual(
            cv.validate_cashout_handle(
                "paypal", "https://www.paypal.com/paypalme/John"
            ),
            "https://www.paypal.com/paypalme/John",
        )

    def test_paypal_prefers_the_link_over_an_email(self):
        self.assertEqual(
            cv.validate_cashout_handle("paypal", "me@example.com or paypal.me/john"),
            "https://paypal.me/john",
        )

    def test_unsupported_slug(self):
        self.assertFalse(cv.supported_cashout_slug("stripe"))
        self.assertIsNone(cv.validate_cashout_handle("stripe", "anything"))
        self.assertTrue(cv.supported_cashout_slug("venmo"))


class RunAutoClaimUnionOverrideTests(unittest.IsolatedAsyncioTestCase):
    async def _run(self, union):
        cfg = SimpleNamespace(timeout_sec=5)
        with (
            patch.object(api, "load_config", return_value=cfg),
            patch.object(api, "get_auto_claim_enabled", return_value=True),
            patch.object(
                api, "get_club_by_id", return_value=SimpleNamespace(name="Round Table")
            ),
            patch.object(
                api, "_health_ok", new=AsyncMock(return_value=(False, "down"))
            ),
        ):
            return await api.run_auto_claim(
                club_id=2,
                chat_id=-100,
                job_id=0,
                amount=Decimal("100"),
                group_title="RT AT / 2427-3267 / Samin",
                union_shorthand=union,
                request_id="auto-cashout-test",
            )

    async def test_at_override_maps_to_aces_table(self):
        outcome = await self._run("AT")
        self.assertEqual(outcome.status, "no_machine")
        self.assertEqual(outcome.clubgg_club, "Aces Table")

    async def test_rt_override_maps_to_round_table(self):
        outcome = await self._run("RT")
        self.assertEqual(outcome.status, "no_machine")
        self.assertEqual(outcome.clubgg_club, "Round Table")


def _make_update(user_id=555):
    message = SimpleNamespace(reply_text=AsyncMock())
    chat = SimpleNamespace(id=-1001, type="supergroup", title="RT / 1-2 / P")
    user = SimpleNamespace(id=user_id)
    return SimpleNamespace(
        effective_message=message,
        effective_chat=chat,
        effective_user=user,
        message=message,
    )


class CashoutModePrecedenceTests(unittest.IsolatedAsyncioTestCase):
    def _ctx(self):
        return SimpleNamespace(chat_data={}, user_data={}, job_queue=None)

    async def _entry(self, *, simple, auto, max_amt=None, soft=None):
        update = _make_update()
        context = self._ctx()
        patches = [
            patch.object(
                co,
                "block_if_group_money_flow_active",
                new=AsyncMock(return_value=False),
            ),
            patch.object(co, "is_update_too_old", return_value=False),
            patch.object(co, "get_club_for_chat", return_value=7),
            patch.object(co, "update_group_name", return_value=None),
            patch.object(co, "is_club_staff", return_value=False),
            patch.object(co, "check_cashout_gate", return_value=CashoutGate(True)),
            patch.object(co, "mark_active_flow", return_value=None),
            patch.object(co, "get_club_allows_multi_cashout", return_value=False),
            patch.object(co, "_cashout_amount_prompt_kwargs", return_value={}),
            patch.object(co, "record_activity", return_value=None),
            patch.object(co, "_cleanup_after_flow", return_value=None),
            patch.object(co, "_send_simple_response", new=AsyncMock()),
            patch.object(co, "get_auto_cashout_enabled", return_value=auto),
            patch.object(co, "get_cashout_max_amount", return_value=max_amt),
            patch.object(co, "get_cashout_soft_limit", return_value=soft),
            patch.object(
                co,
                "get_club_simple_mode",
                return_value=({"response_type": "text"} if simple else None),
            ),
            patch.object(co.popup_keyboard_svc, "prepare_flow_entry_keyboard"),
            patch.object(
                co.popup_keyboard_svc, "pop_strip_reply_markup", return_value=None
            ),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        state = await co.cashout_entry(update, context)
        return state, context

    async def test_auto_on_returns_auto_amount(self):
        state, context = await self._entry(simple=False, auto=True)
        self.assertEqual(state, co.CASHOUT_AUTO_AMOUNT)
        self.assertTrue(context.chat_data.get("cashout_auto"))

    async def test_auto_off_returns_regular_amount(self):
        state, context = await self._entry(simple=False, auto=False)
        self.assertEqual(state, co.CASHOUT_AMOUNT)
        self.assertNotIn("cashout_auto", context.chat_data)

    async def test_simple_mode_wins_over_auto(self):
        # simple on + auto on, no max/soft -> simple immediate response + END
        from telegram.ext import ConversationHandler

        state, context = await self._entry(simple=True, auto=True)
        self.assertEqual(state, ConversationHandler.END)
        self.assertNotIn("cashout_auto", context.chat_data)


class HandleFormatHintTests(unittest.IsolatedAsyncioTestCase):
    def _update(self, text, user_id=555):
        message = SimpleNamespace(text=text, reply_text=AsyncMock())
        return SimpleNamespace(
            message=message,
            effective_user=SimpleNamespace(id=user_id),
            effective_chat=SimpleNamespace(id=-100),
        )

    def _ctx(self, slug):
        return SimpleNamespace(
            chat_data={
                "cashout_user_id": 555,
                "cashout_current_method": {"slug": slug, "name": slug},
            }
        )

    async def _receive(self, slug, text):
        update = self._update(text)
        context = self._ctx(slug)
        with (
            patch.object(co, "is_update_too_old", return_value=False),
            patch("bot.services.support_group_idle_episode.mark_expected_flow_input"),
            patch.object(co, "_auto_escalate", new=AsyncMock()) as escalate,
            patch.object(co, "_auto_run_claim", new=AsyncMock()) as claim,
        ):
            state = await co.cashout_auto_handle_received(update, context)
        return state, context, update, escalate, claim

    async def test_bad_venmo_stays_and_shows_example(self):
        state, _context, update, escalate, claim = await self._receive(
            "venmo", "john doe"
        )
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)
        escalate.assert_not_awaited()
        claim.assert_not_awaited()
        sent = update.message.reply_text.await_args.args[0]
        self.assertEqual(
            sent,
            "This doesn't look like a proper Venmo tag or link.\n"
            "@sadib-ahmad — this is what your Venmo tag should look like",
        )

    async def test_bad_cashapp_stays_and_shows_example(self):
        state, _context, update, escalate, claim = await self._receive(
            "cashapp", "not a tag"
        )
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)
        escalate.assert_not_awaited()
        claim.assert_not_awaited()
        sent = update.message.reply_text.await_args.args[0]
        self.assertIn("$sadib-ahmad", sent)
        self.assertIn("Cash App tag or link", sent)

    async def test_venmo_link_still_claims(self):
        state, context, update, escalate, claim = await self._receive(
            "venmo", "https://venmo.com/u/jane"
        )
        claim.assert_awaited_once()
        escalate.assert_not_awaited()
        update.message.reply_text.assert_not_awaited()
        self.assertEqual(
            context.chat_data["cashout_auto_payout_details"],
            "https://venmo.com/u/jane",
        )
        self.assertIs(state, claim.return_value)

    async def test_cashapp_tag_still_claims(self):
        _state, context, update, escalate, claim = await self._receive(
            "cashapp", "send to $Johnny"
        )
        claim.assert_awaited_once()
        escalate.assert_not_awaited()
        update.message.reply_text.assert_not_awaited()
        self.assertEqual(context.chat_data["cashout_auto_payout_details"], "$johnny")

    async def test_bad_zelle_still_escalates(self):
        state, _context, update, escalate, _claim = await self._receive(
            "zelle", "please call me"
        )
        escalate.assert_awaited_once()
        update.message.reply_text.assert_not_awaited()
        self.assertIs(state, escalate.return_value)


class AutoCashoutConfirmationTests(unittest.TestCase):
    def test_within_hours_says_shortly(self):
        self.assertEqual(
            co._auto_cashout_confirmation(2000, "Venmo"),
            "Your cashout of $2000 via Venmo is being processed. "
            "You'll receive it shortly!",
        )

    def test_outside_hours_says_processed_during_business_hours(self):
        self.assertEqual(
            co._auto_cashout_confirmation(2000, "Venmo", hours_range="8 AM - 11 PM"),
            "Your cashout of $2000 via Venmo will be processed "
            "during business hours (8 AM - 11 PM EST).",
        )


class PreviousTagTests(unittest.TestCase):
    def test_newest_valid_tag_wins_and_duplicates_collapse(self):
        tags = prev.distinct_valid_tags(
            ["please use @Jane", "not a tag", "@jane", "@other"],
            "venmo",
        )
        self.assertEqual(
            tags, ["https://venmo.com/u/jane", "https://venmo.com/u/other"]
        )

    def test_long_address_button_keeps_both_ends(self):
        tag = "0x" + ("a" * 80)
        label = co._tag_button_label(tag)
        self.assertLessEqual(len(label), 64)
        self.assertTrue(label.startswith(tag[:28]))
        self.assertTrue(label.endswith(tag[-35:]))


class PreviousTagStepTests(unittest.IsolatedAsyncioTestCase):
    def _query(self):
        message = SimpleNamespace(
            message_id=10,
            chat=SimpleNamespace(id=-100, send_message=AsyncMock()),
        )
        query = SimpleNamespace(
            data="",
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
            message=message,
        )
        update = SimpleNamespace(
            callback_query=query,
            effective_user=SimpleNamespace(id=555),
            effective_chat=SimpleNamespace(id=-100),
        )
        context = SimpleNamespace(
            chat_data={
                "cashout_club_id": 1,
                "cashout_chat_id": -100,
                "cashout_current_method": {"id": 7, "slug": "venmo", "name": "Venmo"},
                "cashout_payment_sub_option_id": None,
                "cashout_method_display_name": "Venmo",
            }
        )
        return update, context

    async def test_no_history_asks_for_a_typed_tag(self):
        update, context = self._query()
        with patch(
            "bot.services.cashout_previous_tags.list_previous_cashout_tags",
            return_value=[],
        ):
            state = await co._auto_continue_after_method(
                update.callback_query, context, slug="venmo", asset=None
            )
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)
        update.callback_query.edit_message_text.assert_awaited_once_with(
            "Cashout method: Venmo"
        )
        text = update.callback_query.message.chat.send_message.await_args.args[0]
        self.assertIn("Venmo @username", text)
        self.assertNotIn("cashout_auto_previous_tags", context.chat_data)

    async def test_history_shows_tags_then_new_tag(self):
        update, context = self._query()
        with patch(
            "bot.services.cashout_previous_tags.list_previous_cashout_tags",
            return_value=["@jane", "@other"],
        ) as lookup:
            state = await co._auto_continue_after_method(
                update.callback_query, context, slug="venmo", asset=None
            )
        self.assertEqual(state, co.CASHOUT_AUTO_PREVIOUS)
        lookup.assert_called_once_with(
            club_id=1,
            chat_id=-100,
            method_id=7,
            sub_option_id=None,
            slug="venmo",
        )
        update.callback_query.edit_message_text.assert_awaited_once_with(
            "Cashout method: Venmo"
        )
        send = update.callback_query.message.chat.send_message.await_args
        self.assertEqual(send.args[0], "Choose a previous tag, or type a new one.")
        markup = send.kwargs["reply_markup"]
        labels = [row[0].text for row in markup.inline_keyboard]
        callbacks = [row[0].callback_data for row in markup.inline_keyboard]
        self.assertEqual(labels, ["@jane", "@other", "New tag"])
        self.assertEqual(callbacks, ["coautoprev:0", "coautoprev:1", "coautoprev:new"])

    async def test_lookup_failure_falls_through_to_typing(self):
        update, context = self._query()
        with patch(
            "bot.services.cashout_previous_tags.list_previous_cashout_tags",
            side_effect=RuntimeError("db down"),
        ):
            state = await co._auto_continue_after_method(
                update.callback_query, context, slug="venmo", asset=None
            )
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)

    async def test_new_tag_asks_them_to_type(self):
        update, context = self._query()
        update.callback_query.data = "coautoprev:new"
        context.chat_data["cashout_auto_previous_tags"] = ["@jane"]
        context.chat_data["cashout_auto_asset"] = None
        with patch.object(
            co, "handle_stale_flow_callback", new=AsyncMock(return_value=False)
        ):
            state = await co.cashout_auto_previous_chosen(update, context)
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)
        text = update.callback_query.edit_message_text.await_args.args[0]
        self.assertIn("Venmo @username", text)
        self.assertNotIn("cashout_auto_previous_tags", context.chat_data)

    async def test_chosen_tag_is_used_for_the_claim(self):
        update, context = self._query()
        update.callback_query.data = "coautoprev:0"
        context.chat_data["cashout_auto_previous_tags"] = ["@jane", "@other"]
        with (
            patch.object(
                co, "handle_stale_flow_callback", new=AsyncMock(return_value=False)
            ),
            patch.object(
                co,
                "_auto_run_claim",
                new=AsyncMock(return_value=co.ConversationHandler.END),
            ) as claim,
        ):
            state = await co.cashout_auto_previous_chosen(update, context)
        claim.assert_awaited_once()
        self.assertEqual(
            context.chat_data["cashout_auto_payout_details"], "https://venmo.com/u/jane"
        )
        self.assertEqual(
            update.callback_query.edit_message_text.await_args.args[0],
            "Using https://venmo.com/u/jane.",
        )
        self.assertIs(state, claim.return_value)

    async def test_crypto_coin_is_passed_to_the_lookup(self):
        update, context = self._query()
        context.chat_data["cashout_current_method"] = {
            "id": 9,
            "slug": "crypto",
            "name": "Crypto",
        }
        context.chat_data["cashout_payment_sub_option_id"] = 42
        context.chat_data["cashout_method_display_name"] = "Crypto \u2014 ETH"
        with patch(
            "bot.services.cashout_previous_tags.list_previous_cashout_tags",
            return_value=[],
        ) as lookup:
            await co._auto_continue_after_method(
                update.callback_query, context, slug="crypto", asset="ETH"
            )
        lookup.assert_called_once_with(
            club_id=1,
            chat_id=-100,
            method_id=9,
            sub_option_id=42,
            slug="crypto",
        )
        # The picked coin stays visible in the chat for staff after an escalation.
        update.callback_query.edit_message_text.assert_awaited_once_with(
            "Cashout method: Crypto \u2014 ETH"
        )
        text = update.callback_query.message.chat.send_message.await_args.args[0]
        self.assertIn("ETH wallet address", text)


class TypedTagAtPreviousStepTests(unittest.IsolatedAsyncioTestCase):
    ADDRESS = "0x0649A3FcD37dF70D8e243AF773Ec5c7cf24002e4"

    async def _type(self, text, *, slug="crypto", user_id=555):
        message = SimpleNamespace(text=text, chat_id=-100, reply_text=AsyncMock())
        update = SimpleNamespace(
            message=message,
            effective_user=SimpleNamespace(id=user_id),
            effective_chat=SimpleNamespace(id=-100),
        )
        context = SimpleNamespace(
            bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
            chat_data={
                "cashout_user_id": 555,
                "cashout_current_method": {"id": 9, "slug": slug, "name": slug},
                "cashout_auto_previous_tags": [self.ADDRESS],
                "cashout_auto_previous_message_id": 77,
            },
        )
        with (
            patch.object(co, "is_update_too_old", return_value=False),
            patch("bot.services.support_group_idle_episode.mark_expected_flow_input"),
            patch.object(co, "_auto_escalate", new=AsyncMock()) as escalate,
            patch.object(co, "_auto_run_claim", new=AsyncMock()) as claim,
        ):
            state = await co.cashout_auto_previous_typed(update, context)
        return state, context, update, escalate, claim

    async def test_typed_saved_address_claims_instead_of_escalating(self):
        state, context, _update, escalate, claim = await self._type(self.ADDRESS)
        escalate.assert_not_awaited()
        claim.assert_awaited_once()
        self.assertIs(state, claim.return_value)
        self.assertEqual(context.chat_data["cashout_auto_payout_details"], self.ADDRESS)
        context.bot.edit_message_reply_markup.assert_awaited_once_with(
            chat_id=-100, message_id=77, reply_markup=None
        )
        self.assertNotIn("cashout_auto_previous_tags", context.chat_data)
        self.assertNotIn("cashout_auto_previous_message_id", context.chat_data)

    async def test_typed_new_valid_tag_claims(self):
        _state, context, _update, escalate, claim = await self._type(
            "@jane", slug="venmo"
        )
        escalate.assert_not_awaited()
        claim.assert_awaited_once()
        self.assertEqual(
            context.chat_data["cashout_auto_payout_details"],
            "https://venmo.com/u/jane",
        )

    async def test_bad_venmo_moves_to_typing_with_hint(self):
        state, _context, update, escalate, claim = await self._type(
            "john doe", slug="venmo"
        )
        self.assertEqual(state, co.CASHOUT_AUTO_HANDLE)
        escalate.assert_not_awaited()
        claim.assert_not_awaited()
        self.assertIn("Venmo tag", update.message.reply_text.await_args.args[0])

    async def test_bad_crypto_address_still_escalates(self):
        state, _context, _update, escalate, claim = await self._type("hello there")
        escalate.assert_awaited_once()
        claim.assert_not_awaited()
        self.assertIs(state, escalate.return_value)

    async def test_other_senders_are_ignored(self):
        state, context, _update, escalate, claim = await self._type(
            self.ADDRESS, user_id=999
        )
        self.assertEqual(state, co.CASHOUT_AUTO_PREVIOUS)
        escalate.assert_not_awaited()
        claim.assert_not_awaited()
        self.assertIn("cashout_auto_previous_tags", context.chat_data)


class EscalationDetailTests(unittest.IsolatedAsyncioTestCase):
    async def test_escalation_names_the_picked_method(self):
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(
                id=-100, title="Group", send_message=AsyncMock()
            )
        )
        context = SimpleNamespace(
            chat_data={
                "cashout_club_id": 1,
                "cashout_chat_id": -100,
                "cashout_amount": 1300,
                "cashout_method_display_name": "Crypto \u2014 USDT",
            }
        )
        with (
            patch.object(co, "get_group_title_for_chat", return_value=("Group", -100)),
            patch.object(co, "_cleanup_after_flow"),
            patch(
                "bot.services.escalation_notification.notify_auto_cashout_escalation",
                new=AsyncMock(),
            ) as notify,
        ):
            await co._auto_escalate(update, context, detail="Off-script message")
        self.assertEqual(
            notify.await_args.kwargs["detail"],
            "Off-script message (method: Crypto \u2014 USDT)",
        )


if __name__ == "__main__":
    unittest.main()
