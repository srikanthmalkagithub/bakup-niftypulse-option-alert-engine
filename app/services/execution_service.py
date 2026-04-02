"""Execution layer between strategy decisions and broker placement."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.config import AlignmentConfig, ExecutionConfig, RiskConfig, TimeWindowConfig
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.order_manager import OrderManager
from app.services.position_manager import PositionManager
from app.services.risk_manager import RiskManager


@dataclass
class ExecutionService:
    execution_config: ExecutionConfig
    risk_config: RiskConfig
    alignment_config: AlignmentConfig
    time_windows: TimeWindowConfig
    risk_manager: RiskManager | None = None
    order_manager: OrderManager | None = None
    position_manager: PositionManager | None = None
    _pending_entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    _processed_decision_keys: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.risk_manager is None:
            self.risk_manager = RiskManager(self.risk_config, self.alignment_config)
        if self.order_manager is None:
            self.order_manager = OrderManager(self.execution_config)
        if self.position_manager is None:
            self.position_manager = PositionManager(self.execution_config)

    def process_entry(self, signal: Signal, snapshot: MarketSnapshot, cycle_time: datetime) -> Signal:
        if signal.action != "BUY":
            return self._annotate(signal, execution_state="IDLE", final_action="SKIP", entry_allowed=False)

        decision_key = self._decision_key(signal)
        if decision_key and decision_key in self._processed_decision_keys:
            return Signal(
                strategy_name=signal.strategy_name,
                symbol=signal.symbol,
                index_name=signal.index_name,
                strike=signal.strike,
                option_type=signal.option_type,
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_1=signal.target_1,
                target_2=signal.target_2,
                confidence=max(0.2, signal.confidence - 0.05),
                action="WAIT",
                reason="Duplicate live decision suppressed",
                metadata={**signal.metadata, "execution_state": "DEDUPED", "entry_allowed": False, "final_action": "SKIP"},
            )

        blocked = self._entry_validation_reason(signal, snapshot, cycle_time)
        if blocked:
            action = "NO TRADE" if blocked.startswith("Late entry") or blocked.startswith("Maximum") else "WAIT"
            return Signal(
                strategy_name=signal.strategy_name,
                symbol="-",
                index_name=signal.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=max(0.2, signal.confidence - 0.1),
                action=action,
                reason=blocked,
                metadata={
                    **signal.metadata,
                    "execution_state": "VALIDATION_PENDING",
                    "entry_allowed": False,
                    "final_action": "SKIP" if action == "NO TRADE" else "DELAY",
                    "reason": blocked,
                    "entry_block_reason": blocked,
                },
            )

        order = self.order_manager.place_entry(signal, snapshot)
        if order.status == "CANCELLED":
            return Signal(
                strategy_name=signal.strategy_name,
                symbol="-",
                index_name=signal.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=max(0.2, signal.confidence - 0.1),
                action="WAIT",
                reason=order.reason,
                metadata={
                    **signal.metadata,
                    "execution_state": "ENTRY_PENDING",
                    "entry_allowed": False,
                    "final_action": "DELAY",
                    "spread_pct": round(order.spread_pct, 4),
                    "slippage_estimate": round(order.slippage_estimate, 4),
                },
            )

        metadata = self.position_manager.entry_metadata(signal, order)
        metadata.update(
            {
                "entry_allowed": order.status == "FILLED",
                "final_action": "EXECUTE_NOW" if order.execution_type == "MARKET" and order.status == "FILLED" else (
                    "EXECUTE_LIMIT" if order.status == "FILLED" else "DELAY"
                ),
                "momentum_persistence": signal.metadata.get("trigger_persistence_confirmed", False),
                "rr_ratio": signal.metadata.get("reward_to_risk"),
            }
        )

        if order.status == "PARTIAL_FILL":
            pending_key = self._entry_key(signal)
            self._pending_entries[pending_key] = {"remaining": order.requested_quantity - order.filled_quantity, "fill_price": order.fill_price}
            return Signal(
                strategy_name=signal.strategy_name,
                symbol=signal.symbol,
                index_name=signal.index_name,
                strike=signal.strike,
                option_type=signal.option_type,
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                target_1=signal.target_1,
                target_2=signal.target_2,
                confidence=max(0.2, signal.confidence - 0.05),
                action="WAIT",
                reason="Partial fill received; waiting for full entry",
                metadata={**metadata, "execution_state": "ENTRY_PENDING", "quantity_remaining": order.requested_quantity - order.filled_quantity},
            )

        filled_signal = Signal(
            strategy_name=signal.strategy_name,
            symbol=signal.symbol,
            index_name=signal.index_name,
            strike=signal.strike,
            option_type=signal.option_type,
            entry_price=order.fill_price,
            stop_loss=signal.stop_loss,
            target_1=signal.target_1,
            target_2=signal.target_2,
            confidence=signal.confidence,
            action="BUY",
            reason="Aligned breakout + acceptable spread + persistence confirmed",
            metadata=metadata,
        )
        if decision_key:
            self._processed_decision_keys.add(decision_key)
        self.risk_manager.register_entry(filled_signal, cycle_time)
        return filled_signal

    def annotate_manage(self, signal: Signal) -> Signal:
        final_action = "MANAGE_EXIT" if signal.action in {"HOLD", "SELL"} else "SKIP"
        execution_state = "EXIT_PENDING" if signal.action == "SELL" else "RUNNER_ACTIVE"
        return self._annotate(signal, execution_state=execution_state, final_action=final_action, entry_allowed=False)

    def register_exit(self, signal: Signal, cycle_time: datetime) -> None:
        if signal.action == "SELL":
            self.risk_manager.register_exit(signal, cycle_time)

    def _entry_validation_reason(self, signal: Signal, snapshot: MarketSnapshot, cycle_time: datetime) -> str | None:
        trigger_type = str(signal.metadata.get("trigger_type") or "")
        execution_type = self.order_manager.decide_execution_type(signal)
        ltp, bid, ask = self.order_manager.quote_for_signal(snapshot, signal)
        spread_pct = (ask - bid) / max(ltp, 1e-6)
        allowed_slippage = self.execution_config.market_max_slippage_pct if execution_type == "MARKET" else self.execution_config.max_slippage_pct
        slippage_estimate = ((ask - ltp) / max(ltp, 1e-6)) if execution_type == "MARKET" else ((ltp - bid) / max(ltp, 1e-6))
        signal.metadata["spread_pct"] = round(spread_pct, 4)
        signal.metadata["slippage_estimate"] = round(slippage_estimate, 4)
        signal.metadata["entry_type"] = execution_type

        if spread_pct > self.execution_config.max_spread_pct:
            return "Spread too wide for disciplined execution"
        if slippage_estimate > allowed_slippage:
            return "Expected slippage too high"
        if cycle_time.strftime("%H:%M") >= self.time_windows.entry_cutoff_time:
            return "Late entry blocked after entry cutoff"

        persistence_required = self.execution_config.gamma_persistence_ticks if signal.strategy_name == "gamma" else self.execution_config.scalp_persistence_ticks
        if trigger_type in {"LATE_DAY_ACCELERATION_UP", "LATE_DAY_ACCELERATION_DOWN"}:
            persistence_required = self.execution_config.late_day_acceleration_ticks
        persistence_count = int(signal.metadata.get("breakout_persistence_count") or 0)
        if persistence_count < persistence_required and not bool(signal.metadata.get("trigger_persistence_confirmed")):
            return "Momentum persistence not yet confirmed"

        premium_expansion = abs(float(signal.metadata.get("premium_expansion_pct") or 0.0))
        if signal.strategy_name == "gamma":
            configured_chase = float(signal.metadata.get("max_premium_chase_pct") or 0.22)
            if premium_expansion > configured_chase:
                return "Late entry after premium expansion + low RR"
        else:
            scalp_chase = abs(float(signal.metadata.get("trigger_metrics", {}).get("premium_move_pct", premium_expansion)) if isinstance(signal.metadata.get("trigger_metrics"), dict) else premium_expansion)
            if scalp_chase > float(signal.metadata.get("max_premium_chase_pct") or 0.18):
                return "Late entry after premium expansion + low RR"

        rr_ratio = float(signal.metadata.get("reward_to_risk") or 0.0)
        if rr_ratio < self.risk_config.min_reward_to_risk:
            return "Reward-to-risk below minimum"

        risk_block = self.risk_manager.entry_block_reason(signal, cycle_time)
        if risk_block:
            return risk_block

        if str(signal.metadata.get("trigger_type") or "") == "FAILED_BREAKOUT_RISK":
            return "Failed breakout risk blocks entry"

        if signal.strategy_name == "scalp" and bool(signal.metadata.get("block_if_too_extended", False)):
            if "move_too_extended" in signal.metadata.get("alignment_vetoes", []) or "move_too_extended" in signal.metadata.get("trigger_vetoes", []):
                return "Late entry after premium expansion + low RR"
        return None

    @staticmethod
    def _entry_key(signal: Signal) -> str:
        return f"{signal.strategy_name}|{signal.symbol}|{signal.metadata.get('trigger_type')}"

    @staticmethod
    def _decision_key(signal: Signal) -> str:
        snapshot_id = str(signal.metadata.get("snapshot_id") or "")
        trigger_type = str(signal.metadata.get("trigger_type") or "")
        if not snapshot_id:
            return ""
        return f"{signal.strategy_name}|{signal.symbol}|{trigger_type}|{snapshot_id}"

    @staticmethod
    def _annotate(signal: Signal, **extra: Any) -> Signal:
        return Signal(
            strategy_name=signal.strategy_name,
            symbol=signal.symbol,
            index_name=signal.index_name,
            strike=signal.strike,
            option_type=signal.option_type,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_1=signal.target_1,
            target_2=signal.target_2,
            confidence=signal.confidence,
            action=signal.action,
            current_price=signal.current_price,
            trailing_stop=signal.trailing_stop,
            exit_reason=signal.exit_reason,
            partial_exit_percent=signal.partial_exit_percent,
            unrealized_pnl=signal.unrealized_pnl,
            timestamp=signal.timestamp,
            reason=signal.reason,
            metadata={**signal.metadata, **extra},
        )
