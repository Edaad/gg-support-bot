"""QuickNode contract-sent native deposits: poller checkpoints, finds, held blocks.

Also ``crypto_payments.via_contract`` and a unique index on EVM native rows so one
(chain, tx, recipient) can never hold two native credits.

Revision ID: 0037_quicknode_native_finds
Revises: 0036_quicknode_verifier
Create Date: 2026-12-04
"""

from migrations import helpers as h

revision = "0037_quicknode_native_finds"
down_revision = "0036_quicknode_verifier"
branch_labels = None
depends_on = None


def upgrade() -> None:
    h.create_table(
        "quicknode_poll_checkpoints",
        """
        id BIGSERIAL PRIMARY KEY,
        chain VARCHAR(16) NOT NULL,
        height BIGINT NOT NULL,
        block_hash VARCHAR(128) NOT NULL,
        processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        """,
    )
    h.create_index(
        "uq_quicknode_poll_checkpoints_chain_height",
        "quicknode_poll_checkpoints",
        "(chain, height)",
        unique=True,
    )
    h.create_table(
        "quicknode_native_finds",
        """
        id BIGSERIAL PRIMARY KEY,
        chain VARCHAR(16) NOT NULL,
        tx_hash VARCHAR(128) NOT NULL,
        wallet VARCHAR(128) NOT NULL,
        owner VARCHAR(8) NOT NULL,
        from_address VARCHAR(128),
        block_number BIGINT NOT NULL,
        block_hash VARCHAR(128) NOT NULL,
        block_time BIGINT,
        delta_raw TEXT NOT NULL,
        state VARCHAR(16) NOT NULL DEFAULT 'pending',
        reason TEXT,
        usd_price TEXT,
        price_sources TEXT,
        amount_usd TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        next_check_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        claimed_at TIMESTAMPTZ,
        alerted_at TIMESTAMPTZ,
        crypto_payment_id INTEGER REFERENCES crypto_payments(id) ON DELETE SET NULL,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        """,
    )
    h.create_index(
        "uq_quicknode_native_finds_chain_tx_wallet",
        "quicknode_native_finds",
        "(chain, tx_hash, wallet)",
        unique=True,
    )
    h.create_index(
        "ix_quicknode_native_finds_due",
        "quicknode_native_finds",
        "(state, next_check_at)",
    )
    h.create_index(
        "ix_quicknode_native_finds_block",
        "quicknode_native_finds",
        "(chain, block_number, wallet)",
    )
    h.create_table(
        "quicknode_held_blocks",
        """
        id BIGSERIAL PRIMARY KEY,
        chain VARCHAR(16) NOT NULL,
        block_number BIGINT NOT NULL,
        block_hash VARCHAR(128) NOT NULL,
        wallet VARCHAR(128) NOT NULL,
        balance_delta_raw TEXT,
        reason TEXT NOT NULL,
        state VARCHAR(16) NOT NULL DEFAULT 'open',
        failures INTEGER NOT NULL DEFAULT 0,
        first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        resolved_by TEXT,
        resolved_at TIMESTAMPTZ
        """,
    )
    h.create_index(
        "uq_quicknode_held_blocks_chain_hash_wallet",
        "quicknode_held_blocks",
        "(chain, block_hash, wallet)",
        unique=True,
    )
    h.add_column("crypto_payments", "via_contract", "BOOLEAN NOT NULL DEFAULT false")
    h.create_index(
        "uq_crypto_payments_evm_native_tx_to",
        "crypto_payments",
        "(chain, lower((transaction_hash)::text), lower((to_address)::text)) "
        "WHERE chain IN ('ethereum', 'base', 'bsc') "
        "AND token_symbol IN ('ETH', 'BNB') AND NOT is_test",
        unique=True,
    )


def downgrade() -> None:
    raise NotImplementedError
