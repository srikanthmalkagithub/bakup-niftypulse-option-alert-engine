"""Helpers to translate fills and lifecycle events into position metadata."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import ExecutionConfig
from app.models.position import Position
from app.models.signal import Signal
from app.services.order_manager import OrderResult


@dataclass
class PositionManager:
    config: ExecutionConfig

    def entry_metadata(self, signal: Signal, order: OrderResult) -> dict:
        return {
            **signal.metadata,
            "execution_state": "ENTERED" if order.status == "FILLED" else "ENTRY_PENDING",
            "execution_type": order.execution_type,
            "quantity_total": order.requested_quantity,
            "quantity_remaining": order.filled_quantity if order.status != "FILLED" else order.requested_quantity,
            "trigger_type": signal.metadata.get("trigger_type"),
            "trigger_stage": signal.metadata.get("trigger_stage"),
            "breakout_context": signal.metadata.get("breakout_state"),
            "spread_pct": round(order.spread_pct, 4),
            "slippage_estimate": round(order.slippage_estimate, 4),
            "execution_reason": order.reason,
        }

    def apply_break_even_shift(self, position: Position) -> None:
        buffer = 1 + self.config.break_even_buffer_pct
        position.stop_loss = round(position.entry_price * buffer, 2)
        position.execution_state = "RUNNER_ACTIVE"

    @staticmethod
    def register_target_hit(position: Position, target_label: str) -> None:
        if target_label not in position.targets_hit:
            position.targets_hit.append(target_label)

    @staticmethod
    def partial_realized_pnl(position: Position, partial_qty: int) -> float:
        return ((position.current_price - position.entry_price) / position.entry_price) * 100 * partial_qty
