"""
Unified configuration for Project Oracle.
All settings are loaded from environment variables / .env file.
Each section maps to one PRD:
  - MarketDataConfig  → PRD 1 §4.3
  - SignalConfig      → PRD 1 §3
  - ExecutionConfig   → PRD 2 §5
  - WalletIntelConfig → PRD 3 §8
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class OracleConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Database ──────────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://oracle:oracle_dev@localhost:5432/oracle"
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # ── Redis ─────────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"

    # ── Polymarket ────────────────────────────────────────────────────────────
    polymarket_private_key: str = ""
    polymarket_api_key: str = ""
    polymarket_api_secret: str = ""
    polymarket_api_passphrase: str = ""
    polymarket_clob_host: str = "https://clob.polymarket.com"
    polymarket_gamma_host: str = "https://gamma-api.polymarket.com"
    polymarket_data_host: str = "https://data-api.polymarket.com"

    # ── Polygon (PRD 3) ───────────────────────────────────────────────────────
    polygon_rpc_url: str = ""
    polygon_wss_url: str = ""

    # ── Telegram (PRD 2) ──────────────────────────────────────────────────────
    telegram_bot_token: str = ""
    telegram_allowed_user_ids: list[int] = Field(default_factory=list)

    # ── Ollama ────────────────────────────────────────────────────────────────
    ollama_host: str = "http://localhost:11434"
    ollama_primary_model: str = "llama3.3:70b-instruct-q4_K_M"
    ollama_secondary_model: str = "qwen2.5:32b"
    ollama_fast_model: str = "llama3.1:8b"
    ollama_timeout_seconds: float = 120.0

    # ── External APIs ─────────────────────────────────────────────────────────
    fred_api_key: str = ""
    twitter_bearer_token: str = ""

    # ── Signal Processing (PRD 1 §3) ──────────────────────────────────────────
    signal_rate_limit_per_hour: int = 60
    signal_dedup_ttl_seconds: int = 21600  # 6 hours
    signal_match_threshold: float = 0.65   # cosine similarity for market matching
    signal_fast_screen_threshold: float = 0.30  # minimum fast-screen relevance to proceed
    signal_llm_disagreement_threshold: float = 0.15  # flag human review if >15pp spread

    # ── Market Data (PRD 1 §2) ────────────────────────────────────────────────
    market_metadata_refresh_seconds: int = 300      # 5 min
    quality_score_refresh_seconds: int = 1800       # 30 min
    price_alert_threshold_pct: float = 0.03         # 3% move in <60s
    orderbook_cache_ttl_seconds: int = 20
    max_tracked_markets: int = 100
    market_categories: list[str] = Field(
        default=["technology", "business", "economics", "finance", "fed", "crypto"]
    )

    # ── Trading — Risk Parameters (PRD 2 §2) ──────────────────────────────────
    trading_mode: Literal["manual", "semi_auto", "full_auto"] = "manual"
    bankroll_phase: Literal["phase_1", "phase_2", "phase_3"] = "phase_1"
    max_single_market_exposure_pct: float = 0.05   # 5%
    max_category_exposure_pct: float = 0.15        # 15%
    max_daily_loss_pct: float = 0.03               # -3% → halt 24h
    max_drawdown_pct: float = 0.15                 # -15% → halt, require manual restart
    min_order_usdc: float = 5.0
    kelly_fraction_mode: Literal["quarter", "half", "full"] = "quarter"
    stop_loss_pct: float = 0.30                    # exit if position down 30%
    semi_auto_approval_timeout_seconds: int = 300  # 5 min timeout for Telegram approval
    max_open_positions_per_category: int = 5

    # ── Edge Thresholds (PRD 2 §2.1) ──────────────────────────────────────────
    @property
    def edge_threshold(self) -> float:
        """Minimum edge required to trade based on current phase."""
        thresholds = {
            "phase_1": 0.08,
            "phase_2": 0.06,
            "phase_3": 0.05,
        }
        return thresholds.get(self.bankroll_phase, 0.08)

    @property
    def edge_threshold_extension(self) -> float:
        """Minimum edge for extension/new domain markets."""
        thresholds = {
            "phase_1": 0.12,
            "phase_2": 0.10,
            "phase_3": 0.08,
        }
        return thresholds.get(self.bankroll_phase, 0.12)

    # ── Wallet Intel (PRD 3 §2.3) ─────────────────────────────────────────────
    wallet_min_closed_trades: int = 50
    wallet_min_win_rate: float = 0.55
    wallet_min_track_record_days: int = 120
    wallet_min_total_pnl_usd: float = 1_000.0
    wallet_max_avg_trades_per_month: float = 100.0
    wallet_min_avg_position_hold_days: float = 1.0
    wallet_min_deep_liquidity_ratio: float = 0.7
    wallet_discovery_refresh_hours: int = 6

    # ── Basket (PRD 3 §4) ─────────────────────────────────────────────────────
    basket_consensus_threshold: float = 0.80       # 80% basket agreement
    basket_min_wallets: int = 5
    basket_max_wallets: int = 10
    basket_min_classifier_confidence: float = 0.6

    # ── Logging ───────────────────────────────────────────────────────────────
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"

    @field_validator("telegram_allowed_user_ids", mode="before")
    @classmethod
    def _parse_user_ids(cls, v: str | list) -> list[int]:
        if isinstance(v, str):
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        return v


# Singleton — import and use `settings` everywhere
settings = OracleConfig()
