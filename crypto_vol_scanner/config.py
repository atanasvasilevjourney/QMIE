"""Pydantic settings for crypto_vol_scanner."""

from __future__ import annotations

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ScannerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CVS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Exchange
    exchange_id: str = Field(default="binanceusdm", description="ccxt exchange id")
    sandbox: bool = False
    rate_limit_concurrency: int = Field(default=8, ge=1, le=64)
    max_retries: int = Field(default=5, ge=1, le=20)
    retry_base_seconds: float = Field(default=1.0, gt=0)

    # Universe
    min_quote_volume_usd: float = Field(default=30_000_000.0, gt=0)
    quote_currency: str = "USDT"
    excluded_quote_aliases: tuple[str, ...] = ("USDC", "FDUSD", "TUSD", "USDP", "DAI")

    # Timeframes
    scan_timeframe: str = "1h"
    daily_timeframe: str = "1d"
    ohlcv_limit: int = Field(default=500, ge=100, le=1500)
    scheduler_boundary_buffer_seconds: float = Field(default=2.0, ge=0)

    # Indicator lengths
    donchian_period: int = 20
    atr_period: int = 14
    adx_period: int = 14
    vol_ratio_atr_sma_period: int = 30
    adr_lookback_days: int = 20
    rvol_period: int = 20

    # Regime thresholds
    vol_ratio_long_min: float = 1.15
    adr_used_long_vol_max: float = 0.75
    vol_ratio_short_max: float = 0.85
    adr_used_short_vol_min: float = 1.10
    adx_short_vol_max: float = 22.0

    # Entry thresholds
    long_vol_rvol_min: float = 2.0
    long_vol_clv_long_min: float = 0.75
    long_vol_clv_short_max: float = 0.25
    short_vol_rvol_max: float = 1.2

    # Risk
    account_equity_usd: float = Field(default=100_000.0, gt=0)
    risk_per_trade_pct: float = Field(default=0.75, gt=0, le=5.0)
    long_vol_stop_atr_mult: float = 1.75
    long_vol_target_r: float = 2.0
    short_vol_stop_atr_mult: float = 1.25

    # Correlation batch warning
    correlated_trigger_threshold: int = Field(default=5, ge=1)
    correlated_rank_mode_long: Literal["rvol"] = "rvol"
    correlated_rank_mode_short: Literal["vwap_zscore"] = "vwap_zscore"

    @property
    def risk_per_trade_usd(self) -> float:
        return self.account_equity_usd * (self.risk_per_trade_pct / 100.0)


settings = ScannerSettings()