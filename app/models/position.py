"""Position state model for entry/exit lifecycle tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional


@dataclass
class Position:
    strategy_name: str
    symbol: str
    strike: Optional[int]
    option_type: Optional[str]
    entry_price: float
    current_price: float
    stop_loss: float
    target_1: float
    target_2: float
    trailing_stop: Optional[float]
    quantity: int
    quantity_remaining: int = 0
    realized_pnl: float = 0.0
    execution_state: str = "IDLE"
    execution_type: str = "LIMIT"
    trigger_type: str = ""
    trigger_stage: str = ""
    breakout_context: str = ""
    targets_hit: list[str] = field(default_factory=list)
    entry_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "OPEN"
    unrealized_pnl: float = 0.0
    highest_price_after_entry: float = 0.0
    exit_reason: str = ""
    partial_exit_1_done: bool = False
    partial_exit_2_done: bool = False
    stall_cycles: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.highest_price_after_entry <= 0:
            self.highest_price_after_entry = self.entry_price
        if self.quantity_remaining <= 0:
            self.quantity_remaining = self.quantity

    def update_price(self, price: float) -> None:
        self.current_price = price
        self.highest_price_after_entry = max(self.highest_price_after_entry, price)
        self.unrealized_pnl = ((price - self.entry_price) / self.entry_price) * 100
