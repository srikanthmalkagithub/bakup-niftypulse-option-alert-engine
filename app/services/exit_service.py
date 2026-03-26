"""Exit evaluation service for active trade lifecycle management."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional

from app.config import GammaConfig, ScalpingConfig
from app.models.market_data import MarketSnapshot
from app.models.position import Position
from app.models.signal import Signal
from app.utils.helpers import vwap_proxy

logger = logging.getLogger(__name__)


@dataclass
class ExitService:
    gamma_config: GammaConfig
    scalp_config: ScalpingConfig
    positions: Dict[str, Position] = field(default_factory=dict)

    def evaluate(self, entry_signal: Signal, snapshot: MarketSnapshot) -> Signal:
        """Evaluate and return final action signal (entry/hold/exit)."""
        strategy = entry_signal.strategy_name
        position = self.positions.get(strategy)

        if position is None:
            if entry_signal.action == "BUY" and entry_signal.entry_price is not None:
                opened = self._open_position(entry_signal)
                logger.info("Opened %s position for %s at %.2f", strategy, opened.symbol, opened.entry_price)
            return entry_signal

        current_price = self._current_price(snapshot, position.symbol)
        if current_price is None:
            return self._position_signal(
                position,
                action="WAIT",
                reason="Price unavailable for active position symbol",
                snapshot=snapshot,
            )

        position.update_price(current_price)
        now = datetime.now(timezone.utc)
        elapsed_minutes = max(0.0, (now - position.entry_time).total_seconds() / 60)

        if strategy == "scalp":
            return self._evaluate_scalp(position, snapshot, elapsed_minutes)

        if strategy == "gamma":
            return self._evaluate_gamma(position, entry_signal, snapshot, elapsed_minutes)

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
            quantity=1,
            metadata={
                "entry_spot": signal.metadata.get("entry_spot"),
                "direction": signal.metadata.get("direction") or signal.metadata.get("trade_side"),
            },
        )
        self.positions[signal.strategy_name] = position
        return position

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

    def _evaluate_scalp(self, position: Position, snapshot: MarketSnapshot, elapsed_minutes: float) -> Signal:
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

        if position.current_price >= position.target_2:
            return self._close_position(position, "SELL", "Target 2 hit", snapshot)

        if position.current_price >= position.target_1:
            return self._close_position(position, "SELL", "Target 1 hit", snapshot)

        if position.current_price <= position.stop_loss:
            return self._close_position(position, "SELL", "Stop loss hit", snapshot)

        if position.trailing_stop is not None and position.current_price <= position.trailing_stop:
            return self._close_position(position, "SELL", "Trailing stop hit", snapshot)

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

        return self._position_signal(position, "HOLD", "Trade valid, trend intact", snapshot)

    def _evaluate_gamma(
        self,
        position: Position,
        entry_signal: Signal,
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

        if position.partial_exit_2_done is False and position.current_price >= position.target_2:
            position.partial_exit_2_done = True
            return self._partial_exit(position, cfg.partial_exit_2_pct, "Target 2 hit - partial booked", snapshot)

        if position.partial_exit_1_done is False and position.current_price >= position.target_1:
            position.partial_exit_1_done = True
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

        checklist = entry_signal.metadata.get("checklist", {})
        if isinstance(checklist, dict):
            if not checklist.get("oi_unwinding", True) or not checklist.get("volume", True):
                return self._close_position(position, "SELL", "OI/volume confirmation disappeared", snapshot)

        if position.trailing_stop is not None and position.current_price <= position.trailing_stop:
            return self._close_position(position, "SELL", "Trailing stop hit", snapshot)

        if position.stall_cycles >= cfg.momentum_stall_cycles:
            return self._close_position(position, "SELL", "Gamma momentum stalled", snapshot)

        if elapsed_minutes >= cfg.max_hold_minutes and progress_pct <= 0:
            return self._close_position(position, "SELL", "Time-based gamma exit", snapshot)

        return self._position_signal(position, "HOLD", "Gamma momentum still active", snapshot)

    def _partial_exit(self, position: Position, partial_pct: float, reason: str, snapshot: MarketSnapshot) -> Signal:
        partial_pct = max(0.0, min(1.0, partial_pct))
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
            },
        )

    def _close_position(self, position: Position, action: str, reason: str, snapshot: MarketSnapshot) -> Signal:
        position.status = "CLOSED"
        position.exit_reason = reason
        pnl = ((position.current_price - position.entry_price) / position.entry_price) * 100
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
            },
        )
