"""Read deposit/cashout config from the club_payment_* tables.

bot.services.club delegates its payment-method helpers here.
"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import List, Optional

from bot.services.destination_fields import read_link, read_response_mode, read_tag
from bot.services.payment_tier_order import select_tier_for_amount
from db.connection import get_db
from db.models import (
    ClubPaymentMethod,
    ClubPaymentSubOption,
    ClubPaymentTier,
    ClubPaymentTierVariant,
)

# Club Stripe rails retired in favor of Cash App Pay Checkout only.
# Union applepay (tracks_manual_requests) is not filtered.
_HIDDEN_CLUB_DEPOSIT_SLUGS = frozenset({"applepay", "debitcard"})


def is_hidden_club_deposit_method(method: dict | ClubPaymentMethod) -> bool:
    """True for non-union club applepay/debitcard (hidden from /deposit)."""
    if isinstance(method, dict):
        slug = (method.get("slug") or "").strip().lower()
        if method.get("tracks_manual_requests"):
            return False
    else:
        slug = (getattr(method, "slug", None) or "").strip().lower()
        if bool(getattr(method, "tracks_manual_requests", False)):
            return False
    return slug in _HIDDEN_CLUB_DEPOSIT_SLUGS


def _method_dict(m: ClubPaymentMethod) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "slug": m.slug,
        "min_amount": m.min_amount,
        "max_amount": m.max_amount,
        "has_sub_options": m.has_sub_options,
        "is_public": bool(getattr(m, "is_public", True)),
        "applies_cashout_cooldown": bool(getattr(m, "applies_cashout_cooldown", True)),
        "tracks_manual_requests": bool(getattr(m, "tracks_manual_requests", False)),
        "union_type": getattr(m, "union_type", None),
        "deposit_union": getattr(m, "deposit_union", None),
        "method_tag": getattr(m, "method_tag", None),
        "payment_account_name": getattr(m, "payment_account_name", None),
        "deposit_limit": m.deposit_limit,
        "response_type": None,
        "response_text": None,
        "response_file_id": None,
        "response_caption": None,
        "use_group_checkout_link": False,
        "group_checkout_provider": None,
        "hyperlink_text": None,
    }


def _tier_dict(t: ClubPaymentTier) -> dict:
    link = bool(t.use_group_checkout_link)
    provider = t.group_checkout_provider
    if link and not provider:
        provider = "stripe"
    return {
        "id": t.id,
        "label": t.label,
        "min_amount": t.min_amount,
        "max_amount": t.max_amount,
        "checkout_min_amount": t.checkout_min_amount,
        "checkout_max_amount": t.checkout_max_amount,
        "response_type": t.response_type,
        "response_text": t.response_text,
        "response_file_id": t.response_file_id,
        "response_caption": t.response_caption,
        "use_group_checkout_link": link,
        "group_checkout_provider": provider,
        "hyperlink_text": t.hyperlink_text,
    }


def _variant_weight(v: ClubPaymentTierVariant) -> int:
    return int(v.weight) if v.weight is not None else 1


def variant_is_active(variant) -> bool:
    """True unless the variant is explicitly turned off or paused.

    Weight is only the share among active variants. A missing flag counts as
    active so older callers that do not set it keep the previous default.
    A paused_until still in the future keeps the variant out of rotation.
    The ClubGTO Zelle night window keeps that tag out until 2:00am Eastern.
    """
    from bot.services.gto_zelle_night import night_window_suppressed
    from bot.services.variant_pause import pause_deadline

    if night_window_suppressed(variant) or pause_deadline(variant) is not None:
        return False
    if isinstance(variant, dict):
        flag = variant.get("is_active", True)
    else:
        flag = getattr(variant, "is_active", True)
    return flag is not False


def _rotation_weights(weights: list[int]) -> list[int]:
    """Use the given shares. If every share is 0, rotate evenly so an active variant is still offered."""
    if sum(weights) <= 0:
        return [1] * len(weights)
    return weights


def _active_variants(
    variants: list[ClubPaymentTierVariant],
) -> list[ClubPaymentTierVariant]:
    return [v for v in variants if variant_is_active(v)]


def _pick_weighted_variant(
    variants: list[ClubPaymentTierVariant],
) -> Optional[ClubPaymentTierVariant]:
    active = _active_variants(variants)
    if not active:
        return None
    weights = _rotation_weights([_variant_weight(v) for v in active])
    return random.choices(active, weights=weights, k=1)[0]


def _variant_response_dict(
    v: ClubPaymentTierVariant, *, include_ids: bool = False
) -> dict:
    link = v.use_group_checkout_link
    provider = v.group_checkout_provider
    if link is True and not provider:
        provider = "stripe"
    data = {
        "response_type": v.response_type,
        "response_text": v.response_text,
        "response_file_id": v.response_file_id,
        "response_caption": v.response_caption,
        "hyperlink_text": v.hyperlink_text,
        "checkout_min_amount": v.checkout_min_amount,
        "checkout_max_amount": v.checkout_max_amount,
        "tag": read_tag(v),
        "link": read_link(v),
        "response_mode": read_response_mode(v),
        "venmo_tag": getattr(v, "venmo_tag", None),
        "venmo_link": getattr(v, "venmo_link", None),
        "venmo_response_mode": getattr(v, "venmo_response_mode", None),
        "cashapp_tag": getattr(v, "cashapp_tag", None),
        "cashapp_link": getattr(v, "cashapp_link", None),
        "cashapp_response_mode": getattr(v, "cashapp_response_mode", None),
        "is_active": variant_is_active(v),
        "paused_until": getattr(v, "paused_until", None),
    }
    if link is not None:
        data["use_group_checkout_link"] = bool(link)
    if provider and data.get("use_group_checkout_link"):
        data["group_checkout_provider"] = provider
    if include_ids:
        data["variant_id"] = int(v.id)
        data["variant_label"] = v.label
        data["tier_id"] = int(v.tier_id) if v.tier_id else None
        data["method_id"] = int(v.method_id)
    return data


def club_deposit_method_deliverable(
    session,
    method_id: int,
    amount: Decimal,
) -> bool:
    """True when a club deposit method has a tier (and variant, checkout, or sub-option) for amount."""
    from bot.services.variant_pause import release_expired_variant_pauses

    release_expired_variant_pauses(session)
    method = session.query(ClubPaymentMethod).get(int(method_id))
    if method is None or not method.is_active:
        return False
    has_sub_options = bool(getattr(method, "has_sub_options", False))

    tiers = (
        session.query(ClubPaymentTier)
        .filter_by(method_id=int(method_id))
        .order_by(ClubPaymentTier.sort_order, ClubPaymentTier.id)
        .all()
    )
    if not tiers:
        return False
    tier = select_tier_for_amount(tiers, amount)
    if tier is None:
        return False
    if has_sub_options:
        active_sub_count = (
            session.query(ClubPaymentSubOption)
            .filter_by(method_id=int(method_id), is_active=True)
            .count()
        )
        return active_sub_count > 0

    variant_count = (
        session.query(ClubPaymentTierVariant).filter_by(tier_id=int(tier.id)).count()
    )
    active_variant_count = (
        session.query(ClubPaymentTierVariant)
        .filter_by(tier_id=int(tier.id), is_active=True)
        .count()
    )
    if active_variant_count > 0:
        return True
    if variant_count == 0 and bool(tier.use_group_checkout_link):
        return True
    return False


def union_deposit_method_deliverable(session, method: ClubPaymentMethod) -> bool:
    """True when a union pool method has player-facing instructions configured."""
    from bot.services.manual_deposit_requests import sum_for_method
    from bot.services.union_deposit_instruction import build_union_deposit_instruction

    used = sum_for_method(session, int(method.id))
    return build_union_deposit_instruction(method, used_sum=used) is not None


def get_methods_for_amount(
    club_id: int, direction: str, amount: Optional[Decimal] = None
) -> List[dict]:
    from bot.services.manual_deposit_requests import sum_for_method
    from db.models import ClubPaymentMethodClub
    from sqlalchemy.orm import joinedload

    with get_db() as session:
        normal = (
            session.query(ClubPaymentMethod)
            .filter_by(club_id=club_id, direction=direction, is_active=True)
            .filter(ClubPaymentMethod.tracks_manual_requests.is_(False))
            .order_by(ClubPaymentMethod.sort_order, ClubPaymentMethod.id)
            .all()
        )
        union_methods: list[ClubPaymentMethod] = []
        if direction == "deposit":
            union_methods = (
                session.query(ClubPaymentMethod)
                .join(
                    ClubPaymentMethodClub,
                    ClubPaymentMethodClub.method_id == ClubPaymentMethod.id,
                )
                .filter(
                    ClubPaymentMethodClub.club_id == int(club_id),
                    ClubPaymentMethod.direction == "deposit",
                    ClubPaymentMethod.is_active.is_(True),
                    ClubPaymentMethod.tracks_manual_requests.is_(True),
                )
                .options(joinedload(ClubPaymentMethod.method_clubs))
                .order_by(ClubPaymentMethod.sort_order, ClubPaymentMethod.id)
                .all()
            )

        def _passes_amount_and_capacity(m: ClubPaymentMethod) -> bool:
            if bool(getattr(m, "tracks_manual_requests", False)):
                if m.deposit_limit is None:
                    return False
                limit = Decimal(str(m.deposit_limit))
                if limit <= 0:
                    return False
                current = sum_for_method(session, int(m.id))
                if amount is not None:
                    if current + Decimal(str(amount)) > limit:
                        return False
                elif current >= limit:
                    return False
            elif m.deposit_limit is not None and m.accumulated_amount is not None:
                if m.accumulated_amount >= m.deposit_limit:
                    return False
            if amount is not None:
                if m.min_amount is not None and amount < m.min_amount:
                    return False
                if m.max_amount is not None and amount > m.max_amount:
                    return False
            return True

        def _passes_deposit_deliverability(m: ClubPaymentMethod) -> bool:
            if direction != "deposit" or amount is None:
                return True
            if bool(getattr(m, "tracks_manual_requests", False)):
                return union_deposit_method_deliverable(session, m)
            return club_deposit_method_deliverable(session, int(m.id), amount)

        result = [
            _method_dict(m)
            for m in normal
            if not is_hidden_club_deposit_method(m)
            and _passes_amount_and_capacity(m)
            and _passes_deposit_deliverability(m)
        ]
        result.extend(
            _method_dict(m)
            for m in union_methods
            if _passes_amount_and_capacity(m) and _passes_deposit_deliverability(m)
        )
        return result


def get_method_by_id(method_id: int) -> Optional[dict]:
    with get_db() as session:
        m = session.query(ClubPaymentMethod).get(method_id)
        if not m:
            return None
        return _method_dict(m)


def get_sub_options(method_id: int) -> List[dict]:
    with get_db() as session:
        subs = (
            session.query(ClubPaymentSubOption)
            .filter_by(method_id=method_id, is_active=True)
            .order_by(ClubPaymentSubOption.sort_order, ClubPaymentSubOption.id)
            .all()
        )
        return [
            {
                "id": s.id,
                "name": s.name,
                "slug": s.slug,
                "response_type": s.response_type,
                "response_text": s.response_text,
                "response_file_id": s.response_file_id,
                "response_caption": s.response_caption,
            }
            for s in subs
        ]


def get_sub_option_by_id(sub_id: int) -> Optional[dict]:
    with get_db() as session:
        s = session.query(ClubPaymentSubOption).get(sub_id)
        if not s:
            return None
        return {
            "id": s.id,
            "name": s.name,
            "slug": s.slug,
            "response_type": s.response_type,
            "response_text": s.response_text,
            "response_file_id": s.response_file_id,
            "response_caption": s.response_caption,
        }


def get_lowest_minimum(club_id: int, direction: str) -> Optional[Decimal]:
    with get_db() as session:
        methods = (
            session.query(ClubPaymentMethod)
            .filter_by(club_id=club_id, direction=direction, is_active=True)
            .all()
        )
        mins = [m.min_amount for m in methods if m.min_amount is not None]
        return min(mins) if mins else None


def get_tier_for_amount(method_id: int, amount: Decimal) -> Optional[dict]:
    with get_db() as session:
        tiers = (
            session.query(ClubPaymentTier)
            .filter_by(method_id=method_id)
            .order_by(ClubPaymentTier.sort_order, ClubPaymentTier.id)
            .all()
        )
        tier = select_tier_for_amount(tiers, amount)
        return _tier_dict(tier) if tier is not None else None


def list_tier_variants(method_id: int, tier_id: int) -> list[dict]:
    """Return tier variants as response dicts with weight, ordered like pick_variant."""
    with get_db() as session:
        from bot.services.variant_pause import release_expired_variant_pauses

        release_expired_variant_pauses(session)
        variants = (
            session.query(ClubPaymentTierVariant)
            .filter_by(method_id=int(method_id), tier_id=int(tier_id))
            .order_by(ClubPaymentTierVariant.sort_order, ClubPaymentTierVariant.id)
            .all()
        )
        out: list[dict] = []
        for variant in variants:
            data = _variant_response_dict(variant, include_ids=True)
            data["weight"] = _variant_weight(variant)
            out.append(data)
        return out


def list_method_variants(method_id: int) -> list[dict]:
    """All variants for a method, including inactive ones, with tier ids."""
    with get_db() as session:
        variants = (
            session.query(ClubPaymentTierVariant)
            .filter_by(method_id=int(method_id))
            .order_by(
                ClubPaymentTierVariant.tier_id,
                ClubPaymentTierVariant.sort_order,
                ClubPaymentTierVariant.id,
            )
            .all()
        )
        out: list[dict] = []
        for variant in variants:
            data = _variant_response_dict(variant, include_ids=True)
            data["weight"] = _variant_weight(variant)
            out.append(data)
        return out


def _disabled_keys_for_method(session, method_id: int) -> tuple[str, set[str]]:
    """Return (slug, disabled destination keys). Slug is empty when unknown."""
    method = session.query(ClubPaymentMethod).get(int(method_id))
    slug = getattr(method, "slug", None)
    if not isinstance(slug, str) or not slug.strip():
        return "", set()
    from bot.services.deposit_method_alerts import disabled_destination_keys

    return slug.strip().lower(), disabled_destination_keys(session, slug)


def pick_variant(
    method_id: int,
    tier_id: Optional[int] = None,
    *,
    variant_id: Optional[int] = None,
) -> Optional[dict]:
    with get_db() as session:
        from bot.services.variant_pause import release_expired_variant_pauses

        release_expired_variant_pauses(session)
        slug, disabled = _disabled_keys_for_method(session, method_id)

        def _blocked(variant: ClubPaymentTierVariant) -> bool:
            if not disabled:
                return False
            from bot.services.deposit_method_alerts import is_destination_disabled

            return is_destination_disabled(slug, variant, disabled)

        if variant_id is not None:
            chosen = session.query(ClubPaymentTierVariant).get(int(variant_id))
            if chosen is None or int(chosen.method_id) != int(method_id):
                return None
            if (
                variant_is_active(chosen)
                and (tier_id is None or int(chosen.tier_id) == int(tier_id))
                and not _blocked(chosen)
            ):
                return _variant_response_dict(chosen, include_ids=True)

        if tier_id is not None:
            variants = (
                session.query(ClubPaymentTierVariant)
                .filter_by(tier_id=tier_id)
                .order_by(ClubPaymentTierVariant.sort_order, ClubPaymentTierVariant.id)
                .all()
            )
            if disabled:
                variants = [v for v in variants if not _blocked(v)]
            chosen = _pick_weighted_variant(variants)
            if chosen is not None:
                return _variant_response_dict(chosen, include_ids=True)
        return None


def record_method_deposit(method_id: int, amount: Decimal) -> None:
    with get_db() as session:
        m = session.query(ClubPaymentMethod).get(method_id)
        if m:
            m.accumulated_amount = (m.accumulated_amount or 0) + amount
