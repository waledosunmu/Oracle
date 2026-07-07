"""
ORM models for all three PRDs.
Importing this module registers all table metadata with Base.metadata,
which Alembic uses for autogenerate migrations.

PRD 1: markets, price_ticks, signals, calibration_log, base_rates
PRD 2: positions, trading_wallets
PRD 3: tracked_wallets, wallet_baskets, basket_members, basket_signals
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from oracle.db import Base

# ── PRD 1 — Market Data ───────────────────────────────────────────────────────

class Market(Base):
    """Polymarket market metadata (from Gamma API). PRD 1 §2.1.1."""

    __tablename__ = "markets"

    id: Mapped[str] = mapped_column(String(66), primary_key=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(100))
    slug: Mapped[str | None] = mapped_column(String(200))
    end_date: Mapped[datetime | None] = mapped_column()
    volume: Mapped[float | None] = mapped_column(Numeric(18, 2))
    liquidity: Mapped[float | None] = mapped_column(Numeric(18, 2))
    neg_risk: Mapped[bool] = mapped_column(Boolean, default=False)
    tick_size: Mapped[float] = mapped_column(Numeric(6, 4), default=0.01)
    # YES/NO token IDs as JSON array
    token_ids: Mapped[dict | None] = mapped_column(JSONB)
    resolution_source: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    closed: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    accepting_orders: Mapped[bool] = mapped_column(Boolean, default=True)
    market_quality_score: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB)

    __table_args__ = (
        Index("idx_markets_category", "category"),
        Index("idx_markets_active", "active", "closed"),
        Index("idx_markets_end_date", "end_date"),
    )


class PriceTick(Base):
    """Real-time price ticks from CLOB WebSocket. PRD 1 §2.1.2.
    Converted to a TimescaleDB hypertable in the migration.
    PK is composite (id, timestamp) — TimescaleDB requires the partitioning
    column in every unique constraint."""

    __tablename__ = "price_ticks"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    market_id: Mapped[str] = mapped_column(String(66), nullable=False)
    token_id: Mapped[str] = mapped_column(String(80), nullable=False)
    price: Mapped[float] = mapped_column(Numeric(8, 4), nullable=False)
    side: Mapped[str | None] = mapped_column(String(4))  # YES / NO
    size: Mapped[float | None] = mapped_column(Numeric(18, 2))
    timestamp: Mapped[datetime] = mapped_column(primary_key=True)

    __table_args__ = (
        Index("idx_price_ticks_market", "market_id", "timestamp"),
    )


# ── PRD 1 — Signal Intelligence ───────────────────────────────────────────────

class Signal(Base):
    """Ingested news/data signals and their processing state. PRD 1 §3."""

    __tablename__ = "signals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    signal_type: Mapped[str] = mapped_column(String(30), nullable=False)
    # breaking_news | data_release | official_statement | analyst_opinion | rumor | social_sentiment
    source_reliability: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column()
    # Matched market IDs (array)
    matched_market_ids: Mapped[list | None] = mapped_column(JSONB)
    # Ensemble result
    ensemble_probability: Mapped[float | None] = mapped_column(Numeric(5, 4))
    ensemble_confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    edge_vs_market: Mapped[float | None] = mapped_column(Numeric(6, 4))
    already_priced_in: Mapped[float | None] = mapped_column(Numeric(4, 3))
    # Per-model estimates stored as JSON
    model_estimates: Mapped[dict | None] = mapped_column(JSONB)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # pending | processed | discarded | traded
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column()

    __table_args__ = (
        Index("idx_signals_hash", "content_hash"),
        Index("idx_signals_status", "status", "created_at"),
        Index(
            "idx_signals_edge",
            "edge_vs_market",
            postgresql_where="status = 'processed'",
        ),
    )


class CalibrationLog(Base):
    """Per-model probability estimates for Brier score tracking. PRD 1 §3.2.4."""

    __tablename__ = "calibration_log"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("signals.id", ondelete="SET NULL")
    )
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    market_id: Mapped[str] = mapped_column(String(66), nullable=False)
    estimated_probability: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    market_price_at_time: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3))
    actual_outcome: Mapped[float | None] = mapped_column(Numeric(3, 2))  # 1.0 or 0.0
    brier_score: Mapped[float | None] = mapped_column(Numeric(6, 4))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column()


class BaseRate(Base):
    """Historical resolution rates by market category. PRD 1 §3.2.4."""

    __tablename__ = "base_rates"

    category: Mapped[str] = mapped_column(String(50), primary_key=True)
    resolution_rate: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_updated: Mapped[datetime] = mapped_column(server_default=func.now())


# ── PRD 2 — Execution Engine ──────────────────────────────────────────────────

class TradingWallet(Base):
    """Multi-wallet tracking for stealth execution. PRD 2 §3.2."""

    __tablename__ = "trading_wallets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    address: Mapped[str] = mapped_column(String(42), unique=True, nullable=False)
    alias: Mapped[str | None] = mapped_column(String(100))
    api_key: Mapped[str | None] = mapped_column(String(200))
    api_secret: Mapped[str | None] = mapped_column(String(200))
    api_passphrase: Mapped[str | None] = mapped_column(String(200))
    usdc_balance: Mapped[float] = mapped_column(Numeric(14, 2), default=0.0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    daily_pnl: Mapped[float] = mapped_column(Numeric(12, 2), default=0.0)
    assigned_categories: Mapped[list | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    positions: Mapped[list[Position]] = relationship(
        "Position", back_populates="wallet"
    )


class Position(Base):
    """Open and closed trading positions. PRD 2 §4.1."""

    __tablename__ = "positions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    market_id: Mapped[str] = mapped_column(String(66), nullable=False)
    wallet_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("trading_wallets.id", ondelete="SET NULL")
    )
    side: Mapped[str] = mapped_column(String(4), nullable=False)  # YES / NO
    shares: Mapped[float] = mapped_column(Numeric(18, 6), nullable=False)
    avg_entry_price: Mapped[float] = mapped_column(Numeric(8, 4), nullable=False)
    current_price: Mapped[float | None] = mapped_column(Numeric(8, 4))
    unrealized_pnl: Mapped[float | None] = mapped_column(Numeric(12, 2))
    realized_pnl: Mapped[float | None] = mapped_column(Numeric(12, 2))
    strategy: Mapped[str] = mapped_column(String(30), nullable=False)
    # info_arb | copy_trade | market_making
    category: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="open")
    # open | closed | resolving
    close_reason: Mapped[str | None] = mapped_column(String(30))
    # resolution | stop_loss | take_profit | manual | edge_erosion
    opened_at: Mapped[datetime] = mapped_column(server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column()
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB)

    wallet: Mapped[TradingWallet | None] = relationship(
        "TradingWallet", back_populates="positions"
    )

    __table_args__ = (
        Index("idx_positions_open", "status", postgresql_where="status = 'open'"),
        Index("idx_positions_strategy", "strategy", "status"),
        Index("idx_positions_market", "market_id", "status"),
    )


# ── PRD 3 — Wallet Intelligence ───────────────────────────────────────────────

class TrackedWallet(Base):
    """Discovered and evaluated trader wallets. PRD 3 §2.4."""

    __tablename__ = "tracked_wallets"

    address: Mapped[str] = mapped_column(String(42), primary_key=True)
    alias: Mapped[str | None] = mapped_column(String(100))

    # Performance metrics
    total_pnl: Mapped[float | None] = mapped_column(Numeric(14, 2))
    win_rate: Mapped[float | None] = mapped_column(Numeric(5, 4))
    total_trades: Mapped[int] = mapped_column(Integer, default=0)
    total_wins: Mapped[int] = mapped_column(Integer, default=0)
    total_losses: Mapped[int] = mapped_column(Integer, default=0)
    avg_position_size_usdc: Mapped[float | None] = mapped_column(Numeric(10, 2))
    avg_hold_period_hours: Mapped[float | None] = mapped_column(Numeric(10, 2))
    sharpe_ratio: Mapped[float | None] = mapped_column(Numeric(6, 3))
    max_drawdown_pct: Mapped[float | None] = mapped_column(Numeric(5, 4))

    # Behavioural metrics
    avg_trades_per_month: Mapped[float | None] = mapped_column(Numeric(6, 1))
    primary_categories: Mapped[list | None] = mapped_column(ARRAY(Text))
    deep_liquidity_ratio: Mapped[float | None] = mapped_column(Numeric(5, 4))
    accumulation_pattern: Mapped[str | None] = mapped_column(String(20))
    # gradual | lump_sum | mixed
    active_hours_utc: Mapped[list | None] = mapped_column(ARRAY(Integer))

    # Classification
    wallet_type: Mapped[str] = mapped_column(String(20), nullable=False, default="unknown")
    # informed_trader | bot | insider | gambler | market_maker | unknown
    confidence_in_type: Mapped[float | None] = mapped_column(Numeric(3, 2))
    is_basket_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    behavioral_fingerprint: Mapped[str | None] = mapped_column(String(64))

    # Tracking state
    tracking_status: Mapped[str] = mapped_column(String(20), default="discovered")
    # discovered | evaluating | tracked | basket_member | rejected | dormant
    last_trade_detected_at: Mapped[datetime | None] = mapped_column()
    last_evaluated_at: Mapped[datetime | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB)

    __table_args__ = (
        Index(
            "idx_wallets_eligible",
            "is_basket_eligible",
            postgresql_where="is_basket_eligible = TRUE",
        ),
        Index("idx_wallets_type", "wallet_type"),
    )


class WalletBasket(Base):
    """Topic-based wallet baskets for consensus copy trading. PRD 3 §4."""

    __tablename__ = "wallet_baskets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    # tech | industry_business | economics_macro
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    consensus_threshold: Mapped[float] = mapped_column(Numeric(4, 3), default=0.80)
    combined_win_rate: Mapped[float | None] = mapped_column(Numeric(5, 4))
    combined_sharpe: Mapped[float | None] = mapped_column(Numeric(6, 3))
    wallet_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    last_signal_at: Mapped[datetime | None] = mapped_column()
    last_rebalanced_at: Mapped[datetime | None] = mapped_column()

    members: Mapped[list[BasketMember]] = relationship(
        "BasketMember", back_populates="basket"
    )
    signals: Mapped[list[BasketSignal]] = relationship(
        "BasketSignal", back_populates="basket"
    )


class BasketMember(Base):
    """Association between a wallet and a basket. PRD 3 §4."""

    __tablename__ = "basket_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    basket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wallet_baskets.id", ondelete="CASCADE")
    )
    wallet_address: Mapped[str] = mapped_column(
        String(42), ForeignKey("tracked_wallets.address", ondelete="CASCADE")
    )
    added_at: Mapped[datetime] = mapped_column(server_default=func.now())
    weight: Mapped[float] = mapped_column(Numeric(4, 3), default=1.0)

    basket: Mapped[WalletBasket] = relationship("WalletBasket", back_populates="members")

    __table_args__ = (
        UniqueConstraint("basket_id", "wallet_address", name="uq_basket_wallet"),
    )


class BasketSignal(Base):
    """Emitted trade signals from basket consensus detection. PRD 3 §4.1."""

    __tablename__ = "basket_signals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    basket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wallet_baskets.id", ondelete="CASCADE")
    )
    market_id: Mapped[str] = mapped_column(String(66), nullable=False)
    consensus_side: Mapped[str] = mapped_column(String(4), nullable=False)  # YES / NO
    consensus_pct: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False)
    wallets_agreeing: Mapped[int] = mapped_column(Integer, nullable=False)
    wallets_total: Mapped[int] = mapped_column(Integer, nullable=False)
    # Entry price band
    entry_price_low: Mapped[float | None] = mapped_column(Numeric(6, 4))
    entry_price_high: Mapped[float | None] = mapped_column(Numeric(6, 4))
    market_price_at_signal: Mapped[float | None] = mapped_column(Numeric(6, 4))
    traded: Mapped[bool] = mapped_column(Boolean, default=False)
    position_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("positions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column()

    basket: Mapped[WalletBasket] = relationship("WalletBasket", back_populates="signals")

    __table_args__ = (
        Index("idx_basket_signals_market", "market_id", "created_at"),
        Index(
            "idx_basket_signals_untraded",
            "traded",
            postgresql_where="traded = FALSE",
        ),
    )
