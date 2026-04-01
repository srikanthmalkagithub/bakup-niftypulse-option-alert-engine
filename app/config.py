"""Application configuration and environment loading."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

from dotenv import load_dotenv


@dataclass(frozen=True)
class TelegramConfig:
    enabled: bool
    bot_token: str
    chat_id: str
    gamma_bot_token: str
    gamma_chat_id: str
    scalp_bot_token: str
    scalp_chat_id: str
    dedupe_window_seconds: int


@dataclass(frozen=True)
class MarketConfig:
    provider: str
    api_key: str
    access_token: str
    underlying_symbol: str
    options_exchange: str
    expiry_code: str
    strike_step: int
    strikes_each_side: int


@dataclass(frozen=True)
class RuntimeConfig:
    poll_seconds: int
    market_open_time: str
    market_close_time: str
    timezone: str
    mode: str
    log_level: str
    log_file: str
    quote_stale_seconds: int
    send_hold_alerts: bool


@dataclass(frozen=True)
class GammaConfig:
    enabled: bool
    buy_min_score: int
    wait_min_score: int
    premium_min: float
    premium_max: float
    target_1_pct: float
    target_2_pct: float
    stoploss_pct: float
    trailing_stop_pct: float
    max_hold_minutes: int
    momentum_stall_cycles: int
    partial_exit_1_pct: float
    partial_exit_2_pct: float
    reversal_drop_pct: float
    invalidation_buffer_pct: float
    reentry_cooldown_minutes: int
    reentry_min_move_pct: float


@dataclass(frozen=True)
class ScalpingConfig:
    enabled: bool
    premium_min: float
    premium_max: float
    target_pct: float
    stoploss_pct: float
    target2_multiplier: float
    trailing_stop_pct: float
    max_hold_minutes: int
    momentum_stall_cycles: int
    momentum_progress_pct: float
    breakdown_buffer_pct: float
    time_exit_min_progress_pct: float
    reentry_cooldown_minutes: int
    reentry_min_move_pct: float
    min_entry_score: int = 4
    wait_entry_score: int = 2
    min_spot_move_pct: float = 0.0015


@dataclass(frozen=True)
class TrapFilterConfig:
    trap_enabled: bool = True
    block_threshold: float = 0.75
    wait_threshold: float = 0.50
    premium_spot_div_threshold: float = 0.40
    weak_follow_through_threshold: float = 0.35
    oi_trap_threshold: float = 0.40
    vwap_trap_threshold: float = 0.45
    reversal_risk_threshold: float = 0.50
    confidence_penalty_high: float = 0.30
    confidence_penalty_medium: float = 0.15


@dataclass(frozen=True)
class AppConfig:
    market: MarketConfig
    telegram: TelegramConfig
    runtime: RuntimeConfig
    gamma: GammaConfig
    scalping: ScalpingConfig
    trap_filter: TrapFilterConfig = field(default_factory=TrapFilterConfig)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _required_env(name: str, value: Optional[str]) -> str:
    if value and value.strip():
        return value.strip()
    raise ValueError(f"Missing required environment variable: {name}")


def _in_unit_interval(name: str, value: float) -> None:
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1.")


def load_config() -> AppConfig:
    """Load and validate all runtime configuration."""
    load_dotenv()

    market = MarketConfig(
        provider=os.getenv("MARKET_DATA_PROVIDER", "kite").strip().lower(),
        api_key=os.getenv("KITE_API_KEY", "").strip(),
        access_token=os.getenv("KITE_ACCESS_TOKEN", "").strip(),
        underlying_symbol=os.getenv("UNDERLYING_SYMBOL", "NSE:NIFTY 50").strip(),
        options_exchange=os.getenv("OPTIONS_EXCHANGE", "NFO").strip(),
        expiry_code=os.getenv("EXPIRY_CODE", "30MAR").strip().upper(),
        strike_step=int(os.getenv("STRIKE_STEP", "50")),
        strikes_each_side=int(os.getenv("STRIKES_EACH_SIDE", "3")),
    )

    telegram = TelegramConfig(
        enabled=_env_bool("TELEGRAM_ENABLED", True),
        bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        gamma_bot_token=os.getenv("TELEGRAM_GAMMA_BOT_TOKEN", "").strip(),
        gamma_chat_id=os.getenv("TELEGRAM_GAMMA_CHAT_ID", "").strip(),
        scalp_bot_token=os.getenv("TELEGRAM_SCALP_BOT_TOKEN", "").strip(),
        scalp_chat_id=os.getenv("TELEGRAM_SCALP_CHAT_ID", "").strip(),
        dedupe_window_seconds=int(os.getenv("TELEGRAM_DEDUPE_WINDOW_SECONDS", "180")),
    )

    runtime = RuntimeConfig(
        poll_seconds=int(os.getenv("POLL_SECONDS", "60")),
        market_open_time=os.getenv("MARKET_OPEN_TIME", "09:15").strip(),
        market_close_time=os.getenv("MARKET_CLOSE_TIME", "15:30").strip(),
        timezone=os.getenv("MARKET_TIMEZONE", "Asia/Kolkata").strip(),
        mode=os.getenv("RUN_MODE", "both").strip().lower(),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        log_file=os.getenv("LOG_FILE", "logs/app.log").strip(),
        quote_stale_seconds=int(os.getenv("QUOTE_STALE_SECONDS", "180")),
        send_hold_alerts=_env_bool("SEND_HOLD_ALERTS", False),
    )

    gamma = GammaConfig(
        enabled=_env_bool("GAMMA_ENABLED", True),
        buy_min_score=int(os.getenv("GAMMA_BUY_MIN_SCORE", "6")),
        wait_min_score=int(os.getenv("GAMMA_WAIT_MIN_SCORE", "4")),
        premium_min=float(os.getenv("GAMMA_PREMIUM_MIN", "5")),
        premium_max=float(os.getenv("GAMMA_PREMIUM_MAX", "20")),
        target_1_pct=float(os.getenv("GAMMA_TARGET_1_PCT", "0.20")),
        target_2_pct=float(os.getenv("GAMMA_TARGET_2_PCT", "0.35")),
        stoploss_pct=float(os.getenv("GAMMA_STOPLOSS_PCT", "0.12")),
        trailing_stop_pct=float(os.getenv("GAMMA_TRAILING_STOP_PCT", "0.10")),
        max_hold_minutes=int(os.getenv("GAMMA_MAX_HOLD_MINUTES", "45")),
        momentum_stall_cycles=int(os.getenv("GAMMA_MOMENTUM_STALL_CYCLES", "4")),
        partial_exit_1_pct=float(os.getenv("GAMMA_PARTIAL_EXIT_1_PCT", "0.40")),
        partial_exit_2_pct=float(os.getenv("GAMMA_PARTIAL_EXIT_2_PCT", "0.40")),
        reversal_drop_pct=float(os.getenv("GAMMA_REVERSAL_DROP_PCT", "0.12")),
        invalidation_buffer_pct=float(os.getenv("GAMMA_INVALIDATION_BUFFER_PCT", "0.0015")),
        reentry_cooldown_minutes=int(os.getenv("GAMMA_REENTRY_COOLDOWN_MINUTES", "15")),
        reentry_min_move_pct=float(os.getenv("GAMMA_REENTRY_MIN_MOVE_PCT", "0.05")),
    )

    scalping = ScalpingConfig(
        enabled=_env_bool("SCALPING_ENABLED", True),
        premium_min=float(os.getenv("SCALP_PREMIUM_MIN", "8")),
        premium_max=float(os.getenv("SCALP_PREMIUM_MAX", "25")),
        target_pct=float(os.getenv("SCALP_TARGET_PCT", "0.20")),
        stoploss_pct=float(os.getenv("SCALP_STOPLOSS_PCT", "0.10")),
        target2_multiplier=float(os.getenv("SCALP_TARGET2_MULTIPLIER", "2.0")),
        trailing_stop_pct=float(os.getenv("SCALP_TRAILING_STOP_PCT", "0.08")),
        max_hold_minutes=int(os.getenv("SCALP_MAX_HOLD_MINUTES", "12")),
        momentum_stall_cycles=int(os.getenv("SCALP_MOMENTUM_STALL_CYCLES", "3")),
        momentum_progress_pct=float(os.getenv("SCALP_MOMENTUM_PROGRESS_PCT", "0.03")),
        breakdown_buffer_pct=float(os.getenv("SCALP_BREAKDOWN_BUFFER_PCT", "0.0015")),
        time_exit_min_progress_pct=float(os.getenv("SCALP_TIME_EXIT_MIN_PROGRESS_PCT", "0.03")),
        reentry_cooldown_minutes=int(os.getenv("SCALP_REENTRY_COOLDOWN_MINUTES", "8")),
        reentry_min_move_pct=float(os.getenv("SCALP_REENTRY_MIN_MOVE_PCT", "0.03")),
        min_entry_score=int(os.getenv("SCALP_MIN_ENTRY_SCORE", "4")),
        wait_entry_score=int(os.getenv("SCALP_WAIT_ENTRY_SCORE", "2")),
        min_spot_move_pct=float(os.getenv("SCALP_MIN_SPOT_MOVE_PCT", "0.0015")),
    )

    trap_filter = TrapFilterConfig(
        trap_enabled=_env_bool("TRAP_ENABLED", True),
        block_threshold=float(os.getenv("TRAP_BLOCK_THRESHOLD", "0.75")),
        wait_threshold=float(os.getenv("TRAP_WAIT_THRESHOLD", "0.50")),
        premium_spot_div_threshold=float(os.getenv("TRAP_PREMIUM_SPOT_DIV_THRESHOLD", "0.40")),
        weak_follow_through_threshold=float(os.getenv("TRAP_WEAK_FOLLOW_THROUGH_THRESHOLD", "0.35")),
        oi_trap_threshold=float(os.getenv("TRAP_OI_TRAP_THRESHOLD", "0.40")),
        vwap_trap_threshold=float(os.getenv("TRAP_VWAP_TRAP_THRESHOLD", "0.45")),
        reversal_risk_threshold=float(os.getenv("TRAP_REVERSAL_RISK_THRESHOLD", "0.50")),
        confidence_penalty_high=float(os.getenv("TRAP_CONFIDENCE_PENALTY_HIGH", "0.30")),
        confidence_penalty_medium=float(os.getenv("TRAP_CONFIDENCE_PENALTY_MEDIUM", "0.15")),
    )

    validate_config(market, telegram, runtime, gamma, scalping, trap_filter)
    return AppConfig(
        market=market,
        telegram=telegram,
        runtime=runtime,
        gamma=gamma,
        scalping=scalping,
        trap_filter=trap_filter,
    )


def validate_config(
    market: MarketConfig,
    telegram: TelegramConfig,
    runtime: RuntimeConfig,
    gamma: GammaConfig,
    scalping: ScalpingConfig,
    trap_filter: TrapFilterConfig,
) -> None:
    """Perform startup validation to fail fast on unsafe settings."""
    if market.provider != "kite":
        raise ValueError("Only MARKET_DATA_PROVIDER=kite is currently supported.")

    _required_env("KITE_API_KEY", market.api_key)
    _required_env("KITE_ACCESS_TOKEN", market.access_token)

    if telegram.enabled:
        has_default_route = bool(telegram.bot_token and telegram.chat_id)
        has_gamma_route = bool(telegram.gamma_bot_token and telegram.gamma_chat_id)
        has_scalp_route = bool(telegram.scalp_bot_token and telegram.scalp_chat_id)

        if not (has_default_route or has_gamma_route or has_scalp_route):
            raise ValueError(
                "Telegram enabled but no delivery route configured. "
                "Set TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID or strategy-specific credentials."
            )

        if gamma.enabled and not (has_default_route or has_gamma_route):
            raise ValueError(
                "Gamma alerts enabled but no gamma/default Telegram route configured. "
                "Set TELEGRAM_GAMMA_BOT_TOKEN + TELEGRAM_GAMMA_CHAT_ID or default TELEGRAM_* values."
            )

        if scalping.enabled and not (has_default_route or has_scalp_route):
            raise ValueError(
                "Scalping alerts enabled but no scalp/default Telegram route configured. "
                "Set TELEGRAM_SCALP_BOT_TOKEN + TELEGRAM_SCALP_CHAT_ID or default TELEGRAM_* values."
            )

    if runtime.mode not in {"gamma", "scalp", "both"}:
        raise ValueError("RUN_MODE must be one of: gamma, scalp, both.")

    if runtime.poll_seconds <= 0:
        raise ValueError("POLL_SECONDS must be greater than 0.")

    if runtime.quote_stale_seconds <= 0:
        raise ValueError("QUOTE_STALE_SECONDS must be greater than 0.")

    if market.strike_step <= 0:
        raise ValueError("STRIKE_STEP must be greater than 0.")

    if market.strikes_each_side < 1:
        raise ValueError("STRIKES_EACH_SIDE must be >= 1.")

    if gamma.wait_min_score > gamma.buy_min_score:
        raise ValueError("GAMMA_WAIT_MIN_SCORE must be <= GAMMA_BUY_MIN_SCORE.")

    if gamma.premium_min > gamma.premium_max:
        raise ValueError("GAMMA_PREMIUM_MIN must be <= GAMMA_PREMIUM_MAX.")

    if scalping.premium_min > scalping.premium_max:
        raise ValueError("SCALP_PREMIUM_MIN must be <= SCALP_PREMIUM_MAX.")

    if scalping.wait_entry_score > scalping.min_entry_score:
        raise ValueError("SCALP_WAIT_ENTRY_SCORE must be <= SCALP_MIN_ENTRY_SCORE.")

    for name, value in {
        "GAMMA_TARGET_1_PCT": gamma.target_1_pct,
        "GAMMA_TARGET_2_PCT": gamma.target_2_pct,
        "GAMMA_STOPLOSS_PCT": gamma.stoploss_pct,
        "GAMMA_TRAILING_STOP_PCT": gamma.trailing_stop_pct,
        "GAMMA_PARTIAL_EXIT_1_PCT": gamma.partial_exit_1_pct,
        "GAMMA_PARTIAL_EXIT_2_PCT": gamma.partial_exit_2_pct,
        "GAMMA_REVERSAL_DROP_PCT": gamma.reversal_drop_pct,
        "GAMMA_INVALIDATION_BUFFER_PCT": gamma.invalidation_buffer_pct,
        "GAMMA_REENTRY_MIN_MOVE_PCT": gamma.reentry_min_move_pct,
        "SCALP_TARGET_PCT": scalping.target_pct,
        "SCALP_STOPLOSS_PCT": scalping.stoploss_pct,
        "SCALP_TRAILING_STOP_PCT": scalping.trailing_stop_pct,
        "SCALP_MOMENTUM_PROGRESS_PCT": scalping.momentum_progress_pct,
        "SCALP_BREAKDOWN_BUFFER_PCT": scalping.breakdown_buffer_pct,
        "SCALP_TIME_EXIT_MIN_PROGRESS_PCT": scalping.time_exit_min_progress_pct,
        "SCALP_REENTRY_MIN_MOVE_PCT": scalping.reentry_min_move_pct,
        "SCALP_MIN_SPOT_MOVE_PCT": scalping.min_spot_move_pct,
        "TRAP_BLOCK_THRESHOLD": trap_filter.block_threshold,
        "TRAP_WAIT_THRESHOLD": trap_filter.wait_threshold,
        "TRAP_PREMIUM_SPOT_DIV_THRESHOLD": trap_filter.premium_spot_div_threshold,
        "TRAP_WEAK_FOLLOW_THROUGH_THRESHOLD": trap_filter.weak_follow_through_threshold,
        "TRAP_OI_TRAP_THRESHOLD": trap_filter.oi_trap_threshold,
        "TRAP_VWAP_TRAP_THRESHOLD": trap_filter.vwap_trap_threshold,
        "TRAP_REVERSAL_RISK_THRESHOLD": trap_filter.reversal_risk_threshold,
        "TRAP_CONFIDENCE_PENALTY_HIGH": trap_filter.confidence_penalty_high,
        "TRAP_CONFIDENCE_PENALTY_MEDIUM": trap_filter.confidence_penalty_medium,
    }.items():
        _in_unit_interval(name, value)

    if gamma.max_hold_minutes <= 0 or scalping.max_hold_minutes <= 0:
        raise ValueError("Max hold minutes must be greater than 0 for both strategies.")

    if gamma.momentum_stall_cycles < 1 or scalping.momentum_stall_cycles < 1:
        raise ValueError("Momentum stall cycles must be >= 1.")

    if scalping.min_entry_score < 1 or scalping.wait_entry_score < 0:
        raise ValueError("Scalp score thresholds must be non-negative and entry score must be >= 1.")

    if gamma.reentry_cooldown_minutes < 0 or scalping.reentry_cooldown_minutes < 0:
        raise ValueError("Reentry cooldown minutes must be >= 0.")

    if trap_filter.wait_threshold > trap_filter.block_threshold:
        raise ValueError("TRAP_WAIT_THRESHOLD must be <= TRAP_BLOCK_THRESHOLD.")
