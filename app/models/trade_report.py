"""Trade reconstruction and daily report models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TradeEvent:
    timestamp: str
    action: str
    strategy_name: str
    symbol: str
    option_symbol: str
    strike_price: int | None
    option_type: str | None
    price: float | None
    quantity: int | None
    execution_state: str | None
    trigger_type: str | None
    market_regime: str | None
    breakout_state: str | None
    execution_type: str | None
    confidence: float | None
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)
    partial_exit_percent: float | None = None
    exit_reason: str | None = None
    time_window_state: str | None = None
    entry_block_reason: str | None = None


@dataclass(frozen=True)
class TradeExitLeg:
    timestamp: str
    price: float | None
    quantity: int
    pnl: float | None
    pnl_pct: float | None
    exit_reason: str | None
    partial: bool = False


@dataclass
class ReconstructedTrade:
    trade_id: str
    date: str
    strategy_name: str
    option_symbol: str
    strike_price: int | None
    option_type: str | None
    entry_time: str | None
    exit_time: str | None
    entry_price: float | None
    exit_price_weighted: float | None
    quantity_total: int
    quantity_closed: int
    realized_pnl: float | None
    pnl_pct: float | None
    status: str
    exit_reason: str | None
    trigger_type: str | None
    market_regime: str | None
    breakout_state: str | None
    execution_type: str | None
    confidence_at_entry: float | None
    holding_minutes: float | None
    time_window_state: str | None = None
    cumulative_pnl: float | None = None
    child_exits: list[TradeExitLeg] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TradeSummaryMetrics:
    total_trades: int
    winning_trades: int
    losing_trades: int
    flat_trades: int
    win_rate: float
    gross_pnl: float
    average_pnl_per_trade: float
    average_win: float
    average_loss: float
    best_trade: float
    worst_trade: float
    total_scalp_pnl: float
    total_gamma_pnl: float
    forced_exits_count: int
    failed_breakout_exits_count: int
    average_holding_minutes: float
    open_trades: int
    unmatched_trades: int


@dataclass
class DailyTradeReport:
    trade_date: str
    trades: list[ReconstructedTrade] = field(default_factory=list)
    summary: TradeSummaryMetrics | None = None
    diagnostics: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
