from sqlalchemy import (
    Column,
    Integer,
    BigInteger,
    String,
    Text,
    Boolean,
    Numeric,
    Date,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
    Index,
    LargeBinary,
    MetaData,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func

# Mirrors Postgres's own default constraint names so existing prod names stay valid.
Base = declarative_base(
    metadata=MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "%(table_name)s_%(column_0_N_name)s_key",
            "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
            "pk": "%(table_name)s_pkey",
        }
    )
)


class Club(Base):
    __tablename__ = "clubs"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    telegram_user_id = Column(BigInteger, unique=True, nullable=False)
    welcome_type = Column(String(10), default="text")
    welcome_text = Column(Text)
    welcome_file_id = Column(Text)
    welcome_caption = Column(Text)
    member_join_preamble_text = Column(Text)
    member_join_tos_file_id = Column(Text)
    member_join_tos_caption = Column(Text)
    list_type = Column(String(10), default="text")
    list_text = Column(Text)
    list_file_id = Column(Text)
    list_caption = Column(Text)
    allow_multi_cashout = Column(Boolean, default=True, server_default=text("true"))
    allow_admin_commands = Column(Boolean, default=True, server_default=text("true"))
    auto_chip_adding_enabled = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    auto_deposit_on_payment_enabled = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    auto_claim_enabled = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    enable_popup_keyboard = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    enable_escalation_notification = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    enable_auto_cashout = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    enable_transfer = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    enable_auto_early_rakeback = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    # Remaining feeback above this goes to an admin instead of auto-claiming.
    # NULL = no cap. The *minimum* comes from Elevate, not from here.
    early_rakeback_max_auto_amount = Column(Numeric(12, 2), nullable=True)
    # After a successful auto-claim, Slack staff so they can confirm the amount.
    # Off = chips land with no success ping. Failures still always alert.
    escalate_auto_early_rakeback = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    # Creator Club only: deposits a support group must already have before the
    # Creator Club / Aces Table picker is offered. 0 = always offer.
    aces_option_min_deposits = Column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    deposit_simple_mode = Column(Boolean, default=False, server_default=text("false"))
    deposit_simple_type = Column(
        String(10), default="text", server_default=text("'text'")
    )
    deposit_simple_text = Column(Text)
    deposit_simple_file_id = Column(Text)
    deposit_simple_caption = Column(Text)
    cashout_simple_mode = Column(Boolean, default=False, server_default=text("false"))
    cashout_simple_type = Column(
        String(10), default="text", server_default=text("'text'")
    )
    cashout_simple_text = Column(Text)
    cashout_simple_file_id = Column(Text)
    cashout_simple_caption = Column(Text)
    cashout_cooldown_enabled = Column(
        Boolean, default=False, server_default=text("false")
    )
    cashout_cooldown_hours = Column(Integer, default=24, server_default=text("24"))
    cashout_hours_enabled = Column(Boolean, default=False, server_default=text("false"))
    cashout_hours_start = Column(
        String(5), default="08:00", server_default=text("'08:00'")
    )
    cashout_hours_end = Column(
        String(5), default="23:00", server_default=text("'23:00'")
    )
    cashout_max_amount = Column(Numeric(12, 2), nullable=True)
    cashout_soft_limit = Column(Numeric(12, 2), nullable=True)
    referral_enabled = Column(Boolean, default=False, server_default=text("false"))
    first_deposit_bonus_enabled = Column(
        Boolean, default=False, server_default=text("false")
    )
    first_deposit_bonus_pct = Column(Integer, default=0, server_default=text("0"))
    first_deposit_bonus_cap = Column(Numeric(12, 2), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())

    custom_commands = relationship(
        "CustomCommand", back_populates="club", cascade="all, delete-orphan"
    )
    groups = relationship("Group", back_populates="club", cascade="all, delete-orphan")
    linked_accounts = relationship(
        "ClubLinkedAccount", back_populates="club", cascade="all, delete-orphan"
    )
    player_details = relationship(
        "PlayerDetails", back_populates="club", cascade="all, delete-orphan"
    )
    club_payment_methods = relationship(
        "ClubPaymentMethod", back_populates="club", cascade="all, delete-orphan"
    )
    plaid_items = relationship("PlaidItem", back_populates="club", passive_deletes=True)


class PaymentQuickLink(Base):
    """Admin-configured hyperlinks on the Payments page, shown by method/club filters."""

    __tablename__ = "payment_quick_links"

    id = Column(Integer, primary_key=True)
    title = Column(String(120), nullable=False)
    url = Column(Text, nullable=False)
    method = Column(String(32), nullable=True)
    club_id = Column(Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClubLinkedAccount(Base):
    """Additional Telegram user IDs for the same club (backup admins). Primary stays on Club.telegram_user_id."""

    __tablename__ = "club_linked_accounts"

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    telegram_user_id = Column(BigInteger, unique=True, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    club = relationship("Club", back_populates="linked_accounts")


class PlaidItem(Base):
    """One Plaid Item (bank login) for a club. Access token is Fernet-encrypted."""

    __tablename__ = "plaid_items"
    __table_args__ = (Index("ix_plaid_items_club_id", "club_id"),)

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="RESTRICT"), nullable=False
    )
    item_id = Column(String(128), nullable=False, unique=True)
    institution_id = Column(String(64))
    institution_name = Column(String(255), nullable=False)
    access_token_encrypted = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    transactions_cursor = Column(Text)
    sync_status = Column(
        String(16), nullable=False, server_default=text("'idle'"), default="idle"
    )
    sync_started_at = Column(DateTime(timezone=True))
    last_synced_at = Column(DateTime(timezone=True))
    sync_error = Column(Text)

    club = relationship("Club", back_populates="plaid_items")
    transactions = relationship("PlaidTransaction", back_populates="plaid_item")


class PlaidTransaction(Base):
    """One bank transaction from a Plaid Item. Zelle rows are what the Bank tab lists."""

    __tablename__ = "plaid_transactions"
    __table_args__ = (
        Index("ix_plaid_transactions_item_date", "plaid_item_id", "txn_date"),
        Index("ix_plaid_transactions_zelle_date", "is_zelle", "txn_date"),
    )

    id = Column(Integer, primary_key=True)
    plaid_item_id = Column(
        Integer, ForeignKey("plaid_items.id", ondelete="RESTRICT"), nullable=False
    )
    transaction_id = Column(String(128), nullable=False, unique=True)
    account_id = Column(String(128))
    amount = Column(Numeric(14, 2), nullable=False)
    iso_currency_code = Column(String(8))
    txn_date = Column(Date, nullable=False)
    name = Column(Text)
    merchant_name = Column(Text)
    original_description = Column(Text)
    pending = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    payment_channel = Column(String(32))
    payer = Column(Text)
    payee = Column(Text)
    memo = Column(Text)
    payment_method = Column(Text)
    is_zelle = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    detail_json = Column(Text)
    first_seen_at = Column(DateTime(timezone=True))

    plaid_item = relationship("PlaidItem", back_populates="transactions")


class ClubPaymentMethod(Base):
    """Method envelope only — player copy lives on tiers and tier variants."""

    __tablename__ = "club_payment_methods"
    __table_args__ = (
        UniqueConstraint(
            "club_id", "direction", "slug", name="uq_cpm_club_direction_slug"
        ),
        CheckConstraint(
            "direction IN ('deposit', 'cashout')",
            name="club_payment_methods_direction_check",
        ),
        CheckConstraint(
            "min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount",
            name="ck_cpm_amount_range",
        ),
        Index(
            "ix_cpm_club_direction_active",
            "club_id",
            "direction",
            "is_active",
            "sort_order",
        ),
        Index(
            "uq_cpm_union_deposit_slug",
            "slug",
            unique=True,
            postgresql_where=text(
                "tracks_manual_requests = true AND direction::text = 'deposit'::text"
            ),
        ).ddl_if(dialect="postgresql"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    direction = Column(String(10), nullable=False)
    name = Column(String(50), nullable=False)
    slug = Column(String(50), nullable=False)
    min_amount = Column(Numeric(12, 2), nullable=True)
    max_amount = Column(Numeric(12, 2), nullable=True)
    has_sub_options = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_public = Column(
        Boolean, nullable=False, server_default=text("true"), default=True
    )
    sort_order = Column(Integer, nullable=False, default=0, server_default=text("0"))
    deposit_limit = Column(Numeric(12, 2), nullable=True)
    accumulated_amount = Column(
        Numeric(12, 2), nullable=False, default=0, server_default=text("0")
    )
    first_time_linking_enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    first_time_bind_mode = Column(String(32), nullable=True)
    tracks_manual_requests = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    # Cashout only: false keeps the method available during the club's cashout
    # cooldown (Club.cashout_cooldown_*). True = follow the club setting.
    applies_cashout_cooldown = Column(
        Boolean, nullable=False, server_default=text("true"), default=True
    )
    union_type = Column(String(20), nullable=True)
    pool_pay_type = Column(
        String(20),
        nullable=False,
        server_default=text("'union_method'"),
        default="union_method",
    )
    deposit_union = Column(String(20), nullable=True)
    method_tag = Column(String(200), nullable=True)
    payment_account_name = Column(String(200), nullable=True)
    manual_request_variant_name = Column(String(100), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club", back_populates="club_payment_methods")
    tiers = relationship(
        "ClubPaymentTier",
        back_populates="method",
        cascade="all, delete-orphan",
        order_by="ClubPaymentTier.sort_order",
    )
    sub_options = relationship(
        "ClubPaymentSubOption",
        back_populates="method",
        cascade="all, delete-orphan",
        order_by="ClubPaymentSubOption.sort_order",
    )
    variants = relationship(
        "ClubPaymentTierVariant",
        back_populates="method",
        cascade="all, delete-orphan",
        order_by="ClubPaymentTierVariant.sort_order",
    )
    deposit_method_access = relationship(
        "GroupDepositMethodAccess",
        back_populates="method",
        cascade="all, delete-orphan",
    )
    manual_deposit_requests = relationship(
        "ManualDepositRequest",
        back_populates="method",
    )
    method_clubs = relationship(
        "ClubPaymentMethodClub",
        back_populates="method",
        cascade="all, delete-orphan",
    )


class ClubPaymentMethodClub(Base):
    """Clubs that can offer a shared union (tracks_manual_requests) method."""

    __tablename__ = "club_payment_method_clubs"
    __table_args__ = (
        UniqueConstraint("method_id", "club_id", name="uq_cpmc_method_club"),
        Index("ix_cpmc_club_id", "club_id"),
        Index("ix_cpmc_method_id", "method_id"),
    )

    id = Column(Integer, primary_key=True)
    method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="CASCADE"),
        nullable=False,
    )
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    method = relationship("ClubPaymentMethod", back_populates="method_clubs")
    club = relationship("Club")


class ClubPaymentTier(Base):
    __tablename__ = "club_payment_tiers"
    __table_args__ = (
        UniqueConstraint("method_id", "label", name="uq_cpt_method_label"),
        CheckConstraint(
            "min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount",
            name="ck_cpt_amount_range",
        ),
        Index("ix_cpt_method_sort", "method_id", "sort_order", "id"),
    )

    id = Column(Integer, primary_key=True)
    method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="CASCADE"),
        nullable=False,
    )
    label = Column(String(50), nullable=False)
    min_amount = Column(Numeric(12, 2), nullable=True)
    max_amount = Column(Numeric(12, 2), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default=text("0"))
    response_type = Column(
        String(10),
        nullable=False,
        default="text",
        server_default=text("'text'"),
    )
    response_text = Column(Text)
    response_file_id = Column(Text)
    response_caption = Column(Text)
    use_group_checkout_link = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    group_checkout_provider = Column(String(32), nullable=True)
    hyperlink_text = Column(String(64), nullable=True)
    checkout_min_amount = Column(Numeric(12, 2), nullable=True)
    checkout_max_amount = Column(Numeric(12, 2), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    method = relationship("ClubPaymentMethod", back_populates="tiers")
    variants = relationship(
        "ClubPaymentTierVariant",
        back_populates="tier",
        cascade="all, delete-orphan",
        order_by="ClubPaymentTierVariant.sort_order",
    )


class ClubPaymentTierVariant(Base):
    __tablename__ = "club_payment_tier_variants"
    __table_args__ = (
        UniqueConstraint("tier_id", "label", name="uq_cptv_tier_label"),
        CheckConstraint("weight >= 0", name="ck_cptv_weight"),
        Index("ix_cptv_tier_sort", "tier_id", "sort_order", "id"),
    )

    id = Column(Integer, primary_key=True)
    method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="CASCADE"),
        nullable=False,
    )
    tier_id = Column(
        Integer, ForeignKey("club_payment_tiers.id", ondelete="CASCADE"), nullable=False
    )
    label = Column(String(100), nullable=False)
    weight = Column(Integer, nullable=False, default=1, server_default=text("1"))
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    paused_until = Column(DateTime(timezone=True), nullable=True)
    # Eastern date a head admin turned this tag back on during the night window.
    night_release_on = Column(Date, nullable=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default=text("0"))
    response_type = Column(
        String(10),
        nullable=False,
        default="text",
        server_default=text("'text'"),
    )
    response_text = Column(Text)
    response_file_id = Column(Text)
    response_caption = Column(Text)
    use_group_checkout_link = Column(Boolean, nullable=True)
    group_checkout_provider = Column(String(32), nullable=True)
    hyperlink_text = Column(String(64), nullable=True)
    checkout_min_amount = Column(Numeric(12, 2), nullable=True)
    checkout_max_amount = Column(Numeric(12, 2), nullable=True)
    tag = Column(String(200), nullable=True)
    link = Column(String(128), nullable=True)
    response_mode = Column(String(16), nullable=True)
    # Mirrors of tag/link/response_mode for the previous release. Drop later.
    venmo_tag = Column(String(32), nullable=True)
    venmo_link = Column(String(128), nullable=True)
    venmo_response_mode = Column(String(16), nullable=True)
    cashapp_tag = Column(String(32), nullable=True)
    cashapp_link = Column(String(128), nullable=True)
    cashapp_response_mode = Column(String(16), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    method = relationship("ClubPaymentMethod", back_populates="variants")
    tier = relationship("ClubPaymentTier", back_populates="variants")


class ClubPaymentSubOption(Base):
    __tablename__ = "club_payment_sub_options"
    __table_args__ = (
        UniqueConstraint("method_id", "slug", name="uq_cpso_method_slug"),
    )

    id = Column(Integer, primary_key=True)
    method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(50), nullable=False)
    slug = Column(String(50), nullable=False)
    response_type = Column(
        String(10),
        nullable=False,
        default="text",
        server_default=text("'text'"),
    )
    response_text = Column(Text)
    response_file_id = Column(Text)
    response_caption = Column(Text)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    sort_order = Column(Integer, nullable=False, default=0, server_default=text("0"))
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    method = relationship("ClubPaymentMethod", back_populates="sub_options")


class ManualDepositRequest(Base):
    """Ops-tracked deposit request for flagged manual-trade methods (no payment ingest)."""

    __tablename__ = "manual_deposit_requests"
    __table_args__ = (
        Index("ix_mdr_method_id", "method_id"),
        Index("ix_mdr_club_created", "club_id", "created_at"),
        Index("ix_mdr_checked_created", "trade_record_checked", "created_at"),
        Index("ix_mdr_method_slug", "method_slug"),
        Index(
            "ix_mdr_instruction_expires_pending",
            "instruction_expires_at",
            postgresql_where=text(
                "instruction_expires_at IS NOT NULL AND instruction_expired_at IS NULL "
                "AND trade_record_checked = false"
            ),
        ),
        Index(
            "ix_mdr_ack_expires_pending",
            "ack_expires_at",
            postgresql_where=text(
                "ack_expires_at IS NOT NULL AND ack_expired_at IS NULL "
                "AND acknowledged_at IS NULL AND trade_record_checked = false"
            ),
        ),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="SET NULL"),
        nullable=True,
    )
    method_name = Column(String(50), nullable=False)
    method_slug = Column(String(50), nullable=False)
    variant_name = Column(String(100), nullable=False)
    group_title = Column(String(512), nullable=True)
    amount = Column(Numeric(12, 2), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    trade_record_checked = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    instruction_telegram_message_ids = Column(
        ARRAY(BigInteger),
        nullable=True,
    )
    instruction_expires_at = Column(DateTime(timezone=True), nullable=True)
    instruction_expired_at = Column(DateTime(timezone=True), nullable=True)
    ack_telegram_message_id = Column(BigInteger, nullable=True)
    ack_expires_at = Column(DateTime(timezone=True), nullable=True)
    ack_expired_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    initiated_by_telegram_user_id = Column(BigInteger, nullable=True)
    source = Column(
        String(20), nullable=False, server_default=text("'bot'"), default="bot"
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    club = relationship("Club")
    method = relationship("ClubPaymentMethod", back_populates="manual_deposit_requests")


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (Index("ix_groups_club_id_name", "club_id", "name"),)

    chat_id = Column(BigInteger, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(255), nullable=True)
    first_deposit_claimed = Column(Boolean, default=False, server_default=text("false"))
    # Last customer-chosen deposit union ("RT"/"AT" for Round Table, "CC"/"AT" for
    # Creator Club), used to route auto chip-adding to the correct ClubGG club.
    last_deposit_union = Column(String(2), nullable=True)
    last_deposit_union_at = Column(DateTime(timezone=True), nullable=True)
    # Set when a Creator Club player confirms they joined Aces Table, so the
    # one-time join link is only shown before their first Aces Table deposit.
    aces_join_ack_at = Column(DateTime(timezone=True), nullable=True)
    added_at = Column(DateTime, server_default=func.now())

    club = relationship("Club", back_populates="groups")


class FirstDepositClaimBackfill(Base):
    """One row after the ship-time bonus-claimed backfill. Re-running it is a no-op."""

    __tablename__ = "first_deposit_claim_backfill"

    id = Column(Integer, primary_key=True)


class FirstDepositDuplicateNotice(Base):
    """A duplicate-group DM already sent for this set of support groups."""

    __tablename__ = "first_deposit_duplicate_notices"
    __table_args__ = (
        Index(
            "uq_fd_dup_notice",
            "club_id",
            "gg_player_id",
            "chat_key",
            unique=True,
        ),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    gg_player_id = Column(String(255), nullable=False)
    chat_key = Column(String(512), nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PlayerDetails(Base):
    """GG player id scoped to a club; Telegram group chats stored as bigint array (no FK to groups — DB cannot FK array elements)."""

    __tablename__ = "player_details"
    __table_args__ = (
        UniqueConstraint(
            "gg_player_id",
            "club_id",
            name="uq_player_details_gg_player_club",
        ),
        Index("ix_player_details_club_id", "club_id"),
        Index("ix_player_details_gg_player_id", "gg_player_id"),
        Index(
            "ix_player_details_chat_ids",
            "chat_ids",
            postgresql_using="gin",
        ),
    )

    id = Column(Integer, primary_key=True)
    chat_ids = Column(
        ARRAY(BigInteger),
        nullable=False,
        server_default=text("'{}'::bigint[]"),
    )
    gg_player_id = Column(String(255), nullable=False)
    gg_nickname = Column(String(255), nullable=True)
    club_id = Column(
        Integer,
        ForeignKey("clubs.id", ondelete="CASCADE"),
        nullable=False,
    )

    club = relationship("Club", back_populates="player_details")


class ReferralLink(Base):
    """Stable deep-link code for one titled support group (referrer)."""

    __tablename__ = "referral_links"
    __table_args__ = (
        UniqueConstraint(
            "club_id",
            "referrer_chat_id",
            name="uq_referral_links_club_chat",
        ),
        UniqueConstraint(
            "club_id",
            "referrer_gg_player_id",
            name="uq_referral_links_club_player",
        ),
        Index("ix_referral_links_code", "code", unique=True),
        Index("ix_referral_links_club_id", "club_id"),
    )

    id = Column(Integer, primary_key=True)
    code = Column(String(32), nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    referrer_gg_player_id = Column(String(255), nullable=False)
    referrer_chat_id = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    club = relationship("Club")
    attributions = relationship(
        "ReferralAttribution",
        back_populates="referral_link",
        cascade="all, delete-orphan",
    )


class ReferralAttribution(Base):
    """First-click referral attribution for a Telegram user at a club."""

    __tablename__ = "referral_attributions"
    __table_args__ = (
        UniqueConstraint(
            "club_id",
            "clicker_telegram_user_id",
            name="uq_referral_attr_club_clicker",
        ),
        Index(
            "uq_referral_attr_club_referred_chat",
            "club_id",
            "referred_chat_id",
            unique=True,
            postgresql_where=text("referred_chat_id IS NOT NULL"),
        ),
        Index("ix_referral_attr_link_id", "referral_link_id"),
        Index("ix_referral_attr_club_id", "club_id"),
        Index("ix_referral_attr_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    referral_link_id = Column(
        Integer,
        ForeignKey("referral_links.id", ondelete="CASCADE"),
        nullable=False,
    )
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    clicker_telegram_user_id = Column(BigInteger, nullable=False)
    referred_gg_player_id = Column(String(255), nullable=True)
    referred_chat_id = Column(BigInteger, nullable=True)
    status = Column(
        String(32),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    credited_at = Column(DateTime(timezone=True), nullable=True)
    acked_at = Column(DateTime(timezone=True), nullable=True)
    deposit_met_at = Column(DateTime(timezone=True), nullable=True)
    deposit_telegram_sent_at = Column(DateTime(timezone=True), nullable=True)
    deposit_slack_sent_at = Column(DateTime(timezone=True), nullable=True)
    deposit_slack_skipped_at = Column(DateTime(timezone=True), nullable=True)
    deposit_notify_suppressed = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    club = relationship("Club")
    referral_link = relationship("ReferralLink", back_populates="attributions")


class BroadcastJob(Base):
    __tablename__ = "broadcast_jobs"

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    status = Column(String(20), nullable=False, default="running")
    total_groups = Column(Integer, nullable=False, default=0)
    sent = Column(Integer, nullable=False, default=0)
    failed = Column(Integer, nullable=False, default=0)
    errors_json = Column(Text, default="[]")
    response_type = Column(String(10), default="text")
    response_text = Column(Text)
    response_file_id = Column(Text)
    response_caption = Column(Text)
    created_at = Column(DateTime, server_default=func.now())
    finished_at = Column(DateTime, nullable=True)

    club = relationship("Club")


class PlayerActivity(Base):
    """Tracks completed deposits and cashouts per player per club for cooldown logic."""

    __tablename__ = "player_activities"
    __table_args__ = (
        Index(
            "ix_player_activities_club_chat_type",
            "club_id",
            "chat_id",
            "activity_type",
            "cancelled",
            text("created_at DESC"),
        ),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    telegram_user_id = Column(BigInteger, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    activity_type = Column(
        String(10), nullable=False
    )  # deposit, cashout, earlyrb, dep_cmd, add_cmd
    cancelled = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())


class CooldownBypass(Base):
    """Admin-granted cooldown bypasses per support group chat."""

    __tablename__ = "cooldown_bypasses"

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    chat_id = Column(BigInteger, nullable=False)
    telegram_user_id = Column(
        BigInteger, nullable=True
    )  # legacy; unused for eligibility
    bypass_type = Column(String(20), nullable=False)  # "one_time" or "permanent"
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, server_default=func.now())


class CustomCommand(Base):
    __tablename__ = "custom_commands"
    __table_args__ = (
        UniqueConstraint("club_id", "command_name", name="uq_club_command"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    command_name = Column(String(32), nullable=False)
    response_type = Column(String(10), default="text")
    response_text = Column(Text)
    response_file_id = Column(Text)
    response_caption = Column(Text)
    customer_visible = Column(Boolean, default=False, server_default=text("false"))
    is_active = Column(Boolean, default=True)

    club = relationship("Club", back_populates="custom_commands")


class BroadcastGroup(Base):
    """Named collection of group chats for targeted broadcasts."""

    __tablename__ = "broadcast_groups"

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(100), nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    club = relationship("Club")
    members = relationship(
        "BroadcastGroupMember",
        back_populates="broadcast_group",
        cascade="all, delete-orphan",
    )


class BroadcastGroupMember(Base):
    """Links a group chat to a broadcast group."""

    __tablename__ = "broadcast_group_members"
    __table_args__ = (
        UniqueConstraint("broadcast_group_id", "chat_id", name="uq_bg_chat"),
    )

    id = Column(Integer, primary_key=True)
    broadcast_group_id = Column(
        Integer, ForeignKey("broadcast_groups.id", ondelete="CASCADE"), nullable=False
    )
    chat_id = Column(BigInteger, nullable=False)

    broadcast_group = relationship("BroadcastGroup", back_populates="members")


class BonusType(Base):
    """Admin-configurable bonus categories shown in the /bonus flow."""

    __tablename__ = "bonus_types"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)
    is_active = Column(Boolean, default=True)
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, server_default=func.now())


class BonusRecord(Base):
    """Individual bonus entries recorded via /bonus by admins."""

    __tablename__ = "bonus_records"
    __table_args__ = (
        Index("ix_bonus_records_gg_player_id", "gg_player_id"),
        Index("ix_bonus_records_player_details_id", "player_details_id"),
        Index("ix_bonus_records_issued_at", "issued_at"),
        Index("ix_bonus_records_created_at", "created_at"),
        Index("ix_bonus_records_club_id", "club_id"),
    )

    id = Column(Integer, primary_key=True)
    player_username = Column(String(255), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    bonus_type_id = Column(
        Integer, ForeignKey("bonus_types.id", ondelete="SET NULL"), nullable=True
    )
    custom_description = Column(Text, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    player_details_id = Column(
        Integer,
        ForeignKey("player_details.id", ondelete="SET NULL"),
        nullable=True,
    )
    gg_player_id = Column(String(255), nullable=True)
    chat_id = Column(BigInteger, nullable=True)
    group_title = Column(String(512), nullable=True)
    admin_telegram_user_id = Column(BigInteger, nullable=True)
    metadata_json = Column("metadata", JSONB, nullable=True)
    issued_at = Column(DateTime, nullable=False, server_default=func.now())
    created_at = Column(DateTime, server_default=func.now())

    bonus_type = relationship("BonusType")
    club = relationship("Club")
    player_details = relationship("PlayerDetails")


class Expense(Base):
    """Admin-only expense ledger rows (dashboard Expenses page)."""

    __tablename__ = "expenses"
    __table_args__ = (
        Index("ix_expenses_expense_date", "expense_date"),
        Index("ix_expenses_club_id", "club_id"),
        Index("ix_expenses_pending", "pending"),
    )

    id = Column(Integer, primary_key=True)
    amount = Column(Numeric(12, 2), nullable=False)
    expense_type = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="RESTRICT"), nullable=False
    )
    expense_date = Column(Date, nullable=False)
    pending = Column(Boolean, nullable=False, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    club = relationship("Club")


class BonusDraft(Base):
    """Pending bonus recording started from a support group /add with a bonus amount."""

    __tablename__ = "bonus_drafts"
    __table_args__ = (
        Index("ix_bonus_drafts_staff_user_id", "staff_telegram_user_id"),
        Index("ix_bonus_drafts_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    staff_telegram_user_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    group_title = Column(String(512), nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    player_username = Column(String(255), nullable=True)
    gg_player_id = Column(String(255), nullable=True)
    player_details_id = Column(
        Integer,
        ForeignKey("player_details.id", ondelete="SET NULL"),
        nullable=True,
    )
    amount = Column(Numeric(12, 2), nullable=False)
    status = Column(String(32), nullable=False, server_default="pending")
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at = Column(DateTime(timezone=True), nullable=False)

    club = relationship("Club")
    player_details = relationship("PlayerDetails")


class MtProtoSessionCredential(Base):
    """Portable Telethon StringSession payloads for MTProto (/gc); shared by web + worker."""

    __tablename__ = "mtproto_session_credentials"

    club_key = Column(String(64), primary_key=True)
    telethon_auth_string = Column(Text, nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class MtProtoClubHealth(Base):
    """Worker-reported Telethon live status per club (Dashboard reads; no web-side connect)."""

    __tablename__ = "mtproto_club_health"

    club_key = Column(String(64), primary_key=True)
    worker_connected = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    session_valid = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status = Column(
        String(32),
        nullable=False,
        default="unknown",
        server_default=text("'unknown'"),
    )
    status_detail = Column(Text, nullable=True)
    telegram_user_id = Column(BigInteger, nullable=True)
    checked_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class CashierCashoutJob(Base):
    """Staff cashout wizard jobs (GGCashier bot)."""

    __tablename__ = "cashier_cashout_jobs"
    __table_args__ = (
        Index("ix_cashier_cashout_jobs_status", "status"),
        Index("ix_cashier_cashout_jobs_initiated_by", "initiated_by"),
        Index("ix_cashier_cashout_jobs_chat_id", "chat_id"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    chat_id = Column(BigInteger, nullable=False)
    group_title = Column(String(255), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    # IDs from legacy payment_methods or v2 club_payment_methods (no FK — backend varies).
    payment_method_id = Column(Integer, nullable=True)
    payment_sub_option_id = Column(Integer, nullable=True)
    method_display_name = Column(String(100), nullable=True)
    payout_details = Column(Text, nullable=True)
    trade_record_checked = Column(Boolean, default=False)
    cooldown_checked = Column(Boolean, default=False)
    initiated_by = Column(BigInteger, nullable=False)
    trigger = Column(String(20), nullable=False)  # group_cash | dm_cashout
    status = Column(String(20), nullable=False, default="initiated")
    created_at = Column(DateTime, server_default=func.now())
    completed_at = Column(DateTime, nullable=True)

    club = relationship("Club")


class StaffCashoutRecord(Base):
    """Completed GGCashier cashouts — editable audit record separate from job workflow."""

    __tablename__ = "staff_cashout_records"
    __table_args__ = (
        UniqueConstraint(
            "cashier_job_id", name="uq_staff_cashout_records_cashier_job_id"
        ),
        Index("ix_staff_cashout_records_club_id", "club_id"),
        Index("ix_staff_cashout_records_created_at", "created_at"),
        Index(
            "ix_staff_cashout_records_do_not_send_created_at",
            "do_not_send",
            "created_at",
        ),
        Index(
            "ix_staff_cashout_records_do_not_send_club_created_at",
            "do_not_send",
            "club_id",
            "created_at",
        ),
    )

    id = Column(Integer, primary_key=True)
    cashier_job_id = Column(
        Integer,
        ForeignKey("cashier_cashout_jobs.id", ondelete="CASCADE"),
        nullable=True,
    )
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    chat_id = Column(BigInteger, nullable=True)
    group_title = Column(String(255), nullable=False)
    gg_player_id = Column(String(64), nullable=True)
    amount = Column(Numeric(12, 2), nullable=False)
    recorded_by_telegram_user_id = Column(BigInteger, nullable=True)
    trigger = Column(String(20), nullable=False)  # group_cash | dm_cashout | dashboard
    tracks_money_sent = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    sending = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    do_not_send = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    audited = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    note = Column(Text, nullable=True)
    last_slack_reminder_at = Column(DateTime, nullable=True)
    create_notified_at = Column(DateTime, nullable=True)
    # Club MTProto "$X owed" pin in the player's group; edited to "$0 owed" and
    # unpinned by the bot worker once the cashout is fully sent.
    owed_message_id = Column(BigInteger, nullable=True)
    owed_clear_status = Column(String(20), nullable=True)  # pending | done | failed
    owed_clear_error = Column(Text, nullable=True)
    owed_cleared_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    club = relationship("Club")
    cashier_job = relationship("CashierCashoutJob")
    payments = relationship(
        "StaffCashoutPayment",
        back_populates="cashout_record",
        cascade="all, delete-orphan",
        order_by="StaffCashoutPayment.sort_order",
    )
    money_sends = relationship(
        "StaffCashoutMoneySend",
        back_populates="cashout_record",
        cascade="all, delete-orphan",
        order_by="StaffCashoutMoneySend.created_at",
    )


class DeployNotifyState(Base):
    """Singleton row: cooldown for the Heroku release-phase admin deploy DM."""

    __tablename__ = "deploy_notify_state"
    __table_args__ = (CheckConstraint("id = 1", name="deploy_notify_state_id_check"),)

    id = Column(Integer, primary_key=True, autoincrement=False)
    last_notified_at = Column(DateTime(timezone=True), nullable=True)


class UnreadGroupAlertControl(Base):
    """Singleton row: last Pushover and the exponential gap still in progress."""

    __tablename__ = "unread_group_alert_control"
    __table_args__ = (
        CheckConstraint("id = 1", name="unread_group_alert_control_id_check"),
    )

    id = Column(Integer, primary_key=True, autoincrement=False)
    last_sent_at = Column(DateTime(timezone=True), nullable=True)
    backoff_step = Column(Integer, nullable=False, default=0, server_default=text("0"))


class StaffCashoutSlackReminderControl(Base):
    """Singleton row: page-level 5-minute head-admin Slack reminder for Active cashouts."""

    __tablename__ = "staff_cashout_slack_reminder_control"

    id = Column(Integer, primary_key=True, default=1, server_default=text("1"))
    enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    enabled_at = Column(DateTime(timezone=True), nullable=True)
    hours_enabled = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    hours_start = Column(
        String(5),
        nullable=False,
        default="08:00",
        server_default=text("'08:00'"),
    )
    hours_end = Column(
        String(5),
        nullable=False,
        default="23:00",
        server_default=text("'23:00'"),
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class StaffCashoutNotifyRecipient(Base):
    """Pushover recipient for cashout create / overdue alerts (method-filtered)."""

    __tablename__ = "staff_cashout_notify_recipients"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    pushover_user_key = Column(String(64), nullable=False)
    methods = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class StaffCashoutPayment(Base):
    """Payout line(s) for a staff cashout record — supports multiple payment methods."""

    __tablename__ = "staff_cashout_payments"
    __table_args__ = (
        Index("ix_staff_cashout_payments_record_id", "cashout_record_id"),
    )

    id = Column(Integer, primary_key=True)
    cashout_record_id = Column(
        Integer,
        ForeignKey("staff_cashout_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    payment_method_id = Column(Integer, nullable=True)
    payment_sub_option_id = Column(Integer, nullable=True)
    method_display_name = Column(String(100), nullable=True)
    payout_details = Column(Text, nullable=True)
    amount = Column(Numeric(12, 2), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, server_default=func.now())

    cashout_record = relationship("StaffCashoutRecord", back_populates="payments")


class StaffCashoutMoneySend(Base):
    """Manually logged money sent against a cashout order."""

    __tablename__ = "staff_cashout_money_sends"
    __table_args__ = (
        Index("ix_staff_cashout_money_sends_record_id", "cashout_record_id"),
        Index("ix_staff_cashout_money_sends_created_at", "created_at"),
        Index("ix_staff_cashout_money_sends_notify_status", "notify_status"),
    )

    id = Column(Integer, primary_key=True)
    cashout_record_id = Column(
        Integer,
        ForeignKey("staff_cashout_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    sender_name = Column(String(255), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    payment_method_id = Column(Integer, nullable=True)
    payment_sub_option_id = Column(Integer, nullable=True)
    method_display_name = Column(String(100), nullable=False)
    # Player notify: posted by the club MTProto account from the bot worker queue.
    notify_player = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    notify_status = Column(String(20), nullable=True)  # pending | sent | failed
    notify_error = Column(Text, nullable=True)
    notified_at = Column(DateTime, nullable=True)
    proof_link = Column(Text, nullable=True)  # crypto transaction link
    has_proof = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at = Column(DateTime, server_default=func.now())

    cashout_record = relationship("StaffCashoutRecord", back_populates="money_sends")
    proof = relationship(
        "StaffCashoutSendProof",
        back_populates="money_send",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="noload",
    )


class StaffCashoutSendProof(Base):
    """Screenshot proof for a money send (kept apart so ledger reads skip the bytes)."""

    __tablename__ = "staff_cashout_send_proofs"

    id = Column(Integer, primary_key=True)
    money_send_id = Column(
        Integer,
        ForeignKey("staff_cashout_money_sends.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    filename = Column(String(255), nullable=False)
    content_type = Column(String(128), nullable=False)
    content = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    money_send = relationship("StaffCashoutMoneySend", back_populates="proof")


class SupportGroupChat(Base):
    """Megagroups created via /gc MTProto automation (per-club sessions)."""

    __tablename__ = "support_group_chats"
    __table_args__ = (
        Index("ix_support_group_chats_club_key", "club_key"),
        Index("ix_support_group_chats_telegram_chat_id", "telegram_chat_id"),
        Index("ix_support_group_chats_created_by", "created_by_telegram_user_id"),
        Index("ix_support_group_chats_created_at", "created_at"),
        Index(
            "ix_support_group_chats_player_telegram_user_id", "player_telegram_user_id"
        ),
        Index(
            "uq_support_group_chats_club_player",
            "club_key",
            "player_telegram_user_id",
            unique=True,
            postgresql_where=text("player_telegram_user_id IS NOT NULL"),
        ),
    )

    id = Column(Integer, primary_key=True)
    club_key = Column(String(64), nullable=False)
    club_display_name = Column(String(255), nullable=False)
    player_telegram_user_id = Column(BigInteger, nullable=True)
    player_username = Column(Text, nullable=True)
    player_display_name = Column(Text, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    telegram_chat_title = Column(Text, nullable=False)
    invite_link = Column(Text, nullable=True)
    created_by_telegram_user_id = Column(BigInteger, nullable=True)
    mtproto_session_name = Column(Text, nullable=True)
    added_users = Column(JSONB, nullable=True)
    failed_users = Column(JSONB, nullable=True)
    group_photo_path = Column(Text, nullable=True)
    initial_group_message_sent = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    player_dm_status = Column(Text, nullable=True)
    last_error_message = Column(Text, nullable=True)
    popup_keyboard_installed = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    escalation_last_human_at = Column(DateTime(timezone=True), nullable=True)
    escalation_last_human_role = Column(String(16), nullable=True)
    escalation_idle_episode_fired = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    escalation_deposit_instructions_pending = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    escalation_deposit_method_slug = Column(String(64), nullable=True)
    # Zelle destination on the instructions for this deposit. Null for other methods.
    escalation_deposit_zelle_recipient = Column(String(100), nullable=True)
    escalation_deposit_sent_armed_at = Column(DateTime(timezone=True), nullable=True)
    escalation_deposit_sent_button_message_id = Column(BigInteger, nullable=True)
    # After payment/chips-add: next player free text may idle without 5m silence.
    escalation_post_deposit_idle_pending = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    # Internal / test group: skipped by the response audit (scripts/set_internal_chat.py).
    is_internal = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DepositIncompleteWatch(Base):
    """One active 10m incomplete-deposit escalation watch per support group chat."""

    __tablename__ = "deposit_incomplete_watches"
    __table_args__ = (Index("ix_deposit_incomplete_watches_armed_at", "armed_at"),)

    telegram_chat_id = Column(BigInteger, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    customer_telegram_user_id = Column(BigInteger, nullable=True)
    group_title = Column(Text, nullable=True)
    armed_at = Column(DateTime(timezone=True), nullable=False)

    club = relationship("Club")


class MigratedGroupRecovery(Base):
    """Queue for one-shot direct-add recovery after basic-group → supergroup migration."""

    __tablename__ = "migrated_group_recovery"
    __table_args__ = (
        Index(
            "ix_migrated_group_recovery_claim",
            "readd_status",
            "priority_tier",
            "priority_rank",
        ),
        Index("ix_migrated_group_recovery_club_key", "club_key"),
        UniqueConstraint(
            "telegram_chat_id", name="uq_migrated_group_recovery_telegram_chat_id"
        ),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_key = Column(String(64), nullable=False)
    club_id = Column(Integer, nullable=False)
    group_title = Column(Text, nullable=False)
    old_chat_id = Column(BigInteger, nullable=False)
    player_telegram_user_id = Column(BigInteger, nullable=True)
    player_username = Column(Text, nullable=True)
    player_display_name = Column(Text, nullable=True)
    priority_tier = Column(Integer, nullable=False)
    priority_rank = Column(BigInteger, nullable=False, default=0)
    readd_status = Column(String(32), nullable=False, default="pending")
    readd_result = Column(JSONB, nullable=True)
    invite_link = Column(Text, nullable=True)
    last_error = Column(Text, nullable=True)
    readd_attempted_at = Column(DateTime(timezone=True), nullable=True)
    readd_completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class MigrationRecoveryControl(Base):
    """Singleton row: auto-disable state for migration recovery worker cron."""

    __tablename__ = "migration_recovery_control"

    id = Column(Integer, primary_key=True, default=1)
    auto_disabled_at = Column(DateTime(timezone=True), nullable=True)
    auto_disabled_reason = Column(Text, nullable=True)
    exhausted_club_key = Column(String(64), nullable=True)
    pending_snapshot = Column(JSONB, nullable=True)
    last_tick_at = Column(DateTime(timezone=True), nullable=True)
    last_slack_summary_at = Column(DateTime(timezone=True), nullable=True)
    rate_limit_resume_at = Column(DateTime(timezone=True), nullable=True)
    club_rate_limit_resume_at = Column(JSONB, nullable=True)


class ContactRestoreRow(Base):
    """One August contact to put back on a club admin account.

    Phone numbers are never stored. ``username_miss`` means a username lookup
    failed, so later ticks move on to group scans instead of retrying it.
    ``last_error`` is set when AddContact fails for a reason other than
    FloodWait, so the next tick tries a different row.
    """

    __tablename__ = "contact_restore_rows"
    __table_args__ = (
        UniqueConstraint(
            "club_key",
            "contact_user_id",
            name="contact_restore_rows_club_key_contact_user_id_key",
        ),
        Index("ix_contact_restore_rows_club_status", "club_key", "status"),
    )

    id = Column(Integer, primary_key=True)
    club_key = Column(String(64), nullable=False)
    contact_user_id = Column(BigInteger, nullable=False)
    username = Column(String(64), nullable=True)
    first_name = Column(String(64), nullable=False, server_default=text("''"))
    last_name = Column(String(64), nullable=False, server_default=text("''"))
    access_hash = Column(BigInteger, nullable=True)
    status = Column(String(16), nullable=False, server_default=text("'pending'"))
    resolve_via = Column(String(16), nullable=True)
    username_miss = Column(Boolean, nullable=False, server_default=text("false"))
    last_error = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ContactRestoreGroup(Base):
    """Group peer saved during the one dialog walk, scanned at most once."""

    __tablename__ = "contact_restore_groups"
    __table_args__ = (
        UniqueConstraint(
            "club_key",
            "chat_id",
            name="uq_contact_restore_groups_club_chat",
        ),
        Index("ix_contact_restore_groups_club_scanned", "club_key", "scanned_at"),
    )

    id = Column(Integer, primary_key=True)
    club_key = Column(String(64), nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    access_hash = Column(BigInteger, nullable=False, server_default=text("0"))
    peer_type = Column(String(16), nullable=False)
    scanned_at = Column(DateTime(timezone=True), nullable=True)


class ContactRestoreControl(Base):
    """Singleton: tick time, per-club FloodWait pauses, dialog-walk timestamps."""

    __tablename__ = "contact_restore_control"

    id = Column(Integer, primary_key=True, autoincrement=False)
    last_tick_at = Column(DateTime(timezone=True), nullable=True)
    flood_resume_at = Column(JSONB, nullable=True)
    dialogs_filled_at = Column(JSONB, nullable=True)
    auto_disabled_at = Column(DateTime(timezone=True), nullable=True)
    auto_disabled_reason = Column(Text, nullable=True)


class InactiveGroupOutreachControl(Base):
    """Singleton row: one-shot inactive group outreach scan state."""

    __tablename__ = "inactive_group_outreach_control"

    id = Column(Integer, primary_key=True, default=1, server_default=text("1"))
    scan_status = Column(
        String(32),
        nullable=False,
        default="idle",
        server_default=text("'idle'"),
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    targets_total = Column(Integer, nullable=False, default=0, server_default=text("0"))
    rows_scanned = Column(Integer, nullable=False, default=0, server_default=text("0"))
    inactive_90d_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    inactive_180d_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    entity_resolvable_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error = Column(Text, nullable=True)
    last_tick_at = Column(DateTime(timezone=True), nullable=True)
    dm_campaign_message = Column(Text, nullable=True)
    dm_batch_status = Column(String(32), nullable=True)
    dm_campaign_started_at = Column(DateTime(timezone=True), nullable=True)
    dm_campaign_started_by_telegram_user_id = Column(BigInteger, nullable=True)
    dm_sent_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    dm_failed_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )


class InactiveGroupOutreachRow(Base):
    """Per-megagroup audit row for inactive outreach scan and manual staging."""

    __tablename__ = "inactive_group_outreach_rows"
    __table_args__ = (
        UniqueConstraint(
            "club_key",
            "telegram_chat_id",
            name="uq_inactive_group_outreach_club_chat",
        ),
        Index("ix_inactive_group_outreach_rows_scan_status", "scan_status", "club_key"),
        Index(
            "ix_inactive_group_outreach_rows_stage_status",
            "stage_status",
            "club_key",
        ),
        Index(
            "ix_inactive_group_outreach_rows_dm_lookup",
            "club_key",
            "player_telegram_user_id",
            "dm_status",
        ),
    )

    id = Column(Integer, primary_key=True)
    club_key = Column(String(64), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    group_title = Column(Text, nullable=False)
    legacy_chat_id = Column(BigInteger, nullable=True)
    gg_player_id = Column(String(64), nullable=True)
    last_external_message_at = Column(DateTime(timezone=True), nullable=True)
    activity_basis = Column(String(32), nullable=True)
    last_external_supergroup_at = Column(DateTime(timezone=True), nullable=True)
    activity_basis_supergroup = Column(String(32), nullable=True)
    last_external_legacy_at = Column(DateTime(timezone=True), nullable=True)
    activity_basis_legacy = Column(String(32), nullable=True)
    activity_merged_from = Column(String(16), nullable=True)
    inactive_90d = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    inactive_180d = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    duplicate_title = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    newer_same_title_chat_id = Column(BigInteger, nullable=True)
    player_telegram_user_id = Column(BigInteger, nullable=True)
    player_username = Column(Text, nullable=True)
    player_display_name = Column(Text, nullable=True)
    player_source = Column(String(32), nullable=True)
    account_check = Column(String(16), nullable=True)
    entity_resolvable = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    scan_status = Column(
        String(16),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    scan_error = Column(Text, nullable=True)
    scanned_at = Column(DateTime(timezone=True), nullable=True)
    dm_status = Column(String(32), nullable=True)
    dm_error = Column(Text, nullable=True)
    dm_sent_at = Column(DateTime(timezone=True), nullable=True)
    stage_status = Column(String(32), nullable=True)
    staged_at = Column(DateTime(timezone=True), nullable=True)
    staged_by_telegram_user_id = Column(BigInteger, nullable=True)
    stage_note = Column(Text, nullable=True)
    reply_received_at = Column(DateTime(timezone=True), nullable=True)
    reonboard_new_chat_id = Column(BigInteger, nullable=True)
    reonboard_error = Column(Text, nullable=True)
    old_group_erased_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class StripeCustomer(Base):
    """Maps a support group chat to a stable Stripe Customer for debit-card deposits."""

    __tablename__ = "stripe_customers"
    __table_args__ = (
        Index("ix_stripe_customers_club_id", "club_id"),
        Index("ix_stripe_customers_stripe_customer_id", "stripe_customer_id"),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, unique=True, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    stripe_customer_id = Column(String(255), unique=True, nullable=False)
    gg_player_id = Column(String(255), nullable=True)
    player_display_name = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")
    checkout_sessions = relationship(
        "StripeCheckoutSession",
        back_populates="customer",
        foreign_keys="StripeCheckoutSession.stripe_customer_id",
        primaryjoin="StripeCustomer.stripe_customer_id == StripeCheckoutSession.stripe_customer_id",
    )


class StripeCheckoutSession(Base):
    """One Stripe Checkout Session per /deposit Stripe request."""

    __tablename__ = "stripe_checkout_sessions"
    __table_args__ = (
        Index("ix_stripe_checkout_sessions_telegram_chat_id", "telegram_chat_id"),
        Index("ix_stripe_checkout_sessions_stripe_customer_id", "stripe_customer_id"),
        Index(
            "ix_stripe_checkout_sessions_stripe_checkout_session_id",
            "stripe_checkout_session_id",
        ),
        Index(
            "ix_stripe_checkout_sessions_club_created",
            "club_id",
            text("created_at DESC"),
        ),
        Index("ix_stripe_checkout_sessions_club_status", "club_id", "status"),
        Index("ix_stripe_checkout_deposit_session_id", "deposit_session_id"),
    )

    id = Column(Integer, primary_key=True)
    deposit_session_id = Column(String(64), nullable=True)
    stripe_checkout_session_id = Column(String(255), unique=True, nullable=False)
    stripe_customer_id = Column(
        String(255),
        ForeignKey("stripe_customers.stripe_customer_id", ondelete="CASCADE"),
        nullable=False,
    )
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    amount_cents = Column(Integer, nullable=False)
    currency = Column(
        String(10),
        nullable=False,
        default="usd",
        server_default=text("'usd'"),
    )
    status = Column(
        String(20),
        nullable=False,
        default="open",
        server_default=text("'open'"),
    )
    payment_method_id = Column(Integer, nullable=True)
    stripe_payment_intent_id = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=True)

    customer = relationship(
        "StripeCustomer",
        back_populates="checkout_sessions",
        foreign_keys=[stripe_customer_id],
    )
    club = relationship("Club")


class VenmoPayment(Base):
    """One Venmo deposit ingested from Zapier; optionally bound to a support group."""

    __tablename__ = "venmo_payments"
    __table_args__ = (
        Index(
            "ix_venmo_payments_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_venmo_payments_telegram_chat_id", "telegram_chat_id"),
        Index("ix_venmo_payments_created_at", "created_at"),
        Index("ix_venmo_payments_method_owner_created", "method_owner", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    method_owner = Column(String(32), nullable=False)
    payer_name = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    venmo_handle = Column(String(100), nullable=False)
    goods_or_services = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    paid_at = Column(String(255), nullable=True)
    source_external_id = Column(String(255), unique=True, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    auto_bound = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_test = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bound_at = Column(DateTime(timezone=True), nullable=True)
    memo = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class VenmoPayerBinding(Base):
    """Remember bind candidates: normalized payer name + support group (any shared Venmo)."""

    __tablename__ = "venmo_payer_bindings"
    __table_args__ = (
        Index(
            "uq_venmo_payer_bindings_payer_chat",
            "payer_name_normalized",
            "telegram_chat_id",
            unique=True,
        ),
        Index("ix_venmo_payer_bindings_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    payer_name_normalized = Column(String(255), nullable=False)
    venmo_handle = Column(String(100), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    last_bound_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_bound_by_telegram_user_id = Column(BigInteger, nullable=True)

    club = relationship("Club")


class CashAppPayment(Base):
    """One Cash App deposit ingested from Zapier; optionally bound to a support group."""

    __tablename__ = "cashapp_payments"
    __table_args__ = (
        Index(
            "ix_cashapp_payments_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_cashapp_payments_telegram_chat_id", "telegram_chat_id"),
        Index("ix_cashapp_payments_created_at", "created_at"),
        Index("ix_cashapp_payments_method_owner_created", "method_owner", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    method_owner = Column(String(32), nullable=False)
    payer_name = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    cashapp_handle = Column(String(100), nullable=False)
    paid_at = Column(String(255), nullable=True)
    source_external_id = Column(String(255), unique=True, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    auto_bound = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_test = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bound_at = Column(DateTime(timezone=True), nullable=True)
    memo = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class CashAppPayerBinding(Base):
    """Remember bind candidates: normalized payer name + support group (any shared Cash App)."""

    __tablename__ = "cashapp_payer_bindings"
    __table_args__ = (
        Index(
            "uq_cashapp_payer_bindings_payer_chat",
            "payer_name_normalized",
            "telegram_chat_id",
            unique=True,
        ),
        Index("ix_cashapp_payer_bindings_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    payer_name_normalized = Column(String(255), nullable=False)
    cashapp_handle = Column(String(100), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    last_bound_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_bound_by_telegram_user_id = Column(BigInteger, nullable=True)

    club = relationship("Club")


class PayPalPayment(Base):
    """One PayPal deposit ingested from Zapier; optionally bound to a support group."""

    __tablename__ = "paypal_payments"
    __table_args__ = (
        Index(
            "ix_paypal_payments_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_paypal_payments_telegram_chat_id", "telegram_chat_id"),
        Index("ix_paypal_payments_created_at", "created_at"),
        Index("ix_paypal_payments_method_owner_created", "method_owner", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    method_owner = Column(String(32), nullable=False)
    payer_name = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    paypal_email = Column(String(255), nullable=False)
    echeck = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    paid_at = Column(String(255), nullable=True)
    source_external_id = Column(String(255), unique=True, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    auto_bound = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_test = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bound_at = Column(DateTime(timezone=True), nullable=True)
    memo = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class PayPalPayerBinding(Base):
    """Remember bind candidates: normalized payer name + support group (any shared PayPal)."""

    __tablename__ = "paypal_payer_bindings"
    __table_args__ = (
        Index(
            "uq_paypal_payer_bindings_payer_chat",
            "payer_name_normalized",
            "telegram_chat_id",
            unique=True,
        ),
        Index("ix_paypal_payer_bindings_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    payer_name_normalized = Column(String(255), nullable=False)
    paypal_email = Column(String(255), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    last_bound_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_bound_by_telegram_user_id = Column(BigInteger, nullable=True)

    club = relationship("Club")


class ZellePayment(Base):
    """One Zelle deposit ingested from Zapier; optionally bound to a support group."""

    __tablename__ = "zelle_payments"
    __table_args__ = (
        Index(
            "ix_zelle_payments_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_zelle_payments_telegram_chat_id", "telegram_chat_id"),
        Index("ix_zelle_payments_created_at", "created_at"),
        Index("ix_zelle_payments_method_owner_created", "method_owner", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    method_owner = Column(String(32), nullable=False)
    payer_name = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    zelle_recipient = Column(String(100), nullable=False)
    paid_at = Column(String(255), nullable=True)
    source_external_id = Column(String(255), unique=True, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    auto_bound = Column(Boolean, nullable=False, default=False)
    is_test = Column(Boolean, nullable=False, default=False)
    bound_at = Column(DateTime(timezone=True), nullable=True)
    memo = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    club = relationship("Club")


class CryptoPayment(Base):
    """One on-chain deposit ingested from Arkham/Zapier; bound to a support group."""

    __tablename__ = "crypto_payments"
    __table_args__ = (
        Index(
            "ix_crypto_payments_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_crypto_payments_telegram_chat_id", "telegram_chat_id"),
        Index("ix_crypto_payments_created_at", "created_at"),
        Index("ix_crypto_payments_method_owner_created", "method_owner", "created_at"),
        Index("ix_crypto_payments_alert_scope", "alert_scope"),
        # One native credit per (chain, tx, recipient) on EVM chains, whatever the
        # source_external_id format (Arkham, QuickNode direct, QuickNode internal).
        Index(
            "uq_crypto_payments_evm_native_tx_to",
            "chain",
            text("lower(transaction_hash::text)"),
            text("lower(to_address::text)"),
            unique=True,
            postgresql_where=text(
                "chain IN ('ethereum', 'base', 'bsc') "
                "AND token_symbol IN ('ETH', 'BNB') AND NOT is_test"
            ),
        ).ddl_if(dialect="postgresql"),
    )

    id = Column(Integer, primary_key=True)
    method_owner = Column(String(32), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    token_symbol = Column(String(32), nullable=False)
    token_name = Column(String(100), nullable=True)
    chain = Column(String(32), nullable=False)
    from_address = Column(String(255), nullable=False)
    from_entity_name = Column(String(255), nullable=True)
    to_address = Column(String(255), nullable=False)
    transaction_hash = Column(String(255), nullable=False)
    paid_at = Column(String(255), nullable=True)
    source_external_id = Column(String(255), unique=True, nullable=True)
    alert_name = Column(String(255), nullable=True)
    alert_scope = Column(String(32), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    auto_bound = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_test = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Native coin that reached us inside a contract call (e.g. an exchange batch
    # payout). The sender is shared, so it never feeds bind candidates or history.
    via_contract = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    bound_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class CryptoWalletBinding(Base):
    """Remember bind candidates: wallet address + alert scope + support group."""

    __tablename__ = "crypto_wallet_bindings"
    __table_args__ = (
        Index(
            "uq_crypto_wallet_bindings_address_scope_chat",
            "from_address_normalized",
            "alert_scope",
            "telegram_chat_id",
            unique=True,
        ),
        Index("ix_crypto_wallet_bindings_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    from_address_normalized = Column(String(255), nullable=False)
    alert_scope = Column(String(32), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    last_bound_at = Column(DateTime(timezone=True), server_default=func.now())
    last_bound_by_telegram_user_id = Column(BigInteger, nullable=True)

    club = relationship("Club")


class UnboundPaymentReminder(Base):
    """Slack nag for a payment ingested unbound. Old payments have no row."""

    __tablename__ = "unbound_payment_reminders"
    __table_args__ = (
        Index(
            "uq_unbound_reminders_pay",
            "payment_method_slug",
            "payment_id",
            unique=True,
        ),
        Index("ix_unbound_reminders_due", "created_at", "last_reminded_at"),
    )

    id = Column(Integer, primary_key=True)
    payment_method_slug = Column(String(32), nullable=False)
    payment_id = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
    last_reminded_at = Column(DateTime(timezone=True), nullable=True)


class ZellePayerBinding(Base):
    """Remember bind candidates: normalized payer name + support group (any shared Zelle)."""

    __tablename__ = "zelle_payer_bindings"
    __table_args__ = (
        Index(
            "uq_zelle_payer_bindings_payer_chat",
            "payer_name_normalized",
            "telegram_chat_id",
            unique=True,
        ),
        Index("ix_zelle_payer_bindings_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    payer_name_normalized = Column(String(255), nullable=False)
    zelle_recipient = Column(String(100), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title_at_bind = Column(String(255), nullable=True)
    last_bound_at = Column(DateTime(timezone=True), server_default=func.now())
    last_bound_by_telegram_user_id = Column(BigInteger, nullable=True)

    club = relationship("Club")


class PaymentAutoDepositEvent(Base):
    """E2E auto-deposit outcome for a single ingested payment (forward-only analytics)."""

    __tablename__ = "payment_auto_deposit_events"
    __table_args__ = (
        UniqueConstraint(
            "payment_method_slug",
            "payment_id",
            name="uq_pade_method_payment",
        ),
        Index("ix_pade_club_payment_at", "club_id", "payment_at"),
        Index("ix_pade_method_payment_at", "payment_method_slug", "payment_at"),
        Index("ix_pade_status", "status"),
        Index("ix_pade_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    payment_method_slug = Column(String(32), nullable=False)
    payment_id = Column(Integer, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    telegram_chat_id = Column(BigInteger, nullable=True)
    amount_cents = Column(Integer, nullable=False)
    auto_bound = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    goods_or_services = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    group_title = Column(String(255), nullable=True)
    gg_player_id = Column(String(64), nullable=True)
    club_auto_deposit_enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status = Column(String(32), nullable=False)
    skip_reason = Column(String(64), nullable=True)
    chip_add_status = Column(String(32), nullable=True)
    payment_at = Column(DateTime(timezone=True), nullable=False)
    recorded_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    club = relationship("Club")


class ClubggRpaEvent(Base):
    """One ClubGG RPA call (deposit, claim, or rake), plus a stale command lock."""

    __tablename__ = "clubgg_rpa_events"
    __table_args__ = (
        UniqueConstraint("request_id", name="uq_clubgg_rpa_request_id"),
        Index("ix_clubgg_rpa_started_at", "started_at"),
        Index("ix_clubgg_rpa_status", "status"),
        Index("ix_clubgg_rpa_expires", "status", "expires_at"),
        Index(
            "uq_clubgg_rpa_command",
            "telegram_chat_id",
            "message_id",
            unique=True,
            postgresql_where=text("command_lock"),
        ),
    )

    id = Column(Integer, primary_key=True)
    request_id = Column(String(128), nullable=False)
    operation = Column(String(16), nullable=False)
    source = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False)
    command_lock = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    telegram_chat_id = Column(BigInteger, nullable=True)
    message_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    group_title = Column(String(255), nullable=True)
    amount = Column(Numeric(14, 2), nullable=True)
    bonus = Column(Numeric(14, 2), nullable=True)
    message_sent_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    path = Column(String(32), nullable=True)
    rpa_status = Column(String(32), nullable=True)
    detail = Column(Text, nullable=True)
    # Set when a chip-add is saved before the ClubGG call. Null on older rows.
    expires_at = Column(DateTime(timezone=True), nullable=True)

    club = relationship("Club")


class PaymentChipMatch(Base):
    """Best-effort link from a chip-add (/add or auto-deposit) to a payment notification."""

    __tablename__ = "payment_chip_matches"
    __table_args__ = (
        UniqueConstraint(
            "payment_method_slug",
            "payment_id",
            name="uq_pcm_method_payment",
        ),
        Index("ix_pcm_telegram_chat_id", "telegram_chat_id"),
        Index("ix_pcm_matched_at", "matched_at"),
        Index(
            "uq_pcm_crypto_tx_hash",
            text("(metadata ->> 'transaction_hash'::text)"),
            unique=True,
            postgresql_where=text(
                "(metadata ->> 'transaction_hash'::text) IS NOT NULL "
                "AND btrim(metadata ->> 'transaction_hash'::text) <> ''::text"
            ),
        ).ddl_if(dialect="postgresql"),
    )

    id = Column(Integer, primary_key=True)
    payment_method_slug = Column(String(32), nullable=False)
    payment_id = Column(Integer, nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    amount_cents = Column(Integer, nullable=False)
    via = Column(String(32), nullable=False)
    actor_telegram_user_id = Column(BigInteger, nullable=True)
    matched_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    metadata_json = Column("metadata", JSONB, nullable=True)

    club = relationship("Club")


class BotFlowSession(Base):
    """One active deposit/cashout flow per support group chat (UUID lifecycle)."""

    __tablename__ = "bot_flow_sessions"
    __table_args__ = (
        Index("ix_bfs_chat_status", "telegram_chat_id", "status"),
        Index("ix_bfs_flow_type_status", "flow_type", "status"),
        Index(
            "uq_bfs_active_chat",
            "telegram_chat_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    session_uuid = Column(String(64), primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    flow_type = Column(String(16), nullable=False)
    status = Column(String(16), nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    telegram_user_id = Column(BigInteger, nullable=True)
    started_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at = Column(DateTime(timezone=True), nullable=True)
    end_reason = Column(String(32), nullable=True)

    club = relationship("Club")


class GroupChatDailyActivity(Base):
    """Daily rollup of non-bot messages in club-linked support groups."""

    __tablename__ = "group_chat_daily_activity"
    __table_args__ = (
        UniqueConstraint(
            "activity_date",
            "chat_id",
            name="uq_gcda_activity_date_chat_id",
        ),
        Index("ix_gcda_club_activity_date", "club_id", "activity_date"),
        Index("ix_gcda_activity_date", "activity_date"),
    )

    id = Column(Integer, primary_key=True)
    activity_date = Column(Date, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    non_bot_message_count = Column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    first_message_at = Column(DateTime(timezone=True), nullable=False)
    last_message_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class GroupChatDailyTranscript(Base):
    """Previous-day support-group conversation blob (MTProto nightly extract)."""

    __tablename__ = "group_chat_daily_transcripts"
    __table_args__ = (
        UniqueConstraint(
            "activity_date",
            "chat_id",
            name="uq_gcdt_activity_date_chat_id",
        ),
        Index("ix_gcdt_club_activity_date", "club_id", "activity_date"),
        Index("ix_gcdt_activity_date", "activity_date"),
        Index("ix_gcdt_status", "status"),
        Index("ix_gcdt_analysis_status", "analysis_status"),
        Index(
            "ix_gcdt_activity_date_analysis_status", "activity_date", "analysis_status"
        ),
    )

    id = Column(Integer, primary_key=True)
    activity_date = Column(Date, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    status = Column(
        String(16),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    message_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    messages = Column(JSONB, nullable=True)
    # [D+1 00:00, D+1 03:00) ET. Only the response audit reads this; analysis,
    # activity counts and message_count use ``messages`` (day D) alone.
    tail_messages = Column(JSONB, nullable=True)
    error = Column(Text, nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0, server_default=text("0"))
    fetched_at = Column(DateTime(timezone=True), nullable=True)
    analysis_status = Column(
        String(16),
        nullable=False,
        default="pending",
        server_default=text("'pending'"),
    )
    analysis_error = Column(Text, nullable=True)
    analysis_attempt_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    analyzed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class GroupChatTicket(Base):
    """Segmented + classified support ticket for one chat-day."""

    __tablename__ = "group_chat_tickets"
    __table_args__ = (
        UniqueConstraint(
            "activity_date",
            "chat_id",
            "ticket_index",
            name="uq_gct_activity_date_chat_id_ticket_index",
        ),
        Index("ix_gct_club_activity_date", "club_id", "activity_date"),
        Index("ix_gct_activity_date", "activity_date"),
        Index("ix_gct_category", "category"),
    )

    id = Column(Integer, primary_key=True)
    activity_date = Column(Date, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    ticket_index = Column(Integer, nullable=False)
    start_msg_id = Column(BigInteger, nullable=False)
    end_msg_id = Column(BigInteger, nullable=False)
    message_ids = Column(JSONB, nullable=False)
    brief_summary = Column(Text, nullable=True)
    category = Column(String(32), nullable=False)
    events = Column(JSONB, nullable=True)
    summary = Column(Text, nullable=True)
    prompt_version = Column(String(32), nullable=False)
    model = Column(String(128), nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")


class DepositFunnelEvent(Base):
    """Append-only /deposit → chips funnel step (one row per session + step)."""

    __tablename__ = "deposit_funnel_events"
    __table_args__ = (
        UniqueConstraint(
            "deposit_session_id",
            "step",
            name="uq_dfe_session_step",
        ),
        Index("ix_dfe_club_created_at", "club_id", "created_at"),
        Index("ix_dfe_chat_created_at", "telegram_chat_id", "created_at"),
        Index("ix_dfe_step_created_at", "step", "created_at"),
        Index("ix_dfe_session_id", "deposit_session_id"),
    )

    id = Column(Integer, primary_key=True)
    deposit_session_id = Column(String(64), nullable=False)
    step = Column(String(64), nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    telegram_user_id = Column(BigInteger, nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    method_slug = Column(String(32), nullable=True)
    amount_cents = Column(Integer, nullable=True)
    is_first_deposit = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    requires_method_setup = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    metadata_json = Column("metadata", JSONB, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    club = relationship("Club")


class PaymentMethodBindAttempt(Base):
    """In-flight first-time payment method setup (special amount or memo emoji)."""

    __tablename__ = "payment_method_bind_attempts"
    __table_args__ = (
        Index("ix_pmba_variant_status", "variant_id", "status"),
        Index(
            "ix_pmba_chat_method_status",
            "telegram_chat_id",
            "payment_method_slug",
            "status",
        ),
        Index("ix_pmba_created_at", "created_at"),
        Index("ix_pmba_deposit_session_id", "deposit_session_id"),
        Index(
            "uq_pmba_pending_variant_amount",
            "variant_id",
            "amount_cents",
            unique=True,
            postgresql_where=text(
                "status = 'pending' AND bind_kind = 'special_amount' "
                "AND amount_cents IS NOT NULL"
            ),
        ),
        Index(
            "uq_pmba_pending_variant_emoji",
            "variant_id",
            "setup_emoji",
            unique=True,
            postgresql_where=text(
                "status = 'pending' AND bind_kind = 'memo_emoji' "
                "AND setup_emoji IS NOT NULL"
            ),
        ),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    payment_method_slug = Column(String(32), nullable=False)
    method_id = Column(Integer, nullable=False)
    tier_id = Column(
        Integer, ForeignKey("club_payment_tiers.id", ondelete="SET NULL"), nullable=True
    )
    variant_id = Column(
        Integer,
        ForeignKey("club_payment_tier_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    deposit_session_id = Column(String(64), nullable=True)
    bind_kind = Column(
        String(32),
        nullable=False,
        default="special_amount",
        server_default=text("'special_amount'"),
    )
    amount_cents = Column(Integer, nullable=True)
    setup_emoji = Column(String(32), nullable=True)
    status = Column(String(20), nullable=False, default="pending")
    bound_via = Column(String(32), nullable=False, default="special_amount")
    initiated_by_telegram_user_id = Column(BigInteger, nullable=True)
    venmo_payment_id = Column(
        Integer,
        ForeignKey("venmo_payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    zelle_payment_id = Column(
        Integer,
        ForeignKey("zelle_payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    cashapp_payment_id = Column(
        Integer,
        ForeignKey("cashapp_payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    paypal_payment_id = Column(
        Integer,
        ForeignKey("paypal_payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    club = relationship("Club")
    variant = relationship("ClubPaymentTierVariant")
    venmo_payment = relationship("VenmoPayment")
    zelle_payment = relationship("ZellePayment")
    cashapp_payment = relationship("CashAppPayment")
    paypal_payment = relationship("PayPalPayment")


class GroupDepositMethodAccess(Base):
    """Per-support-group blacklist or whitelist for a deposit ClubPaymentMethod."""

    __tablename__ = "group_deposit_method_access"
    __table_args__ = (
        UniqueConstraint(
            "telegram_chat_id",
            "club_payment_method_id",
            name="uq_gdma_chat_method",
        ),
        CheckConstraint(
            "access_type IN ('blacklist', 'whitelist')",
            name="ck_gdma_access_type",
        ),
        Index("ix_gdma_telegram_chat_id", "telegram_chat_id"),
        Index("ix_gdma_club_id", "club_id"),
        Index("ix_gdma_method_id", "club_payment_method_id"),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    club_payment_method_id = Column(
        Integer,
        ForeignKey("club_payment_methods.id", ondelete="CASCADE"),
        nullable=False,
    )
    access_type = Column(String(16), nullable=False)
    created_by_telegram_user_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    club = relationship("Club")
    method = relationship("ClubPaymentMethod", back_populates="deposit_method_access")


class GroupPaymentMethodBinding(Base):
    """Per-group-chat link to a deposit payment method (e.g. Venmo variant)."""

    __tablename__ = "group_payment_method_bindings"
    __table_args__ = (
        UniqueConstraint(
            "telegram_chat_id",
            "payment_method_slug",
            name="uq_gpm_bindings_chat_method",
        ),
        Index("ix_gpm_bindings_telegram_chat_id", "telegram_chat_id"),
        Index("ix_gpm_bindings_club_slug", "club_id", "payment_method_slug"),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    payment_method_slug = Column(String(32), nullable=False)
    variant_id = Column(
        Integer,
        ForeignKey("club_payment_tier_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    venmo_handle = Column(String(100), nullable=True)
    bound_via = Column(String(32), nullable=False)
    bound_at = Column(DateTime(timezone=True), server_default=func.now())
    bound_by_telegram_user_id = Column(BigInteger, nullable=True)
    first_bind_attempt_id = Column(
        Integer,
        ForeignKey(
            "payment_method_bind_attempts.id",
            ondelete="SET NULL",
            name="fk_gpm_bindings_first_bind_attempt",
        ),
        nullable=True,
    )

    club = relationship("Club")
    variant = relationship("ClubPaymentTierVariant")
    first_bind_attempt = relationship(
        "PaymentMethodBindAttempt",
        foreign_keys=[first_bind_attempt_id],
    )


class GroupDepositDestinationStickiness(Base):
    """First bot-shown native Cash App destination tag for a support group.

    Venmo rows may still exist from when Venmo stickiness was on. Reads ignore them.

    Separate from ``group_payment_method_bindings`` so display stickiness does not
    skip first-time deposit linking.
    """

    __tablename__ = "group_deposit_destination_stickiness"
    __table_args__ = (
        UniqueConstraint(
            "telegram_chat_id",
            "payment_method_slug",
            name="uq_gdds_chat_method",
        ),
        Index("ix_gdds_telegram_chat_id", "telegram_chat_id"),
        Index("ix_gdds_club_slug", "club_id", "payment_method_slug"),
    )

    id = Column(Integer, primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    payment_method_slug = Column(String(32), nullable=False)
    destination_tag = Column(String(100), nullable=False)
    variant_id = Column(
        Integer,
        ForeignKey("club_payment_tier_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    shown_at = Column(DateTime(timezone=True), server_default=func.now())
    fallback_warned_reason = Column(Text, nullable=True)

    club = relationship("Club")
    variant = relationship("ClubPaymentTierVariant")


class PaymentNotificationPost(Base):
    """One Telegram staff notification message for a payment (fan-out copies)."""

    __tablename__ = "payment_notification_posts"
    __table_args__ = (
        UniqueConstraint(
            "notification_chat_id",
            "notification_message_id",
            name="uq_pnp_notification_msg",
        ),
        Index(
            "ix_pnp_method_payment",
            "payment_method_slug",
            "payment_id",
        ),
        Index(
            "ix_pnp_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
    )

    id = Column(Integer, primary_key=True)
    payment_method_slug = Column(String(32), nullable=False)
    payment_id = Column(Integer, nullable=False)
    notification_chat_id = Column(BigInteger, nullable=False)
    notification_message_id = Column(BigInteger, nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PaymentBindingEvent(Base):
    """Append-only audit log for payment/group binding and notification sync."""

    __tablename__ = "payment_binding_events"
    __table_args__ = (
        Index(
            "ix_pbe_method_payment",
            "payment_method_slug",
            "payment_id",
        ),
        Index(
            "ix_pbe_notification_msg",
            "notification_chat_id",
            "notification_message_id",
        ),
        Index("ix_pbe_event_type_created", "event_type", "created_at"),
        Index("ix_pbe_telegram_chat_id", "telegram_chat_id"),
    )

    id = Column(Integer, primary_key=True)
    event_type = Column(String(32), nullable=False)
    payment_method_slug = Column(String(32), nullable=False)
    payment_id = Column(Integer, nullable=True)
    bind_attempt_id = Column(
        Integer,
        ForeignKey("payment_method_bind_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    group_binding_id = Column(
        Integer,
        ForeignKey("group_payment_method_bindings.id", ondelete="SET NULL"),
        nullable=True,
    )
    telegram_chat_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    bound_group_title = Column(String(255), nullable=True)
    bound_via = Column(String(32), nullable=True)
    auto_bound = Column(Boolean, nullable=True)
    actor_telegram_user_id = Column(BigInteger, nullable=True)
    notification_chat_id = Column(BigInteger, nullable=True)
    notification_message_id = Column(BigInteger, nullable=True)
    previous_telegram_chat_id = Column(BigInteger, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    club = relationship("Club")
    bind_attempt = relationship("PaymentMethodBindAttempt")
    group_binding = relationship("GroupPaymentMethodBinding")


class IssueReport(Base):
    """Account-manager issue report ticket."""

    __tablename__ = "issue_reports"
    __table_args__ = (
        Index("ix_issue_reports_created_at", "created_at"),
        Index("ix_issue_reports_status", "status"),
        Index("ix_issue_reports_club_id", "club_id"),
        Index("ix_issue_reports_last_slack_reminder_at", "last_slack_reminder_at"),
    )

    id = Column(Integer, primary_key=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    tags = Column(ARRAY(String(32)), nullable=False, server_default="{}")
    category = Column(String(32), nullable=True)
    notify_tags = Column(ARRAY(String(32)), nullable=False, server_default="{}")
    status = Column(String(32), nullable=False, server_default="open")
    reporter_name = Column(String(255), nullable=True)
    reporter_source = Column(String(32), nullable=False, server_default="api")
    reporter_telegram_user_id = Column(BigInteger, nullable=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    group_title = Column(String(512), nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    slack_message_ts = Column(String(64), nullable=True)
    resolution_notes = Column(Text, nullable=True)
    last_slack_reminder_at = Column(DateTime(timezone=True), nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolved_by_telegram_user_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    club = relationship("Club")
    attachments = relationship(
        "IssueReportAttachment",
        back_populates="issue_report",
        cascade="all, delete-orphan",
    )


class IssueReportAttachment(Base):
    """Screenshot attached to an issue report."""

    __tablename__ = "issue_report_attachments"
    __table_args__ = (
        Index("ix_issue_report_attachments_report_id", "issue_report_id"),
    )

    id = Column(Integer, primary_key=True)
    issue_report_id = Column(
        Integer,
        ForeignKey("issue_reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename = Column(String(255), nullable=False)
    content_type = Column(String(128), nullable=False)
    content = Column(LargeBinary, nullable=False)
    attachment_type = Column(String(32), nullable=False, server_default="evidence")
    slack_file_id = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    issue_report = relationship("IssueReport", back_populates="attachments")


class IssueReportDraft(Base):
    """Pending issue report started from a support group /report command."""

    __tablename__ = "issue_report_drafts"
    __table_args__ = (
        Index("ix_issue_report_drafts_staff_user_id", "staff_telegram_user_id"),
        Index("ix_issue_report_drafts_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    staff_telegram_user_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    group_title = Column(String(512), nullable=True)
    telegram_chat_id = Column(BigInteger, nullable=True)
    status = Column(String(32), nullable=False, server_default="pending")
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at = Column(DateTime(timezone=True), nullable=False)

    club = relationship("Club")


class PlayerSupportIssue(Base):
    """Open or resolved player dispute tracked between AM shifts."""

    __tablename__ = "player_support_issues"
    __table_args__ = (
        Index("ix_player_support_issues_club_id", "club_id"),
        Index("ix_player_support_issues_gg_player_id", "gg_player_id"),
        Index("ix_player_support_issues_status", "status"),
        Index(
            "uq_player_support_issues_open_club_player",
            "club_id",
            "gg_player_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    gg_player_id = Column(String(255), nullable=False)
    status = Column(String(32), nullable=False, server_default="open")
    telegram_chat_id = Column(BigInteger, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolved_by_telegram_user_id = Column(BigInteger, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    club = relationship("Club")
    notes = relationship(
        "PlayerSupportNote",
        back_populates="issue",
        cascade="all, delete-orphan",
        order_by="PlayerSupportNote.created_at",
    )


class PlayerSupportNote(Base):
    """Append-only dispute note on a player support issue."""

    __tablename__ = "player_support_notes"
    __table_args__ = (
        Index("ix_player_support_notes_issue_id", "issue_id"),
        Index("ix_player_support_notes_created_at", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    issue_id = Column(
        Integer,
        ForeignKey("player_support_issues.id", ondelete="CASCADE"),
        nullable=False,
    )
    situation = Column(Text, nullable=False)
    actions_taken = Column(Text, nullable=False)
    next_steps = Column(Text, nullable=False)
    created_by_telegram_user_id = Column(BigInteger, nullable=False)
    source_telegram_chat_id = Column(BigInteger, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    issue = relationship("PlayerSupportIssue", back_populates="notes")


class TradeRecordUpload(Base):
    """One trade record XLSX ingest per club slug + local audit day."""

    __tablename__ = "trade_record_uploads"
    __table_args__ = (
        UniqueConstraint(
            "club_slug",
            "audit_date",
            name="uq_trade_record_uploads_slug_date",
        ),
        Index("ix_trade_record_uploads_club_id", "club_id"),
        Index("ix_trade_record_uploads_club_slug", "club_slug"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    club_slug = Column(String(64), nullable=True)
    audit_timezone_policy = Column(String(32), nullable=True)
    audit_date = Column(Date, nullable=False)
    filename = Column(String(512), nullable=False)
    metadata_json = Column(Text, nullable=True)
    replaced_upload_id = Column(
        Integer,
        ForeignKey("trade_record_uploads.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime, server_default=func.now())

    club = relationship("Club")
    lines = relationship(
        "TradeRecordLine",
        back_populates="upload",
        cascade="all, delete-orphan",
    )


class TradeRecordLine(Base):
    """Parsed chip movement line from a trade record upload."""

    __tablename__ = "trade_record_lines"
    __table_args__ = (
        Index("ix_trade_record_lines_upload_id", "upload_id"),
        Index("ix_trade_record_lines_member_gg_player_id", "member_gg_player_id"),
    )

    id = Column(Integer, primary_key=True)
    upload_id = Column(
        Integer,
        ForeignKey("trade_record_uploads.id", ondelete="CASCADE"),
        nullable=False,
    )
    sheet_row = Column(Integer, nullable=False)
    occurred_at = Column(DateTime(timezone=True), nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    member_gg_player_id = Column(String(255), nullable=True)
    member_nickname = Column(String(255), nullable=True)
    agent_gg_player_id = Column(String(255), nullable=True)
    super_agent_gg_player_id = Column(String(255), nullable=True)
    manager_nickname = Column(String(255), nullable=True)

    upload = relationship("TradeRecordUpload", back_populates="lines")


class EarlyRakebackSnapshot(Base):
    """One early-rakeback sync per club slug + local audit day (re-sync replaces)."""

    __tablename__ = "early_rakeback_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "club_slug",
            "audit_date",
            name="uq_early_rakeback_snapshots_slug_date",
        ),
        Index("ix_early_rakeback_snapshots_club_id", "club_id"),
        Index("ix_early_rakeback_snapshots_club_slug", "club_slug"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    club_slug = Column(String(64), nullable=False)
    audit_date = Column(Date, nullable=False)
    fetch_from_utc = Column(DateTime(timezone=True), nullable=False)
    fetch_to_utc = Column(DateTime(timezone=True), nullable=False)
    lines_fetched = Column(Integer, nullable=False, default=0, server_default=text("0"))
    lines_stored = Column(Integer, nullable=False, default=0, server_default=text("0"))
    lines_skipped_unmapped = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    skipped_nicknames = Column(Text, nullable=True)
    synced_at = Column(DateTime, server_default=func.now())

    club = relationship("Club")
    lines = relationship(
        "EarlyRakebackLine",
        back_populates="snapshot",
        cascade="all, delete-orphan",
    )


class EarlyRakebackLine(Base):
    """One early-rakeback payout record with resolved gg_player_id."""

    __tablename__ = "early_rakeback_lines"
    __table_args__ = (
        Index("ix_early_rakeback_lines_snapshot_id", "snapshot_id"),
        Index("ix_early_rakeback_lines_gg_player_id", "gg_player_id"),
    )

    id = Column(Integer, primary_key=True)
    snapshot_id = Column(
        Integer,
        ForeignKey("early_rakeback_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_entry_id = Column(String(64), nullable=False)
    source_record_id = Column(String(64), nullable=False)
    gg_player_id = Column(String(255), nullable=False)
    member_nickname = Column(String(255), nullable=True)
    member_type = Column(String(32), nullable=True)
    amount_usd = Column(Numeric(14, 2), nullable=False)
    rake = Column(Numeric(14, 2), nullable=True)
    pl = Column(Numeric(14, 2), nullable=True)
    rakeback_percentage = Column(Numeric(8, 4), nullable=True)
    occurred_at = Column(DateTime(timezone=True), nullable=True)

    snapshot = relationship("EarlyRakebackSnapshot", back_populates="lines")


class EarlyRakebackClaim(Base):
    """One automated ``/earlyrb`` claim attempt, for reconciliation.

    The bot undoes an Elevate record if the ClubGG chip-add then fails
    (``DELETE bot/record``). A rollback that itself fails still needs a human:
    this table is what tells them which player, club and amount to fix.
    """

    __tablename__ = "early_rakeback_claims"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key", name="uq_early_rakeback_claims_idempotency_key"
        ),
        Index("ix_early_rakeback_claims_club_id", "club_id"),
        Index("ix_early_rakeback_claims_chat_id", "telegram_chat_id"),
        Index("ix_early_rakeback_claims_gg_player_id", "gg_player_id"),
        Index("ix_early_rakeback_claims_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    telegram_chat_id = Column(BigInteger, nullable=False)
    telegram_user_id = Column(BigInteger, nullable=True)
    group_title = Column(Text, nullable=True)
    gg_player_id = Column(String(255), nullable=False)
    nickname = Column(String(255), nullable=True)
    union_shorthand = Column(String(8), nullable=True)
    clubgg_club = Column(String(64), nullable=True)
    elevate_club_slug = Column(String(64), nullable=False)

    rake_overall = Column(Numeric(14, 2), nullable=True)
    rake_filtered = Column(Numeric(14, 2), nullable=True)
    pnl_overall = Column(Numeric(14, 2), nullable=True)
    pnl_filtered = Column(Numeric(14, 2), nullable=True)
    range_start = Column(String(16), nullable=True)
    range_end = Column(String(16), nullable=True)

    quoted_amount = Column(Numeric(14, 2), nullable=True)
    recorded_amount = Column(Numeric(14, 2), nullable=True)
    rakeback_percentage = Column(Numeric(8, 4), nullable=True)
    member_type = Column(String(32), nullable=True)
    warnings = Column(JSONB, nullable=True)

    idempotency_key = Column(String(128), nullable=False)
    elevate_record_id = Column(String(64), nullable=True)
    elevate_entry_id = Column(String(64), nullable=True)
    elevate_total_given = Column(Numeric(14, 2), nullable=True)

    rpa_rake_job_id = Column(String(64), nullable=True)
    rpa_add_request_id = Column(String(128), nullable=True)
    chip_add_status = Column(String(32), nullable=True)

    # quoted | recorded | chips_added | chips_failed | rolled_back | chips_uncertain | escalated
    status = Column(String(32), nullable=False, default="quoted")
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    club = relationship("Club")


class AuditReconcileRun(Base):
    """One net reconcile run per club slug + local audit day (re-run replaces)."""

    __tablename__ = "audit_reconcile_runs"
    __table_args__ = (
        UniqueConstraint(
            "club_slug",
            "audit_date",
            name="uq_audit_reconcile_runs_slug_date",
        ),
        Index("ix_audit_reconcile_runs_club_id", "club_id"),
        Index("ix_audit_reconcile_runs_club_slug", "club_slug"),
        Index("ix_audit_reconcile_runs_audit_date", "audit_date"),
    )

    id = Column(Integer, primary_key=True)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    club_slug = Column(String(64), nullable=False)
    audit_date = Column(Date, nullable=False)
    status = Column(String(16), nullable=False)
    trade_upload_id = Column(
        Integer,
        ForeignKey("trade_record_uploads.id", ondelete="SET NULL"),
        nullable=True,
    )
    early_rb_snapshot_id = Column(
        Integer,
        ForeignKey("early_rakeback_snapshots.id", ondelete="SET NULL"),
        nullable=True,
    )
    players_matched = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    players_failed = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    unmatched_trade_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    unmatched_ledger_count = Column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    report_json = Column(Text, nullable=False)
    created_at = Column(DateTime, server_default=func.now())

    club = relationship("Club")
    trade_upload = relationship("TradeRecordUpload")
    early_rb_snapshot = relationship("EarlyRakebackSnapshot")


class WatchedGroupEscalationState(Base):
    """Durable listen-only escalation episodes for env-allowlisted non-support groups."""

    __tablename__ = "watched_group_escalation_state"

    telegram_chat_id = Column(BigInteger, primary_key=True)
    title = Column(Text, nullable=True)
    episode_started_at = Column(DateTime(timezone=True), nullable=True)
    last_message_at = Column(DateTime(timezone=True), nullable=True)
    escalated_at = Column(DateTime(timezone=True), nullable=True)
    burst_json = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class EscalationEpisode(Base):
    """Append-only history of a support-group idle escalation episode."""

    __tablename__ = "escalation_episodes"
    __table_args__ = (
        Index("ix_esc_ep_chat_opened_at", "telegram_chat_id", "opened_at"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True)
    telegram_chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    group_title = Column(Text, nullable=True)
    opened_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    close_reason = Column(String(32), nullable=True)
    trigger_messages = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )


class EscalationEvent(Base):
    """One row per support-group Slack escalation notify attempt."""

    __tablename__ = "escalation_events"
    __table_args__ = (
        Index("ix_esc_ev_created_at", "created_at"),
        Index("ix_esc_ev_chat_created_at", "telegram_chat_id", "created_at"),
        Index("ix_esc_ev_episode_id", "episode_id"),
        Index("ix_esc_ev_reason_created_at", "reason", "created_at"),
        Index(
            "ix_esc_ev_slack_delete_at",
            "slack_delete_at",
            postgresql_where=text("slack_delete_at IS NOT NULL"),
        ),
    )

    id = Column(BigInteger, primary_key=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reason = Column(String(64), nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    telegram_chat_id = Column(BigInteger, nullable=False)
    group_title = Column(Text, nullable=True)
    episode_id = Column(
        UUID(as_uuid=True),
        ForeignKey("escalation_episodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    slack_ok = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    head_admin_fanout = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    method_slug = Column(String(64), nullable=True)
    trigger_messages = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    # Set only for bot-API posts that should be removed later (staff-unanswered).
    slack_channel_id = Column(String(64), nullable=True)
    slack_message_ts = Column(String(64), nullable=True)
    slack_delete_at = Column(DateTime(timezone=True), nullable=True)


class EscalationDecisionLog(Base):
    """Append-only skip/fire decisions from support-group activity escalation."""

    __tablename__ = "escalation_decision_log"
    __table_args__ = (
        Index("ix_esc_dec_chat_created_at", "telegram_chat_id", "created_at"),
        Index("ix_esc_dec_decision_created_at", "decision", "created_at"),
        Index("ix_esc_dec_reason_created_at", "reason", "created_at"),
    )

    id = Column(BigInteger, primary_key=True)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decision = Column(String(16), nullable=False)
    reason = Column(String(64), nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="SET NULL"), nullable=True
    )
    telegram_chat_id = Column(BigInteger, nullable=False)
    group_title = Column(Text, nullable=True)
    telegram_user_id = Column(BigInteger, nullable=True)
    role = Column(String(16), nullable=True)
    telegram_message_id = Column(BigInteger, nullable=True)
    trigger_messages = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    episode_id = Column(
        UUID(as_uuid=True),
        ForeignKey("escalation_episodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    escalation_event_id = Column(
        BigInteger,
        ForeignKey("escalation_events.id", ondelete="SET NULL"),
        nullable=True,
    )


class SupportGroupIdleEpisodeState(Base):
    """Durable idle episodes for support groups (1m burst / 5m silence / 30m cap)."""

    __tablename__ = "support_group_idle_episode_state"

    telegram_chat_id = Column(BigInteger, primary_key=True)
    title = Column(Text, nullable=True)
    episode_started_at = Column(DateTime(timezone=True), nullable=True)
    last_human_at = Column(DateTime(timezone=True), nullable=True)
    burst_json = Column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    history_episode_id = Column(
        UUID(as_uuid=True),
        ForeignKey("escalation_episodes.id", ondelete="SET NULL"),
        nullable=True,
    )
    # After successful player_idle_followup: 2m staff-unanswered → escalation channel.
    staff_unanswered_armed_at = Column(DateTime(timezone=True), nullable=True)
    staff_unanswered_fired_at = Column(DateTime(timezone=True), nullable=True)
    staff_unanswered_message_text = Column(Text, nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class GroupPhotoBackfillRow(Base):
    """Per-chat outcome for the hourly RT/CC group-photo backfill job."""

    __tablename__ = "group_photo_backfill_rows"
    __table_args__ = (
        UniqueConstraint(
            "club_key",
            "telegram_chat_id",
            name="uq_group_photo_backfill_club_chat",
        ),
        Index("ix_group_photo_backfill_status", "status"),
    )

    id = Column(Integer, primary_key=True)
    club_key = Column(String(64), nullable=False)
    telegram_chat_id = Column(BigInteger, nullable=False)
    support_group_chat_id = Column(Integer, nullable=True)
    group_title = Column(Text, nullable=True)
    status = Column(String(32), nullable=False)
    error = Column(Text, nullable=True)
    processed_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class WebhookIngestRequest(Base):
    """Append-only audit log for payment ingest and Stripe webhook HTTP requests."""

    __tablename__ = "webhook_ingest_requests"
    __table_args__ = (
        Index("ix_wir_source_created_at", "source", "created_at"),
        Index("ix_wir_outcome_created_at", "outcome", "created_at"),
        Index("ix_wir_source_external_id", "source_external_id"),
        Index("ix_wir_payment_id", "payment_id"),
        Index("ix_wir_stripe_checkout_session_id", "stripe_checkout_session_id"),
    )

    id = Column(Integer, primary_key=True)
    source = Column(String(32), nullable=False)
    endpoint_path = Column(String(255), nullable=False)
    http_status_code = Column(Integer, nullable=False)
    outcome = Column(String(32), nullable=False)
    duration_ms = Column(Integer, nullable=False)
    source_external_id = Column(String(255), nullable=True)
    payment_id = Column(Integer, nullable=True)
    method_owner = Column(String(32), nullable=True)
    payer_summary = Column(String(64), nullable=True)
    amount_cents = Column(Integer, nullable=True)
    is_test = Column(Boolean, nullable=True)
    stripe_event_type = Column(String(64), nullable=True)
    stripe_checkout_session_id = Column(String(255), nullable=True)
    error_message = Column(Text, nullable=True)
    request_body = Column(JSONB, nullable=True)
    response_json = Column(JSONB, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class McpToolCall(Base):
    """Append-only log of MCP tool calls (actor = token name from MCP_API_TOKENS)."""

    __tablename__ = "mcp_tool_calls"
    __table_args__ = (
        Index("ix_mtc_tool_created_at", "tool", "created_at"),
        Index("ix_mtc_actor_created_at", "actor", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    actor = Column(String(64), nullable=False)
    tool = Column(String(64), nullable=False)
    transport = Column(String(16), nullable=False)
    is_write = Column(Boolean, nullable=False, server_default=text("false"))
    args_json = Column(JSONB, nullable=True)
    outcome = Column(String(16), nullable=False)
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MondayReviewTask(Base):
    """A recurring task heads review every Monday (dashboard Monday Review tab).

    ``links_json`` is a list of ``{"label", "url"}``; ``assignees_json`` a list of
    names (``Aiden``, ``Edaad`` or any free-text "other"). Archiving (``archived_at``)
    hides a task from the weekly board while keeping its completion history.
    """

    __tablename__ = "monday_review_tasks"
    __table_args__ = (Index("ix_mrt_archived_sort", "archived_at", "sort_order"),)

    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    links_json = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    assignees_json = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    sort_order = Column(Integer, nullable=False, server_default=text("0"))
    archived_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    notes = relationship(
        "MondayReviewTaskNote",
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    completions = relationship(
        "MondayReviewCompletion",
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class MondayReviewTaskNote(Base):
    """Reminder attached to a Monday Review task.

    ``persistent`` notes show every Monday (``week_of`` is NULL); ``temporary``
    notes show only for the Monday in ``week_of``.
    """

    __tablename__ = "monday_review_task_notes"
    __table_args__ = (
        CheckConstraint("kind IN ('persistent', 'temporary')", name="ck_mrtn_kind"),
        CheckConstraint(
            "(kind = 'persistent' AND week_of IS NULL) "
            "OR (kind = 'temporary' AND week_of IS NOT NULL)",
            name="ck_mrtn_week_of_matches_kind",
        ),
        Index("ix_mrtn_task_week", "task_id", "week_of"),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(
        Integer,
        ForeignKey("monday_review_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(String(16), nullable=False)
    body = Column(Text, nullable=False)
    week_of = Column(Date, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    task = relationship("MondayReviewTask", back_populates="notes")


class MondayReviewCompletion(Base):
    """A task checked off for one Monday (``week_of``), with who and optional notes."""

    __tablename__ = "monday_review_completions"
    __table_args__ = (
        UniqueConstraint("task_id", "week_of", name="uq_mrc_task_week"),
        Index("ix_mrc_week_of", "week_of"),
    )

    id = Column(Integer, primary_key=True)
    task_id = Column(
        Integer,
        ForeignKey("monday_review_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    week_of = Column(Date, nullable=False)
    completed_by = Column(String(64), nullable=True)
    notes = Column(Text, nullable=True)
    completed_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    task = relationship("MondayReviewTask", back_populates="completions")


class DepositMethodAlert(Base):
    """Named weekly deposit threshold alert for a method + destination variant."""

    __tablename__ = "deposit_method_alerts"
    __table_args__ = (
        CheckConstraint(
            "method IN ('venmo', 'zelle', 'cashapp', 'paypal', 'crypto')",
            name="ck_dma_method",
        ),
        Index("ix_dma_method_variant", "method", "variant"),
        Index("ix_dma_is_active", "is_active"),
    )

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    method = Column(String(32), nullable=False)
    variant = Column(String(255), nullable=False)
    is_active = Column(
        Boolean, nullable=False, server_default=text("true"), default=True
    )
    conditions = Column(
        JSONB, nullable=False, server_default=text("'[]'"), default=list
    )
    disable_enabled = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    disable_inherits = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    disable_conditions = Column(
        JSONB, nullable=False, server_default=text("'[]'"), default=list
    )
    last_fired_week_id = Column(String(10), nullable=True)
    last_fired_at = Column(DateTime(timezone=True), nullable=True)
    last_disable_fired_week_id = Column(String(10), nullable=True)
    last_disable_fired_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class OutboundSend(Base):
    """One amount that left a Venmo, Cash App, or crypto account."""

    __tablename__ = "outbound_sends"
    __table_args__ = (
        CheckConstraint(
            "method IN ('venmo', 'cashapp', 'crypto')",
            name="ck_outbound_sends_method",
        ),
        CheckConstraint(
            "method_owner IN ('round-table', 'vaughn', 'mateos')",
            name="ck_outbound_sends_method_owner",
        ),
        CheckConstraint("amount_cents > 0", name="ck_outbound_sends_amount_cents"),
        Index(
            "uq_outbound_sends_source_external_id",
            "source_external_id",
            unique=True,
        ),
        Index("ix_outbound_sends_created_at", "created_at"),
        Index("ix_outbound_sends_method_created_at", "method", "created_at"),
        Index("ix_outbound_sends_tag_created_at", "tag", "created_at"),
    )

    id = Column(Integer, primary_key=True)
    method = Column(String(16), nullable=False)
    tag = Column(String(64), nullable=False)
    tag_matched = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    method_owner = Column(String(32), nullable=False)
    recipient = Column(String(255), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    source_external_id = Column(String(255), nullable=False)
    paid_at = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AccountBalanceSettings(Base):
    """Per-tag offset and limits for the Round Table balance cards."""

    __tablename__ = "account_balance_settings"
    __table_args__ = (
        UniqueConstraint(
            "method", "tag", name="uq_account_balance_settings_method_tag"
        ),
        CheckConstraint(
            "method IN ('venmo', 'cashapp', 'paypal', 'crypto')",
            name="ck_account_balance_settings_method",
        ),
        CheckConstraint(
            "sending_ceiling_cents > 0",
            name="ck_account_balance_settings_sending_ceiling",
        ),
        CheckConstraint(
            "inflow_max_cents > 0",
            name="ck_account_balance_settings_inflow_max",
        ),
    )

    id = Column(Integer, primary_key=True)
    method = Column(String(16), nullable=False)
    tag = Column(String(64), nullable=False)
    label = Column(String(100), nullable=True)
    offset_cents = Column(Integer, nullable=False)
    sending_ceiling_cents = Column(Integer, nullable=False)
    inflow_max_cents = Column(Integer, nullable=False)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# BIGINT/BIGSERIAL in Postgres; INTEGER on SQLite so in-memory unit tests autoincrement.
_BigIntPk = BigInteger().with_variant(Integer, "sqlite")


class AutomatedStaffMessage(Base):
    """A message the bot sent through a club MTProto (staff) session.

    The response audit uses this to tell a human staff reply apart from an
    automated post made with the same Telegram account.
    """

    __tablename__ = "automated_staff_messages"
    __table_args__ = (
        UniqueConstraint(
            "chat_id",
            "message_id",
            name="uq_automated_staff_messages_chat_id_message_id",
        ),
    )

    id = Column(_BigIntPk, primary_key=True)
    chat_id = Column(BigInteger, nullable=False)
    message_id = Column(BigInteger, nullable=False)
    kind = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StaffHandleId(Base):
    """Cached Telegram user id for a GC_USERS_TO_INVITE handle (resolved via MTProto)."""

    __tablename__ = "staff_handle_ids"

    handle = Column(Text, primary_key=True)
    telegram_user_id = Column(BigInteger, nullable=True)
    error = Column(Text, nullable=True)
    resolved_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ResponseEvent(Base):
    """One moment a human support agent was needed in a player support group."""

    __tablename__ = "response_events"
    __table_args__ = (
        UniqueConstraint(
            "activity_date",
            "chat_id",
            "clock_start_msg_id",
            "start_kind",
            name="uq_response_events_natural_key",
        ),
        CheckConstraint(
            "start_kind IN ('player_question', 'bot_handoff', "
            "'slack_escalation', 'crypto_txid')",
            name="ck_response_events_start_kind",
        ),
        Index("ix_response_events_activity_date", "activity_date"),
        Index("ix_response_events_is_candidate", "is_candidate"),
    )

    id = Column(_BigIntPk, primary_key=True)
    activity_date = Column(Date, nullable=False)
    chat_id = Column(BigInteger, nullable=False)
    club_id = Column(
        Integer, ForeignKey("clubs.id", ondelete="CASCADE"), nullable=False
    )
    group_title = Column(Text, nullable=True)
    start_kind = Column(String(32), nullable=False)
    clock_start_at = Column(DateTime(timezone=True), nullable=False)
    clock_start_msg_id = Column(BigInteger, nullable=True)
    escalation_event_id = Column(
        BigInteger,
        ForeignKey("escalation_events.id", ondelete="SET NULL"),
        nullable=True,
    )
    clock_stop_at = Column(DateTime(timezone=True), nullable=True)
    clock_stop_msg_id = Column(BigInteger, nullable=True)
    responder_telegram_user_id = Column(BigInteger, nullable=True)
    # NULL = no staff reply by the end of the transcript tail.
    response_seconds = Column(Integer, nullable=True)
    is_candidate = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    pre_labels = Column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    excerpt = Column(JSONB, nullable=True)
    rule_version = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    verdict = relationship(
        "ResponseAuditVerdict",
        back_populates="response_event",
        uselist=False,
        passive_deletes=True,
    )


class ResponseAuditVerdict(Base):
    """External judge's verdict on one candidate response event."""

    __tablename__ = "response_audit_verdicts"
    __table_args__ = (
        UniqueConstraint(
            "response_event_id",
            name="uq_response_audit_verdicts_response_event_id",
        ),
        CheckConstraint(
            "verdict IN ('BREACH', 'EXCUSED', 'NOT_A_TRIGGER', 'OWNER_COVER', "
            "'NEEDS_REVIEW')",
            name="ck_response_audit_verdicts_verdict",
        ),
    )

    id = Column(_BigIntPk, primary_key=True)
    response_event_id = Column(
        BigInteger,
        ForeignKey("response_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    verdict = Column(Text, nullable=False)
    reason_code = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)
    sling_user_id = Column(BigInteger, nullable=True)
    agent_name = Column(Text, nullable=True)
    judge_version = Column(Text, nullable=True)
    disputed = Column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    response_event = relationship("ResponseEvent", back_populates="verdict")


class ResponseAuditRun(Base):
    """Last response-audit builder run per ET activity day."""

    __tablename__ = "response_audit_runs"

    activity_date = Column(Date, primary_key=True)
    ran_at = Column(DateTime(timezone=True), nullable=False)
    rule_version = Column(Text, nullable=False)
    chats_scanned = Column(Integer, nullable=False, server_default=text("0"))
    chats_excluded = Column(Integer, nullable=False, server_default=text("0"))
    events = Column(Integer, nullable=False, server_default=text("0"))
    candidates = Column(Integer, nullable=False, server_default=text("0"))


class AuditShift(Base):
    """Sling shift pushed by the response-audit judge, for per-agent KPIs."""

    __tablename__ = "audit_shifts"
    __table_args__ = (
        Index("ix_audit_shifts_starts_at", "starts_at"),
        Index("ix_audit_shifts_ends_at", "ends_at"),
    )

    sling_shift_id = Column(Text, primary_key=True)
    sling_user_id = Column(BigInteger, nullable=True)
    agent_name = Column(Text, nullable=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    label = Column(Text, nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class QuicknodeTxHint(Base):
    """A (chain, tx hash) a signed QuickNode webhook named; untrusted until verified."""

    __tablename__ = "quicknode_tx_hints"
    __table_args__ = (
        Index("uq_quicknode_tx_hints_chain_tx", "chain", "tx_hash", unique=True),
        Index("ix_quicknode_tx_hints_due", "state", "next_check_at"),
    )

    id = Column(BigInteger, primary_key=True)
    chain = Column(String(16), nullable=False)
    tx_hash = Column(String(128), nullable=False)
    # pending | done | held | rejected
    state = Column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    reason = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default=text("0"))
    first_seen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    next_check_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    alerted_at = Column(DateTime(timezone=True), nullable=True)


class QuicknodeTransfer(Base):
    """One verified on-chain transfer to a tracked wallet, and what was done with it."""

    __tablename__ = "quicknode_transfers"
    __table_args__ = (
        Index("ix_quicknode_transfers_chain_tx", "chain", "tx_hash"),
        Index("ix_quicknode_transfers_state", "state"),
    )

    id = Column(BigInteger, primary_key=True)
    source_external_id = Column(String(255), nullable=False, unique=True)
    chain = Column(String(16), nullable=False)
    tx_hash = Column(String(128), nullable=False)
    owner = Column(String(8), nullable=False)
    asset_symbol = Column(String(16), nullable=False)
    contract = Column(String(128), nullable=True)
    to_address = Column(String(128), nullable=False)
    from_address = Column(String(128), nullable=True)
    raw_amount = Column(Text, nullable=False)
    decimals = Column(Integer, nullable=False)
    usd_price = Column(Text, nullable=True)
    price_sources = Column(Text, nullable=True)
    amount_usd = Column(Text, nullable=True)
    # shadow | posted | held | rejected | notify_failed
    state = Column(String(16), nullable=False)
    reason = Column(Text, nullable=True)
    explorer_url = Column(Text, nullable=True)
    block_number = Column(BigInteger, nullable=True)
    block_hash = Column(String(128), nullable=True)
    crypto_payment_id = Column(
        Integer, ForeignKey("crypto_payments.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class QuicknodePollCheckpoint(Base):
    """A final block height the native-coin poller has fully processed, with its hash."""

    __tablename__ = "quicknode_poll_checkpoints"
    __table_args__ = (
        Index(
            "uq_quicknode_poll_checkpoints_chain_height", "chain", "height", unique=True
        ),
    )

    id = Column(BigInteger, primary_key=True)
    chain = Column(String(16), nullable=False)
    height = Column(BigInteger, nullable=False)
    block_hash = Column(String(128), nullable=False)
    processed_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class QuicknodeNativeFind(Base):
    """Native coin a block trace says reached a tracked wallet inside a contract call."""

    __tablename__ = "quicknode_native_finds"
    __table_args__ = (
        Index(
            "uq_quicknode_native_finds_chain_tx_wallet",
            "chain",
            "tx_hash",
            "wallet",
            unique=True,
        ),
        Index("ix_quicknode_native_finds_due", "state", "next_check_at"),
        Index("ix_quicknode_native_finds_block", "chain", "block_number", "wallet"),
    )

    id = Column(BigInteger, primary_key=True)
    chain = Column(String(16), nullable=False)
    tx_hash = Column(String(128), nullable=False)
    wallet = Column(String(128), nullable=False)
    owner = Column(String(8), nullable=False)
    from_address = Column(String(128), nullable=True)
    block_number = Column(BigInteger, nullable=False)
    block_hash = Column(String(128), nullable=False)
    block_time = Column(BigInteger, nullable=True)
    delta_raw = Column(Text, nullable=False)
    # pending | dust | shadow | posted | held | rejected
    state = Column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    reason = Column(Text, nullable=True)
    usd_price = Column(Text, nullable=True)
    price_sources = Column(Text, nullable=True)
    amount_usd = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default=text("0"))
    first_seen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    next_check_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    claimed_at = Column(DateTime(timezone=True), nullable=True)
    alerted_at = Column(DateTime(timezone=True), nullable=True)
    crypto_payment_id = Column(
        Integer, ForeignKey("crypto_payments.id", ondelete="SET NULL"), nullable=True
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class QuicknodeHeldBlock(Base):
    """A block the poller could not split into verified per-tx native amounts.

    Never credited as a whole; staff resolve it into per-tx credits. ``wallet`` is
    ``*`` when the whole block failed (trace error) rather than one wallet's check.
    """

    __tablename__ = "quicknode_held_blocks"
    __table_args__ = (
        Index(
            "uq_quicknode_held_blocks_chain_hash_wallet",
            "chain",
            "block_hash",
            "wallet",
            unique=True,
        ),
    )

    id = Column(BigInteger, primary_key=True)
    chain = Column(String(16), nullable=False)
    block_number = Column(BigInteger, nullable=False)
    block_hash = Column(String(128), nullable=False)
    wallet = Column(String(128), nullable=False)
    balance_delta_raw = Column(Text, nullable=True)
    reason = Column(Text, nullable=False)
    # failing (retrying) | open (needs staff) | resolved
    state = Column(String(16), nullable=False, default="open", server_default="open")
    failures = Column(Integer, nullable=False, default=0, server_default=text("0"))
    first_seen_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_by = Column(Text, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
