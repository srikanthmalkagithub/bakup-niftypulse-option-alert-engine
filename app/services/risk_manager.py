"""Execution-time risk controls and trade hygiene state."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.config import AlignmentConfig, RiskConfig
from app.models.signal import Signal


@dataclass
class RiskManager:
    config: RiskConfig
    alignment_config: AlignmentConfig
    _current_day: date | None = None
    _trades_today: int = 0
    _consecutive_losses: int = 0
    _daily_loss_pct: float = 0.0
    _seen_entry_keys: set[str] = field(default_factory=set)
    _fast_block_until: dict[str, datetime] = field(default_factory=dict)

    def _reset_if_new_day(self, now: datetime) -> None:
        if self._current_day != now.date():
            self._current_day = now.date()
            self._trades_today = 0
            self._consecutive_losses = 0
            self._daily_loss_pct = 0.0
            self._seen_entry_keys.clear()
            self._fast_block_until.clear()

    def entry_block_reason(self, signal: Signal, now: datetime) -> str | None:
        self._reset_if_new_day(now)
        if self._trades_today >= self.config.max_trades_per_day:
            return "Maximum trades per day reached"
        if self._consecutive_losses >= self.config.max_consecutive_losses:
            return "Maximum consecutive losses reached"
        if self._daily_loss_pct >= self.config.max_daily_loss_pct:
            return "Maximum daily loss reached"

        estimated_capital = float(signal.entry_price or 0.0) * max(1, int(signal.metadata.get("quantity_total") or 1))
        if estimated_capital > self.config.max_capital_per_trade:
            return "Capital per trade limit exceeded"

        key = self._entry_key(signal)
        if key in self._seen_entry_keys:
            return "Duplicate entry prevented"

        fast_block_key = signal.strategy_name
        until = self._fast_block_until.get(fast_block_key)
        if until and now < until:
            return "Fast-block cooldown active after failed breakout"
        return None

    def register_entry(self, signal: Signal, now: datetime) -> None:
        self._reset_if_new_day(now)
        self._trades_today += 1
        self._seen_entry_keys.add(self._entry_key(signal))

    def register_exit(self, signal: Signal, now: datetime) -> None:
        self._reset_if_new_day(now)
        pnl_pct = float(signal.metadata.get("pnl_pct") or signal.unrealized_pnl or 0.0)
        if pnl_pct < 0:
            self._consecutive_losses += 1
            self._daily_loss_pct += abs(pnl_pct)
        else:
            self._consecutive_losses = 0

        if str(signal.metadata.get("breakout_state") or "").startswith("BREAKOUT_") and pnl_pct < 0:
            self._fast_block_until[signal.strategy_name] = now + timedelta(
                minutes=self.alignment_config.failed_breakout_fast_block_cooldown_minutes
            )

    @staticmethod
    def _entry_key(signal: Signal) -> str:
        direction = str(signal.metadata.get("direction") or signal.metadata.get("trade_side") or "")
        trigger_type = str(signal.metadata.get("trigger_type") or "")
        return f"{signal.strategy_name}|{signal.symbol}|{direction}|{trigger_type}"
