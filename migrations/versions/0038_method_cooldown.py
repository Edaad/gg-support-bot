"""Per-method cashout cooldown switch.

``club_payment_methods.applies_cashout_cooldown``: when false, a cashout method
stays available while the club's cashout cooldown is running. Defaults to true,
so every existing method keeps following the club's cooldown setting.

Revision ID: 0038_method_cooldown
Revises: 0037_quicknode_native_finds
Create Date: 2026-12-06
"""

from migrations import helpers as h

revision = "0038_method_cooldown"
down_revision = "0037_quicknode_native_finds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    h.add_column(
        "club_payment_methods",
        "applies_cashout_cooldown",
        "BOOLEAN NOT NULL DEFAULT true",
    )


def downgrade() -> None:
    raise NotImplementedError
