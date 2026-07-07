"""initial_schema

Revision ID: fb95007efbc5
Revises: 
Create Date: 2026-03-01 17:17:23.780660

Creates all tables for PRD 1 (Market Data & Signal Intelligence),
PRD 2 (Decision & Execution Engine), and PRD 3 (Wallet Intelligence).
price_ticks is converted to a TimescaleDB hypertable after creation.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "fb95007efbc5"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── PRD 1: markets ────────────────────────────────────────────────────────
    op.create_table(
        "markets",
        sa.Column("id", sa.String(66), primary_key=True),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("category", sa.String(100)),
        sa.Column("slug", sa.String(200)),
        sa.Column("end_date", sa.DateTime(timezone=True)),
        sa.Column("volume", sa.Numeric(18, 2)),
        sa.Column("liquidity", sa.Numeric(18, 2)),
        sa.Column("neg_risk", sa.Boolean, server_default="false"),
        sa.Column("tick_size", sa.Numeric(6, 4), server_default="0.01"),
        sa.Column("token_ids", postgresql.JSONB),
        sa.Column("resolution_source", sa.Text),
        sa.Column("active", sa.Boolean, server_default="true"),
        sa.Column("closed", sa.Boolean, server_default="false"),
        sa.Column("archived", sa.Boolean, server_default="false"),
        sa.Column("accepting_orders", sa.Boolean, server_default="true"),
        sa.Column("market_quality_score", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("metadata", postgresql.JSONB),
    )
    op.create_index("idx_markets_category", "markets", ["category"])
    op.create_index("idx_markets_active", "markets", ["active", "closed"])
    op.create_index("idx_markets_end_date", "markets", ["end_date"])

    # ── PRD 1: price_ticks (TimescaleDB hypertable) ───────────────────────────
    # NOTE: TimescaleDB requires the partitioning column ("timestamp") to be
    # part of every unique constraint, so the PK is composite (id, timestamp).
    op.create_table(
        "price_ticks",
        sa.Column("id", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("market_id", sa.String(66), nullable=False),
        sa.Column("token_id", sa.String(80), nullable=False),
        sa.Column("price", sa.Numeric(8, 4), nullable=False),
        sa.Column("side", sa.String(4)),
        sa.Column("size", sa.Numeric(18, 2)),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", "timestamp"),
    )
    op.create_index("idx_price_ticks_market", "price_ticks", ["market_id", "timestamp"])
    # Convert to TimescaleDB hypertable partitioned by timestamp
    op.execute(
        "SELECT create_hypertable('price_ticks', 'timestamp', if_not_exists => TRUE)"
    )

    # ── PRD 1: signals ────────────────────────────────────────────────────────
    op.create_table(
        "signals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("content_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("signal_type", sa.String(30), nullable=False),
        sa.Column("source_reliability", sa.Numeric(3, 2), nullable=False),
        sa.Column("raw_content", sa.Text, nullable=False),
        sa.Column("url", sa.Text),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("matched_market_ids", postgresql.JSONB),
        sa.Column("ensemble_probability", sa.Numeric(5, 4)),
        sa.Column("ensemble_confidence", sa.Numeric(4, 3)),
        sa.Column("edge_vs_market", sa.Numeric(6, 4)),
        sa.Column("already_priced_in", sa.Numeric(4, 3)),
        sa.Column("model_estimates", postgresql.JSONB),
        sa.Column("requires_human_review", sa.Boolean, server_default="false"),
        sa.Column("status", sa.String(20), server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("idx_signals_hash", "signals", ["content_hash"])
    op.create_index("idx_signals_status", "signals", ["status", "created_at"])
    op.execute(
        "CREATE INDEX idx_signals_edge ON signals (edge_vs_market DESC) "
        "WHERE status = 'processed'"
    )

    # ── PRD 1: calibration_log ────────────────────────────────────────────────
    op.create_table(
        "calibration_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "signal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("signals.id", ondelete="SET NULL"),
        ),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("market_id", sa.String(66), nullable=False),
        sa.Column("estimated_probability", sa.Numeric(5, 4), nullable=False),
        sa.Column("market_price_at_time", sa.Numeric(5, 4), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3)),
        sa.Column("actual_outcome", sa.Numeric(3, 2)),
        sa.Column("brier_score", sa.Numeric(6, 4)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
    )

    # ── PRD 1: base_rates ─────────────────────────────────────────────────────
    op.create_table(
        "base_rates",
        sa.Column("category", sa.String(50), primary_key=True),
        sa.Column("resolution_rate", sa.Numeric(5, 4), nullable=False),
        sa.Column("sample_size", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_updated", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    # Seed base rates from PRD thesis
    op.execute("""
        INSERT INTO base_rates (category, resolution_rate, sample_size) VALUES
        ('technology', 0.50, 0),
        ('business', 0.50, 0),
        ('economics', 0.50, 0),
        ('finance', 0.50, 0),
        ('fed', 0.50, 0),
        ('crypto', 0.55, 0)
        ON CONFLICT (category) DO NOTHING
    """)

    # ── PRD 2: trading_wallets ─────────────────────────────────────────────────
    op.create_table(
        "trading_wallets",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("address", sa.String(42), unique=True, nullable=False),
        sa.Column("alias", sa.String(100)),
        sa.Column("api_key", sa.String(200)),
        sa.Column("api_secret", sa.String(200)),
        sa.Column("api_passphrase", sa.String(200)),
        sa.Column("usdc_balance", sa.Numeric(14, 2), server_default="0"),
        sa.Column("is_active", sa.Boolean, server_default="true"),
        sa.Column("daily_pnl", sa.Numeric(12, 2), server_default="0"),
        sa.Column("assigned_categories", postgresql.JSONB),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )

    # ── PRD 2: positions ──────────────────────────────────────────────────────
    op.create_table(
        "positions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("market_id", sa.String(66), nullable=False),
        sa.Column("wallet_id", sa.Integer, sa.ForeignKey("trading_wallets.id", ondelete="SET NULL")),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("shares", sa.Numeric(18, 6), nullable=False),
        sa.Column("avg_entry_price", sa.Numeric(8, 4), nullable=False),
        sa.Column("current_price", sa.Numeric(8, 4)),
        sa.Column("unrealized_pnl", sa.Numeric(12, 2)),
        sa.Column("realized_pnl", sa.Numeric(12, 2)),
        sa.Column("strategy", sa.String(30), nullable=False),
        sa.Column("category", sa.String(100)),
        sa.Column("status", sa.String(20), server_default="open"),
        sa.Column("close_reason", sa.String(30)),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("metadata", postgresql.JSONB),
    )
    op.execute("CREATE INDEX idx_positions_open ON positions (status) WHERE status = 'open'")
    op.create_index("idx_positions_strategy", "positions", ["strategy", "status"])
    op.create_index("idx_positions_market", "positions", ["market_id", "status"])

    # ── PRD 3: tracked_wallets ────────────────────────────────────────────────
    op.create_table(
        "tracked_wallets",
        sa.Column("address", sa.String(42), primary_key=True),
        sa.Column("alias", sa.String(100)),
        sa.Column("total_pnl", sa.Numeric(14, 2)),
        sa.Column("win_rate", sa.Numeric(5, 4)),
        sa.Column("total_trades", sa.Integer, server_default="0"),
        sa.Column("total_wins", sa.Integer, server_default="0"),
        sa.Column("total_losses", sa.Integer, server_default="0"),
        sa.Column("avg_position_size_usdc", sa.Numeric(10, 2)),
        sa.Column("avg_hold_period_hours", sa.Numeric(10, 2)),
        sa.Column("sharpe_ratio", sa.Numeric(6, 3)),
        sa.Column("max_drawdown_pct", sa.Numeric(5, 4)),
        sa.Column("avg_trades_per_month", sa.Numeric(6, 1)),
        sa.Column("primary_categories", postgresql.ARRAY(sa.Text)),
        sa.Column("deep_liquidity_ratio", sa.Numeric(5, 4)),
        sa.Column("accumulation_pattern", sa.String(20)),
        sa.Column("active_hours_utc", postgresql.ARRAY(sa.Integer)),
        sa.Column("wallet_type", sa.String(20), nullable=False, server_default="unknown"),
        sa.Column("confidence_in_type", sa.Numeric(3, 2)),
        sa.Column("is_basket_eligible", sa.Boolean, server_default="false"),
        sa.Column("behavioral_fingerprint", sa.String(64)),
        sa.Column("tracking_status", sa.String(20), server_default="discovered"),
        sa.Column("last_trade_detected_at", sa.DateTime(timezone=True)),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("metadata", postgresql.JSONB),
    )
    op.execute(
        "CREATE INDEX idx_wallets_eligible ON tracked_wallets (is_basket_eligible) "
        "WHERE is_basket_eligible = TRUE"
    )
    op.create_index("idx_wallets_type", "tracked_wallets", ["wallet_type"])

    # ── PRD 3: wallet_baskets ─────────────────────────────────────────────────
    op.create_table(
        "wallet_baskets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.String(100), unique=True, nullable=False),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("description", sa.Text),
        sa.Column("is_active", sa.Boolean, server_default="true"),
        sa.Column("consensus_threshold", sa.Numeric(4, 3), server_default="0.80"),
        sa.Column("combined_win_rate", sa.Numeric(5, 4)),
        sa.Column("combined_sharpe", sa.Numeric(6, 3)),
        sa.Column("wallet_count", sa.Integer, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("last_signal_at", sa.DateTime(timezone=True)),
        sa.Column("last_rebalanced_at", sa.DateTime(timezone=True)),
    )
    # Seed the three primary baskets
    op.execute("""
        INSERT INTO wallet_baskets (name, category, description) VALUES
        ('Tech Specialists', 'tech', 'Wallets specialising in technology markets'),
        ('Industry & Business', 'industry_business', 'Wallets specialising in business/industry markets'),
        ('Macro & Economics', 'economics_macro', 'Wallets specialising in macro/economic markets')
        ON CONFLICT (name) DO NOTHING
    """)

    # ── PRD 3: basket_members ─────────────────────────────────────────────────
    op.create_table(
        "basket_members",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "basket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallet_baskets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_address",
            sa.String(42),
            sa.ForeignKey("tracked_wallets.address", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("weight", sa.Numeric(4, 3), server_default="1.0"),
        sa.UniqueConstraint("basket_id", "wallet_address", name="uq_basket_wallet"),
    )

    # ── PRD 3: basket_signals ─────────────────────────────────────────────────
    op.create_table(
        "basket_signals",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "basket_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallet_baskets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("market_id", sa.String(66), nullable=False),
        sa.Column("consensus_side", sa.String(4), nullable=False),
        sa.Column("consensus_pct", sa.Numeric(4, 3), nullable=False),
        sa.Column("wallets_agreeing", sa.Integer, nullable=False),
        sa.Column("wallets_total", sa.Integer, nullable=False),
        sa.Column("entry_price_low", sa.Numeric(6, 4)),
        sa.Column("entry_price_high", sa.Numeric(6, 4)),
        sa.Column("market_price_at_signal", sa.Numeric(6, 4)),
        sa.Column("traded", sa.Boolean, server_default="false"),
        sa.Column(
            "position_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("positions.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
    )
    op.create_index("idx_basket_signals_market", "basket_signals", ["market_id", "created_at"])
    op.execute(
        "CREATE INDEX idx_basket_signals_untraded ON basket_signals (traded) "
        "WHERE traded = FALSE"
    )


def downgrade() -> None:
    op.drop_table("basket_signals")
    op.drop_table("basket_members")
    op.drop_table("wallet_baskets")
    op.drop_table("tracked_wallets")
    op.drop_table("positions")
    op.drop_table("trading_wallets")
    op.drop_table("base_rates")
    op.drop_table("calibration_log")
    op.drop_table("signals")
    op.drop_table("price_ticks")
    op.drop_table("markets")
