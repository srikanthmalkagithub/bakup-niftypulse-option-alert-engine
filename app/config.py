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
class StreamConfig:
    enabled: bool
    scalp_interval_ms: int
    gamma_interval_ms: int
    heartbeat_stale_seconds: int
    scalp_quote_stale_seconds: int
    gamma_quote_stale_seconds: int
    reconnect_min_backoff_seconds: int
    reconnect_max_backoff_seconds: int
    fallback_to_rest_for_gamma: bool
    manage_only_on_stream_stale: bool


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
    min_breakout_expansion_score: float = 0.68
    min_range_escape_score: float = 0.64
    min_acceleration_score: float = 0.66
    min_participation_proxy: float = 0.95
    max_false_breakout_risk: float = 0.48
    allow_early_breakout_entry: bool = False
    max_premium_chase_pct: float = 0.22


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
    allow_range_fades: bool = False
    min_pullback_quality: float = 0.52
    min_vwap_reclaim_score: float = 0.58
    min_micro_breakout_score: float = 0.6
    block_if_too_extended: bool = True
    max_premium_chase_pct: float = 0.18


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
class TimeWindowConfig:
    morning_open_start: str = "09:15"
    morning_open_end: str = "10:15"
    mid_morning_end: str = "11:45"
    lunch_block_start: str = "11:45"
    lunch_block_end: str = "13:45"
    late_day_start: str = "13:45"
    entry_cutoff_time: str = "15:20"


@dataclass(frozen=True)
class RegimeConfig:
    min_trend_score: float = 0.58
    min_expansion_score: float = 0.68
    max_choppy_score: float = 0.62
    min_confidence: float = 0.45


@dataclass(frozen=True)
class BreakoutConfig:
    range_lookback_bars: int = 5
    min_spot_move_pct: float = 0.0025
    min_volume_multiplier: float = 1.1
    min_premium_expansion_pct: float = 0.10
    confirm_ticks: int = 2
    early_mode_enabled: bool = True
    false_move_wick_threshold: float = 0.55
    allow_during_lunch: bool = True
    allow_outside_time_window: bool = False


@dataclass(frozen=True)
class RiskConfig:
    max_scalp_entries_per_day: int = 6
    max_gamma_entries_per_day: int = 4
    max_consecutive_failed_breakouts: int = 2
    post_stop_cooldown_minutes: int = 12
    same_direction_reentry_cooldown_minutes: int = 10
    max_daily_loss_pct: float = 2.5
    min_reward_to_risk: float = 1.3
    max_trades_per_day: int = 8
    max_consecutive_losses: int = 3
    max_capital_per_trade: float = 25000.0
    position_risk_pct: float = 0.01


@dataclass(frozen=True)
class RoutingConfig:
    morning_priority_strategy: str = "scalp"
    late_day_priority_strategy: str = "gamma"
    allow_scalp_in_late_day: bool = False
    allow_gamma_in_opening_window: bool = False


@dataclass(frozen=True)
class TriggerConfig:
    min_confidence: float = 0.56
    confirm_ticks: int = 2
    early_entry_allowed: bool = False
    max_wick_ratio: float = 0.58
    max_extension_pct: float = 0.0045


@dataclass(frozen=True)
class AlignmentConfig:
    block_scalp_when_gamma_priority: bool = True
    block_gamma_if_router_not_approved: bool = True
    lunch_allow_only_confirmed_gamma_triggers: bool = True
    min_score: float = 0.62
    failed_breakout_fast_block_cooldown_minutes: int = 8


@dataclass(frozen=True)
class ExecutionConfig:
    max_spread_pct: float = 0.012
    max_slippage_pct: float = 0.01
    market_max_slippage_pct: float = 0.015
    scalp_persistence_ticks: int = 2
    gamma_persistence_ticks: int = 1
    late_day_acceleration_ticks: int = 1
    limit_retry_count: int = 2
    limit_price_improve_pct: float = 0.002
    cancel_move_away_pct: float = 0.004
    fallback_spread_pct: float = 0.006
    force_exit_time: str = "15:25"
    scalp_partial_exit_pct: float = 0.5
    gamma_partial_exit_pct: float = 0.5
    break_even_buffer_pct: float = 0.001


@dataclass(frozen=True)
class ReportConfig:
    default_quantity: int = 50
    audit_dir: str = "logs/signal_audit"
    report_dir: str = "logs/reports"
    app_log_path: str = "logs/app.log"


@dataclass(frozen=True)
class AlertConfig:
    wait_alert_suppression_enabled: bool = True
    wait_alert_max_consecutive: int = 3
    wait_alert_heartbeat_minutes: int = 10
    wait_alert_confidence_bucket: int = 5


@dataclass(frozen=True)
class AppConfig:
    market: MarketConfig
    telegram: TelegramConfig
    runtime: RuntimeConfig
    stream: StreamConfig
    gamma: GammaConfig
    scalping: ScalpingConfig
    trap_filter: TrapFilterConfig = field(default_factory=TrapFilterConfig)
    time_windows: TimeWindowConfig = field(default_factory=TimeWindowConfig)
    regime: RegimeConfig = field(default_factory=RegimeConfig)
    breakout: BreakoutConfig = field(default_factory=BreakoutConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    routing: RoutingConfig = field(default_factory=RoutingConfig)
    trigger: TriggerConfig = field(default_factory=TriggerConfig)
    alignment: AlignmentConfig = field(default_factory=AlignmentConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    report: ReportConfig = field(default_factory=ReportConfig)
    alerting: AlertConfig = field(default_factory=AlertConfig)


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


def _parse_hhmm(name: str, value: str) -> tuple[int, int]:
    try:
        hour, minute = value.split(":", 1)
        parsed = (int(hour), int(minute))
    except (ValueError, AttributeError) as exc:
        raise ValueError(f"{name} must be formatted as HH:MM.") from exc

    hour, minute = parsed
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"{name} must be a valid 24-hour time.")
    return parsed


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
    stream = StreamConfig(
        enabled=_env_bool("STREAMING_ENABLED", False),
        scalp_interval_ms=int(os.getenv("SCALP_STREAM_INTERVAL_MS", "1000")),
        gamma_interval_ms=int(os.getenv("GAMMA_STREAM_INTERVAL_MS", "2000")),
        heartbeat_stale_seconds=int(os.getenv("STREAM_HEARTBEAT_STALE_SECONDS", "3")),
        scalp_quote_stale_seconds=int(os.getenv("SCALP_QUOTE_STALE_SECONDS", "3")),
        gamma_quote_stale_seconds=int(os.getenv("GAMMA_QUOTE_STALE_SECONDS", "5")),
        reconnect_min_backoff_seconds=int(os.getenv("STREAM_RECONNECT_MIN_BACKOFF_SECONDS", "1")),
        reconnect_max_backoff_seconds=int(os.getenv("STREAM_RECONNECT_MAX_BACKOFF_SECONDS", "30")),
        fallback_to_rest_for_gamma=_env_bool("STREAM_FALLBACK_TO_REST_FOR_GAMMA", True),
        manage_only_on_stream_stale=_env_bool("STREAM_MANAGE_ONLY_ON_STALE", True),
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
        min_breakout_expansion_score=float(os.getenv("GAMMA_MIN_BREAKOUT_EXPANSION_SCORE", "0.68")),
        min_range_escape_score=float(os.getenv("GAMMA_MIN_RANGE_ESCAPE_SCORE", "0.64")),
        min_acceleration_score=float(os.getenv("GAMMA_MIN_ACCELERATION_SCORE", "0.66")),
        min_participation_proxy=float(os.getenv("GAMMA_MIN_PARTICIPATION_PROXY", "0.95")),
        max_false_breakout_risk=float(os.getenv("GAMMA_MAX_FALSE_BREAKOUT_RISK", "0.48")),
        allow_early_breakout_entry=_env_bool("GAMMA_ALLOW_EARLY_BREAKOUT_ENTRY", False),
        max_premium_chase_pct=float(os.getenv("GAMMA_MAX_PREMIUM_CHASE_PCT", "0.22")),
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
        allow_range_fades=_env_bool("SCALP_ALLOW_RANGE_FADES", False),
        min_pullback_quality=float(os.getenv("SCALP_MIN_PULLBACK_QUALITY", "0.52")),
        min_vwap_reclaim_score=float(os.getenv("SCALP_MIN_VWAP_RECLAIM_SCORE", "0.58")),
        min_micro_breakout_score=float(os.getenv("SCALP_MIN_MICRO_BREAKOUT_SCORE", "0.60")),
        block_if_too_extended=_env_bool("SCALP_BLOCK_IF_TOO_EXTENDED", True),
        max_premium_chase_pct=float(os.getenv("SCALP_MAX_PREMIUM_CHASE_PCT", "0.18")),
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

    time_windows = TimeWindowConfig(
        morning_open_start=os.getenv("MORNING_OPEN_START", "09:15").strip(),
        morning_open_end=os.getenv("MORNING_OPEN_END", "10:15").strip(),
        mid_morning_end=os.getenv("MID_MORNING_END", "11:45").strip(),
        lunch_block_start=os.getenv("LUNCH_BLOCK_START", "11:45").strip(),
        lunch_block_end=os.getenv("LUNCH_BLOCK_END", "13:45").strip(),
        late_day_start=os.getenv("LATE_DAY_START", "13:45").strip(),
        entry_cutoff_time=os.getenv("ENTRY_CUTOFF_TIME", "15:20").strip(),
    )

    regime = RegimeConfig(
        min_trend_score=float(os.getenv("REGIME_MIN_TREND_SCORE", "0.58")),
        min_expansion_score=float(os.getenv("REGIME_MIN_EXPANSION_SCORE", "0.68")),
        max_choppy_score=float(os.getenv("REGIME_MAX_CHOPPY_SCORE", "0.62")),
        min_confidence=float(os.getenv("REGIME_MIN_CONFIDENCE", "0.45")),
    )

    breakout = BreakoutConfig(
        range_lookback_bars=int(os.getenv("BREAKOUT_RANGE_LOOKBACK_BARS", "5")),
        min_spot_move_pct=float(os.getenv("BREAKOUT_MIN_SPOT_MOVE_PCT", "0.0025")),
        min_volume_multiplier=float(os.getenv("BREAKOUT_MIN_VOLUME_MULTIPLIER", "1.10")),
        min_premium_expansion_pct=float(os.getenv("BREAKOUT_MIN_PREMIUM_EXPANSION_PCT", "0.10")),
        confirm_ticks=int(os.getenv("BREAKOUT_CONFIRM_TICKS", "2")),
        early_mode_enabled=_env_bool("BREAKOUT_EARLY_MODE_ENABLED", True),
        false_move_wick_threshold=float(os.getenv("BREAKOUT_FALSE_MOVE_WICK_THRESHOLD", "0.55")),
        allow_during_lunch=_env_bool("BREAKOUT_ALLOW_DURING_LUNCH", True),
        allow_outside_time_window=_env_bool("BREAKOUT_ALLOW_OUTSIDE_TIME_WINDOW", False),
    )

    risk = RiskConfig(
        max_scalp_entries_per_day=int(os.getenv("MAX_SCALP_ENTRIES_PER_DAY", "6")),
        max_gamma_entries_per_day=int(os.getenv("MAX_GAMMA_ENTRIES_PER_DAY", "4")),
        max_consecutive_failed_breakouts=int(os.getenv("MAX_CONSECUTIVE_FAILED_BREAKOUTS", "2")),
        post_stop_cooldown_minutes=int(os.getenv("POST_STOP_COOLDOWN_MINUTES", "12")),
        same_direction_reentry_cooldown_minutes=int(os.getenv("SAME_DIRECTION_REENTRY_COOLDOWN_MINUTES", "10")),
        max_daily_loss_pct=float(os.getenv("MAX_DAILY_LOSS_PCT", "2.5")),
        min_reward_to_risk=float(os.getenv("MIN_REWARD_TO_RISK", "1.3")),
        max_trades_per_day=int(os.getenv("MAX_TRADES_PER_DAY", "8")),
        max_consecutive_losses=int(os.getenv("MAX_CONSECUTIVE_LOSSES", "3")),
        max_capital_per_trade=float(os.getenv("MAX_CAPITAL_PER_TRADE", "25000")),
        position_risk_pct=float(os.getenv("POSITION_RISK_PCT", "0.01")),
    )

    routing = RoutingConfig(
        morning_priority_strategy=os.getenv("MORNING_PRIORITY_STRATEGY", "scalp").strip().lower(),
        late_day_priority_strategy=os.getenv("LATE_DAY_PRIORITY_STRATEGY", "gamma").strip().lower(),
        allow_scalp_in_late_day=_env_bool("ALLOW_SCALP_IN_LATE_DAY", False),
        allow_gamma_in_opening_window=_env_bool("ALLOW_GAMMA_IN_OPENING_WINDOW", False),
    )
    trigger = TriggerConfig(
        min_confidence=float(os.getenv("TRIGGER_MIN_CONFIDENCE", "0.56")),
        confirm_ticks=int(os.getenv("TRIGGER_CONFIRM_TICKS", "2")),
        early_entry_allowed=_env_bool("TRIGGER_EARLY_ENTRY_ALLOWED", False),
        max_wick_ratio=float(os.getenv("TRIGGER_MAX_WICK_RATIO", "0.58")),
        max_extension_pct=float(os.getenv("TRIGGER_MAX_EXTENSION_PCT", "0.0045")),
    )
    alignment = AlignmentConfig(
        block_scalp_when_gamma_priority=_env_bool("BLOCK_SCALP_WHEN_GAMMA_PRIORITY", True),
        block_gamma_if_router_not_approved=_env_bool("BLOCK_GAMMA_IF_ROUTER_NOT_APPROVED", True),
        lunch_allow_only_confirmed_gamma_triggers=_env_bool("LUNCH_ALLOW_ONLY_CONFIRMED_GAMMA_TRIGGERS", True),
        min_score=float(os.getenv("ALIGNMENT_MIN_SCORE", "0.62")),
        failed_breakout_fast_block_cooldown_minutes=int(os.getenv("FAILED_BREAKOUT_FAST_BLOCK_COOLDOWN_MINUTES", "8")),
    )
    execution = ExecutionConfig(
        max_spread_pct=float(os.getenv("MAX_SPREAD_PCT", "0.012")),
        max_slippage_pct=float(os.getenv("MAX_SLIPPAGE_PCT", "0.01")),
        market_max_slippage_pct=float(os.getenv("MARKET_MAX_SLIPPAGE_PCT", "0.015")),
        scalp_persistence_ticks=int(os.getenv("SCALP_PERSISTENCE_TICKS", "2")),
        gamma_persistence_ticks=int(os.getenv("GAMMA_PERSISTENCE_TICKS", "1")),
        late_day_acceleration_ticks=int(os.getenv("LATE_DAY_ACCELERATION_TICKS", "1")),
        limit_retry_count=int(os.getenv("LIMIT_RETRY_COUNT", "2")),
        limit_price_improve_pct=float(os.getenv("LIMIT_PRICE_IMPROVE_PCT", "0.002")),
        cancel_move_away_pct=float(os.getenv("CANCEL_MOVE_AWAY_PCT", "0.004")),
        fallback_spread_pct=float(os.getenv("FALLBACK_SPREAD_PCT", "0.006")),
        force_exit_time=os.getenv("FORCE_EXIT_TIME", "15:25").strip(),
        scalp_partial_exit_pct=float(os.getenv("SCALP_PARTIAL_EXIT_PCT", "0.50")),
        gamma_partial_exit_pct=float(os.getenv("GAMMA_PARTIAL_EXIT_PCT", "0.50")),
        break_even_buffer_pct=float(os.getenv("BREAK_EVEN_BUFFER_PCT", "0.001")),
    )
    report = ReportConfig(
        default_quantity=int(os.getenv("REPORT_DEFAULT_QUANTITY", "50")),
        audit_dir=os.getenv("REPORT_AUDIT_DIR", "logs/signal_audit").strip(),
        report_dir=os.getenv("REPORT_OUTPUT_DIR", "logs/reports").strip(),
        app_log_path=os.getenv("REPORT_APP_LOG_PATH", "logs/app.log").strip(),
    )
    alerting = AlertConfig(
        wait_alert_suppression_enabled=_env_bool("WAIT_ALERT_SUPPRESSION_ENABLED", True),
        wait_alert_max_consecutive=int(os.getenv("WAIT_ALERT_MAX_CONSECUTIVE", "3")),
        wait_alert_heartbeat_minutes=int(os.getenv("WAIT_ALERT_HEARTBEAT_MINUTES", "10")),
        wait_alert_confidence_bucket=int(os.getenv("WAIT_ALERT_CONFIDENCE_BUCKET", "5")),
    )

    validate_config(
        market,
        telegram,
        runtime,
        stream,
        gamma,
        scalping,
        trap_filter,
        time_windows,
        regime,
        breakout,
        risk,
        routing,
        trigger,
        alignment,
        execution,
        report,
        alerting,
    )
    return AppConfig(
        market=market,
        telegram=telegram,
        runtime=runtime,
        stream=stream,
        gamma=gamma,
        scalping=scalping,
        trap_filter=trap_filter,
        time_windows=time_windows,
        regime=regime,
        breakout=breakout,
        risk=risk,
        routing=routing,
        trigger=trigger,
        alignment=alignment,
        execution=execution,
        report=report,
        alerting=alerting,
    )


def validate_config(
    market: MarketConfig,
    telegram: TelegramConfig,
    runtime: RuntimeConfig,
    stream: StreamConfig,
    gamma: GammaConfig,
    scalping: ScalpingConfig,
    trap_filter: TrapFilterConfig,
    time_windows: TimeWindowConfig,
    regime: RegimeConfig,
    breakout: BreakoutConfig,
    risk: RiskConfig,
    routing: RoutingConfig,
    trigger: TriggerConfig,
    alignment: AlignmentConfig,
    execution: ExecutionConfig,
    report: ReportConfig,
    alerting: AlertConfig,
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

    if stream.scalp_interval_ms <= 0 or stream.gamma_interval_ms <= 0:
        raise ValueError("Streaming snapshot intervals must be greater than 0.")

    if stream.heartbeat_stale_seconds <= 0:
        raise ValueError("STREAM_HEARTBEAT_STALE_SECONDS must be greater than 0.")

    if stream.scalp_quote_stale_seconds <= 0 or stream.gamma_quote_stale_seconds <= 0:
        raise ValueError("Stream quote stale thresholds must be greater than 0.")

    if stream.reconnect_min_backoff_seconds <= 0 or stream.reconnect_max_backoff_seconds <= 0:
        raise ValueError("Stream reconnect backoff values must be greater than 0.")

    if stream.reconnect_min_backoff_seconds > stream.reconnect_max_backoff_seconds:
        raise ValueError("STREAM_RECONNECT_MIN_BACKOFF_SECONDS must be <= STREAM_RECONNECT_MAX_BACKOFF_SECONDS.")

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
        "REGIME_MIN_TREND_SCORE": regime.min_trend_score,
        "REGIME_MIN_EXPANSION_SCORE": regime.min_expansion_score,
        "REGIME_MAX_CHOPPY_SCORE": regime.max_choppy_score,
        "REGIME_MIN_CONFIDENCE": regime.min_confidence,
        "BREAKOUT_MIN_SPOT_MOVE_PCT": breakout.min_spot_move_pct,
        "BREAKOUT_MIN_PREMIUM_EXPANSION_PCT": breakout.min_premium_expansion_pct,
        "BREAKOUT_FALSE_MOVE_WICK_THRESHOLD": breakout.false_move_wick_threshold,
        "TRIGGER_MIN_CONFIDENCE": trigger.min_confidence,
        "TRIGGER_MAX_WICK_RATIO": trigger.max_wick_ratio,
        "TRIGGER_MAX_EXTENSION_PCT": trigger.max_extension_pct,
        "SCALP_MIN_PULLBACK_QUALITY": scalping.min_pullback_quality,
        "SCALP_MIN_VWAP_RECLAIM_SCORE": scalping.min_vwap_reclaim_score,
        "SCALP_MIN_MICRO_BREAKOUT_SCORE": scalping.min_micro_breakout_score,
        "SCALP_MAX_PREMIUM_CHASE_PCT": scalping.max_premium_chase_pct,
        "GAMMA_MIN_BREAKOUT_EXPANSION_SCORE": gamma.min_breakout_expansion_score,
        "GAMMA_MIN_RANGE_ESCAPE_SCORE": gamma.min_range_escape_score,
        "GAMMA_MIN_ACCELERATION_SCORE": gamma.min_acceleration_score,
        "GAMMA_MIN_PARTICIPATION_PROXY": gamma.min_participation_proxy,
        "GAMMA_MAX_FALSE_BREAKOUT_RISK": gamma.max_false_breakout_risk,
        "GAMMA_MAX_PREMIUM_CHASE_PCT": gamma.max_premium_chase_pct,
        "ALIGNMENT_MIN_SCORE": alignment.min_score,
        "POSITION_RISK_PCT": risk.position_risk_pct,
        "MAX_SPREAD_PCT": execution.max_spread_pct,
        "MAX_SLIPPAGE_PCT": execution.max_slippage_pct,
        "MARKET_MAX_SLIPPAGE_PCT": execution.market_max_slippage_pct,
        "LIMIT_PRICE_IMPROVE_PCT": execution.limit_price_improve_pct,
        "CANCEL_MOVE_AWAY_PCT": execution.cancel_move_away_pct,
        "FALLBACK_SPREAD_PCT": execution.fallback_spread_pct,
        "SCALP_PARTIAL_EXIT_PCT": execution.scalp_partial_exit_pct,
        "GAMMA_PARTIAL_EXIT_PCT": execution.gamma_partial_exit_pct,
        "BREAK_EVEN_BUFFER_PCT": execution.break_even_buffer_pct,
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

    if breakout.range_lookback_bars < 2:
        raise ValueError("BREAKOUT_RANGE_LOOKBACK_BARS must be >= 2.")

    if breakout.min_volume_multiplier <= 0:
        raise ValueError("BREAKOUT_MIN_VOLUME_MULTIPLIER must be > 0.")

    if breakout.confirm_ticks < 1:
        raise ValueError("BREAKOUT_CONFIRM_TICKS must be >= 1.")

    if trigger.confirm_ticks < 1:
        raise ValueError("TRIGGER_CONFIRM_TICKS must be >= 1.")

    if risk.max_scalp_entries_per_day < 1 or risk.max_gamma_entries_per_day < 1:
        raise ValueError("Daily entry limits must be >= 1.")

    if risk.max_consecutive_failed_breakouts < 1:
        raise ValueError("MAX_CONSECUTIVE_FAILED_BREAKOUTS must be >= 1.")

    if risk.max_trades_per_day < 1:
        raise ValueError("MAX_TRADES_PER_DAY must be >= 1.")

    if risk.max_consecutive_losses < 1:
        raise ValueError("MAX_CONSECUTIVE_LOSSES must be >= 1.")

    if risk.max_capital_per_trade <= 0:
        raise ValueError("MAX_CAPITAL_PER_TRADE must be > 0.")

    if risk.post_stop_cooldown_minutes < 0 or risk.same_direction_reentry_cooldown_minutes < 0:
        raise ValueError("Cooldown minutes must be >= 0.")

    if risk.max_daily_loss_pct <= 0:
        raise ValueError("MAX_DAILY_LOSS_PCT must be > 0.")

    if risk.min_reward_to_risk <= 0:
        raise ValueError("MIN_REWARD_TO_RISK must be > 0.")

    if routing.morning_priority_strategy not in {"scalp", "gamma"}:
        raise ValueError("MORNING_PRIORITY_STRATEGY must be scalp or gamma.")

    if routing.late_day_priority_strategy not in {"scalp", "gamma"}:
        raise ValueError("LATE_DAY_PRIORITY_STRATEGY must be scalp or gamma.")

    if alignment.failed_breakout_fast_block_cooldown_minutes < 0:
        raise ValueError("FAILED_BREAKOUT_FAST_BLOCK_COOLDOWN_MINUTES must be >= 0.")

    if execution.scalp_persistence_ticks < 1 or execution.gamma_persistence_ticks < 1 or execution.late_day_acceleration_ticks < 1:
        raise ValueError("Execution persistence ticks must be >= 1.")

    if execution.limit_retry_count < 0:
        raise ValueError("LIMIT_RETRY_COUNT must be >= 0.")

    if report.default_quantity < 1:
        raise ValueError("REPORT_DEFAULT_QUANTITY must be >= 1.")

    if alerting.wait_alert_max_consecutive < 1:
        raise ValueError("WAIT_ALERT_MAX_CONSECUTIVE must be >= 1.")

    if alerting.wait_alert_heartbeat_minutes < 0:
        raise ValueError("WAIT_ALERT_HEARTBEAT_MINUTES must be >= 0.")

    if alerting.wait_alert_confidence_bucket < 1:
        raise ValueError("WAIT_ALERT_CONFIDENCE_BUCKET must be >= 1.")

    parsed_times = []
    for label, value in {
        "MORNING_OPEN_START": time_windows.morning_open_start,
        "MORNING_OPEN_END": time_windows.morning_open_end,
        "MID_MORNING_END": time_windows.mid_morning_end,
        "LUNCH_BLOCK_START": time_windows.lunch_block_start,
        "LUNCH_BLOCK_END": time_windows.lunch_block_end,
        "LATE_DAY_START": time_windows.late_day_start,
        "ENTRY_CUTOFF_TIME": time_windows.entry_cutoff_time,
        "FORCE_EXIT_TIME": execution.force_exit_time,
    }.items():
        parsed_times.append((label, _parse_hhmm(label, value)))

    ordered = [value for _, value in parsed_times]
    if ordered != sorted(ordered):
        raise ValueError("Trading time windows must be in chronological order.")
