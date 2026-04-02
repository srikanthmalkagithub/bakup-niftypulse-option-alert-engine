"""Exit evaluation service for active trade lifecycle management."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from app.config import ExecutionConfig, GammaConfig, ScalpingConfig
from app.models.market_data import MarketSnapshot
from app.models.position import Position
from app.models.signal import Signal
from app.utils.helpers import vwap_proxy

logger = logging.getLogger(__name__)


@dataclass
class ExitService:
    gamma_config: GammaConfig
    scalp_config: ScalpingConfig
    execution_config: ExecutionConfig = field(default_factory=ExecutionConfig)
    positions: Dict[str, Position] = field(default_factory=dict)
    recent_exits: Dict[str, dict] = field(default_factory=dict)

    def has_active_position(self, strategy: str) -> bool:
        return strategy in self.positions

    def set_state(self, positions: Dict[str, Position], recent_exits: Dict[str, dict]) -> None:
        self.positions = dict(positions)
        self.recent_exits = dict(recent_exits)

    def get_state(self) -> tuple[Dict[str, Position], Dict[str, dict]]:
        return self.positions, self.recent_exits

    def active_position_symbols(self, strategies: list[str] | None = None) -> list[str]:
        selected = set(strategies or self.positions.keys())
        symbols: list[str] = []
        for strategy, position in self.positions.items():
            if strategy in selected and position.symbol and position.symbol != "-":
                symbols.append(position.symbol)
        return symbols

    def evaluate_entry(self, entry_signal: Signal) -> Signal:
        """Handle entry signal when no active position exists."""
        strategy = entry_signal.strategy_name
        if self.has_active_position(strategy):
            return Signal(
                strategy_name=strategy,
                symbol=entry_signal.symbol,
                index_name=entry_signal.index_name,
                strike=entry_signal.strike,
                option_type=entry_signal.option_type,
                entry_price=entry_signal.entry_price,
                stop_loss=entry_signal.stop_loss,
                target_1=entry_signal.target_1,
                target_2=entry_signal.target_2,
                confidence=0.3,
                action="WAIT",
                reason="Active position exists; entry skipped",
                metadata={**entry_signal.metadata, "decision": "WAIT"},
            )

        if entry_signal.action == "BUY" and entry_signal.entry_price is not None:
            blocked_reason = self._reentry_block_reason(entry_signal)
            if blocked_reason:
                return Signal(
                    strategy_name=strategy,
                    symbol=entry_signal.symbol,
                    index_name=entry_signal.index_name,
                    strike=entry_signal.strike,
                    option_type=entry_signal.option_type,
                    entry_price=entry_signal.entry_price,
                    stop_loss=entry_signal.stop_loss,
                    target_1=entry_signal.target_1,
                    target_2=entry_signal.target_2,
                    confidence=0.35,
                    action="WAIT",
                    reason=blocked_reason,
                    metadata={**entry_signal.metadata, "decision": "WAIT", "reentry_blocked": True},
                )

            opened = self._open_position(entry_signal)
            logger.info("Opened %s position for %s at %.2f", strategy, opened.symbol, opened.entry_price)

        return entry_signal

    def evaluate_active(
        self,
        strategy: str,
        snapshot: MarketSnapshot,
        context_signal: Signal | None = None,
    ) -> Signal:
        """Evaluate active position and return HOLD/SELL action only."""
        position = self.positions.get(strategy)
        if position is None:
            return Signal(
                strategy_name=strategy,
                symbol="-",
                index_name=snapshot.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=0.2,
                action="WAIT",
                reason="No active position",
                metadata={"decision": "WAIT"},
            )

        current_price = self._current_price(snapshot, position.symbol)
        if current_price is None:
            return self._position_signal(
                position,
                action="HOLD",
                reason="Price unavailable for active position symbol",
                snapshot=snapshot,
            )

        position.update_price(current_price)
        now = datetime.now(timezone.utc)
        elapsed_minutes = max(0.0, (now - position.entry_time).total_seconds() / 60)

        if strategy == "scalp":
            return self._evaluate_scalp(position, snapshot, elapsed_minutes, context_signal)

        if strategy == "gamma":
            return self._evaluate_gamma(position, context_signal, snapshot, elapsed_minutes)

        return self._position_signal(position, action="HOLD", reason="Unknown strategy; holding", snapshot=snapshot)

    def _open_position(self, signal: Signal) -> Position:
        trailing = None
        if signal.strategy_name == "scalp":
            trailing = round(signal.entry_price * (1 - self.scalp_config.trailing_stop_pct), 2)
        elif signal.strategy_name == "gamma":
            trailing = round(signal.entry_price * (1 - self.gamma_config.trailing_stop_pct), 2)

        position = Position(
            strategy_name=signal.strategy_name,
            symbol=signal.symbol,
            strike=signal.strike,
            option_type=signal.option_type,
            entry_price=float(signal.entry_price),
            current_price=float(signal.entry_price),
            stop_loss=float(signal.stop_loss or signal.entry_price),
            target_1=float(signal.target_1 or signal.entry_price),
            target_2=float(signal.target_2 or signal.entry_price),
            trailing_stop=trailing,
            quantity=max(1, int(signal.metadata.get("quantity_total") or 1)),
            metadata={
                **signal.metadata,
                "entry_spot": signal.metadata.get("entry_spot"),
                "direction": signal.metadata.get("direction") or signal.metadata.get("trade_side"),
            },
            execution_state=str(signal.metadata.get("execution_state") or "ENTERED"),
            execution_type=str(signal.metadata.get("execution_type") or "LIMIT"),
            trigger_type=str(signal.metadata.get("trigger_type") or ""),
            trigger_stage=str(signal.metadata.get("trigger_stage") or ""),
            breakout_context=str(signal.metadata.get("breakout_state") or ""),
        )
        self.positions[signal.strategy_name] = position
        return position

    def _reentry_block_reason(self, signal: Signal) -> str | None:
        strategy = signal.strategy_name
        last_exit = self.recent_exits.get(strategy)
        if not last_exit:
            return None

        if strategy == "gamma":
            cooldown = self.gamma_config.reentry_cooldown_minutes
            move_threshold = self.gamma_config.reentry_min_move_pct
        else:
            cooldown = self.scalp_config.reentry_cooldown_minutes
            move_threshold = self.scalp_config.reentry_min_move_pct

        exited_at: datetime = last_exit["timestamp"]
        elapsed = datetime.now(timezone.utc) - exited_at
        if elapsed < timedelta(minutes=cooldown):
            return f"Re-entry cooldown active ({cooldown} min)"

        last_exit_price = float(last_exit["price"])
        if signal.entry_price is not None and last_exit_price > 0:
            move_pct = abs((signal.entry_price - last_exit_price) / last_exit_price)
            if move_pct < move_threshold:
                return f"Re-entry blocked until price moves at least {move_threshold * 100:.1f}%"

        return None

    @staticmethod
    def _current_price(snapshot: MarketSnapshot, symbol: str) -> Optional[float]:
        if not symbol or symbol == "-":
            return None
        if symbol in snapshot.all_options:
            return snapshot.all_options[symbol].last_price
        if snapshot.call.symbol == symbol:
            return snapshot.call.last_price
        if snapshot.put.symbol == symbol:
            return snapshot.put.last_price
        return None

    def _evaluate_scalp(
        self,
        position: Position,
        snapshot: MarketSnapshot,
        elapsed_minutes: float,
        context_signal: Signal | None = None,
    ) -> Signal:
        cfg = self.scalp_config

        if position.trailing_stop is not None:
            candidate = round(position.highest_price_after_entry * (1 - cfg.trailing_stop_pct), 2)
            position.trailing_stop = max(position.trailing_stop, candidate)

        progress_pct = (position.current_price - position.entry_price) / position.entry_price
        if progress_pct < cfg.momentum_progress_pct:
            position.stall_cycles += 1
        else:
            position.stall_cycles = 0

        spot = snapshot.spot.last_price
        open_price = snapshot.spot.ohlc.open
        vwap_state = vwap_proxy(spot, snapshot.spot.ohlc.high, snapshot.spot.ohlc.low)
        active_bias = str(context_signal.metadata.get("active_bias", "")) if context_signal else ""
        trap_analysis = context_signal.metadata.get("trap_analysis", {}) if context_signal else {}
        trap_flags = trap_analysis.get("trap_flags", []) if isinstance(trap_analysis, dict) else []
        trap_blocked = bool(trap_analysis.get("block_entry")) if isinstance(trap_analysis, dict) else False
        time_window_state = str(context_signal.metadata.get("time_window_state", "")) if context_signal else ""
        trigger_type = str(context_signal.metadata.get("trigger_type", "")) if context_signal else ""

        if position.current_price >= position.target_2:
            return self._close_position(position, "SELL", "Target 2 hit", snapshot)

        if position.current_price >= position.target_1 and not position.partial_exit_1_done:
            position.partial_exit_1_done = True
            self._move_to_break_even(position)
            return self._partial_exit(position, self.execution_config.scalp_partial_exit_pct, "Target 1 hit - partial booked", snapshot)

        if position.current_price <= position.stop_loss:
            return self._close_position(position, "SELL", "Stop loss hit", snapshot)

        if position.trailing_stop is not None and position.current_price <= position.trailing_stop:
            return self._close_position(position, "SELL", "Trailing stop hit", snapshot)

        if trap_blocked and trap_flags:
            return self._close_position(
                position,
                "SELL",
                f"Trap risk triggered protective exit: {', '.join(trap_flags)}",
                snapshot,
            )

        if trigger_type == "FAILED_BREAKOUT_RISK":
            return self._close_position(position, "SELL", "FAILED_BREAKOUT_RISK fast exit", snapshot)

        if time_window_state == "ENTRY_CUTOFF":
            return self._close_position(position, "SELL", "End-of-session forced exit", snapshot)

        if position.option_type == "CE" and active_bias == "DOWN":
            return self._close_position(position, "SELL", "Bullish thesis failed", snapshot)

        if position.option_type == "PE" and active_bias == "UP":
            return self._close_position(position, "SELL", "Bearish thesis failed", snapshot)

        if position.option_type == "CE" and vwap_state != "ABOVE":
            return self._close_position(position, "SELL", "Price fell back below VWAP", snapshot)

        if position.option_type == "PE" and vwap_state != "BELOW":
            return self._close_position(position, "SELL", "Price moved above VWAP against short-term trend", snapshot)

        if position.option_type == "CE" and spot < open_price * (1 - cfg.breakdown_buffer_pct):
            return self._close_position(position, "SELL", "Breakout failed and momentum weakened", snapshot)

        if position.option_type == "PE" and spot > open_price * (1 + cfg.breakdown_buffer_pct):
            return self._close_position(position, "SELL", "Breakdown failed and momentum weakened", snapshot)

        if position.stall_cycles >= cfg.momentum_stall_cycles:
            return self._close_position(position, "SELL", "Momentum stalled for too many cycles", snapshot)

        if elapsed_minutes >= cfg.max_hold_minutes and progress_pct < cfg.time_exit_min_progress_pct:
            return self._close_position(position, "SELL", "Time-based exit: no sufficient progress", snapshot)

        return self._position_signal(position, "HOLD", "Open position remains valid", snapshot)

    def _evaluate_gamma(
        self,
        position: Position,
        context_signal: Signal | None,
        snapshot: MarketSnapshot,
        elapsed_minutes: float,
    ) -> Signal:
        cfg = self.gamma_config

        if position.trailing_stop is not None:
            candidate = round(position.highest_price_after_entry * (1 - cfg.trailing_stop_pct), 2)
            position.trailing_stop = max(position.trailing_stop, candidate)

        progress_pct = (position.current_price - position.entry_price) / position.entry_price
        if progress_pct <= 0:
            position.stall_cycles += 1
        else:
            position.stall_cycles = 0

        if position.current_price <= position.stop_loss:
            return self._close_position(position, "SELL", "Gamma invalidated: stop loss hit", snapshot)

        if not position.partial_exit_2_done and position.current_price >= position.target_2:
            position.partial_exit_2_done = True
            return self._partial_exit(position, cfg.partial_exit_2_pct, "Target 2 hit - partial booked", snapshot)

        if not position.partial_exit_1_done and position.current_price >= position.target_1:
            position.partial_exit_1_done = True
            self._move_to_break_even(position)
            return self._partial_exit(position, cfg.partial_exit_1_pct, "Target 1 hit - partial booked", snapshot)

        if position.highest_price_after_entry >= position.entry_price * (1 + cfg.target_1_pct):
            reversal_trigger = position.highest_price_after_entry * (1 - cfg.reversal_drop_pct)
            if position.current_price <= reversal_trigger:
                return self._close_position(position, "SELL", "Fast reversal after premium expansion", snapshot)

        entry_spot = float(position.metadata.get("entry_spot") or snapshot.spot.last_price)
        direction = str(position.metadata.get("direction") or "")
        spot = snapshot.spot.last_price

        if direction == "CE" and spot < entry_spot * (1 - cfg.invalidation_buffer_pct):
            return self._close_position(position, "SELL", "Underlying lost breakout level", snapshot)
        if direction == "PE" and spot > entry_spot * (1 + cfg.invalidation_buffer_pct):
            return self._close_position(position, "SELL", "Underlying reclaimed breakdown level", snapshot)

        checklist = context_signal.metadata.get("checklist", {}) if context_signal else {}
        trigger_type = str(context_signal.metadata.get("trigger_type", "")) if context_signal else ""
        time_window_state = str(context_signal.metadata.get("time_window_state", "")) if context_signal else ""
        if isinstance(checklist, dict):
            if not checklist.get("oi_unwinding", True) or not checklist.get("volume", True):
                return self._close_position(position, "SELL", "OI/volume confirmation disappeared", snapshot)

        if trigger_type == "FAILED_BREAKOUT_RISK":
            return self._close_position(position, "SELL", "FAILED_BREAKOUT_RISK fast exit", snapshot)

        if time_window_state == "ENTRY_CUTOFF":
            return self._close_position(position, "SELL", "End-of-session forced exit", snapshot)

        if position.trailing_stop is not None and position.current_price <= position.trailing_stop:
            return self._close_position(position, "SELL", "Trailing stop hit", snapshot)

        if position.stall_cycles >= cfg.momentum_stall_cycles:
            return self._close_position(position, "SELL", "Gamma momentum stalled", snapshot)

        if elapsed_minutes >= cfg.max_hold_minutes and progress_pct <= 0:
            return self._close_position(position, "SELL", "Time-based gamma exit", snapshot)

        return self._position_signal(position, "HOLD", "Gamma momentum still active", snapshot)

    def _partial_exit(self, position: Position, partial_pct: float, reason: str, snapshot: MarketSnapshot) -> Signal:
        partial_pct = max(0.0, min(1.0, partial_pct))
        partial_qty = max(1, int(round(position.quantity * partial_pct)))
        partial_qty = min(partial_qty, position.quantity_remaining)
        position.quantity_remaining = max(0, position.quantity_remaining - partial_qty)
        position.realized_pnl += ((position.current_price - position.entry_price) / position.entry_price) * 100 * partial_qty
        position.execution_state = "RUNNER_ACTIVE" if position.quantity_remaining > 0 else "CLOSED"
        pnl = ((position.current_price - position.entry_price) / position.entry_price) * 100
        return Signal(
            strategy_name=position.strategy_name,
            symbol=position.symbol,
            index_name=snapshot.index_name,
            strike=position.strike,
            option_type=position.option_type,
            entry_price=position.entry_price,
            stop_loss=position.stop_loss,
            target_1=position.target_1,
            target_2=position.target_2,
            confidence=0.85,
            action="SELL",
            current_price=round(position.current_price, 2),
            trailing_stop=position.trailing_stop,
            exit_reason=reason,
            partial_exit_percent=round(partial_pct * 100, 2),
            unrealized_pnl=round(pnl, 2),
            reason=reason,
            metadata={
                "decision": "SELL",
                "status": "PARTIAL_EXIT",
                "entry": round(position.entry_price, 2),
                "current": round(position.current_price, 2),
                "pnl_pct": round(pnl, 2),
                "quantity_total": position.quantity,
                "quantity_remaining": position.quantity_remaining,
                "execution_state": position.execution_state,
                "trigger_type": position.trigger_type,
                "breakout_state": position.breakout_context,
                "direction": position.metadata.get("direction"),
            },
        )

    def _close_position(self, position: Position, action: str, reason: str, snapshot: MarketSnapshot) -> Signal:
        position.status = "CLOSED"
        position.exit_reason = reason
        pnl = ((position.current_price - position.entry_price) / position.entry_price) * 100
        self.recent_exits[position.strategy_name] = {
            "timestamp": datetime.now(timezone.utc),
            "price": position.current_price,
            "symbol": position.symbol,
            "reason": reason,
            "pnl_pct": round(pnl, 2),
            "direction": position.metadata.get("direction"),
            "breakout_state": position.metadata.get("breakout_state"),
        }
        self.positions.pop(position.strategy_name, None)

        return Signal(
            strategy_name=position.strategy_name,
            symbol=position.symbol,
            index_name=snapshot.index_name,
            strike=position.strike,
            option_type=position.option_type,
            entry_price=position.entry_price,
            stop_loss=position.stop_loss,
            target_1=position.target_1,
            target_2=position.target_2,
            confidence=0.9,
            action=action,
            current_price=round(position.current_price, 2),
            trailing_stop=position.trailing_stop,
            exit_reason=reason,
            unrealized_pnl=round(pnl, 2),
            reason=reason,
            metadata={
                "decision": action,
                "status": "CLOSED",
                "entry": round(position.entry_price, 2),
                "current": round(position.current_price, 2),
                "pnl_pct": round(pnl, 2),
                "quantity_total": position.quantity,
                "quantity_remaining": 0,
                "execution_state": "CLOSED",
                "trigger_type": position.trigger_type,
                "breakout_state": position.breakout_context,
                "direction": position.metadata.get("direction"),
            },
        )

    def _position_signal(self, position: Position, action: str, reason: str, snapshot: MarketSnapshot) -> Signal:
        pnl = ((position.current_price - position.entry_price) / position.entry_price) * 100
        return Signal(
            strategy_name=position.strategy_name,
            symbol=position.symbol,
            index_name=snapshot.index_name,
            strike=position.strike,
            option_type=position.option_type,
            entry_price=position.entry_price,
            stop_loss=position.stop_loss,
            target_1=position.target_1,
            target_2=position.target_2,
            confidence=0.7,
            action=action,
            current_price=round(position.current_price, 2),
            trailing_stop=position.trailing_stop,
            exit_reason=reason if action == "SELL" else None,
            unrealized_pnl=round(pnl, 2),
            reason=reason,
            metadata={
                "decision": action,
                "status": "OPEN",
                "entry": round(position.entry_price, 2),
                "current": round(position.current_price, 2),
                "pnl_pct": round(pnl, 2),
                "quantity_total": position.quantity,
                "quantity_remaining": position.quantity_remaining,
                "execution_state": position.execution_state,
                "trigger_type": position.trigger_type,
                "breakout_state": position.breakout_context,
                "direction": position.metadata.get("direction"),
            },
        )

    def _move_to_break_even(self, position: Position) -> None:
        buffer_multiplier = 1 + self.execution_config.break_even_buffer_pct
        position.stop_loss = max(position.stop_loss, round(position.entry_price * buffer_multiplier, 2))
        position.trailing_stop = max(position.trailing_stop or position.stop_loss, position.stop_loss)
