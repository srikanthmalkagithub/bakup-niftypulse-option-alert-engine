"""Signal model used across strategies and services."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class Signal:
    strategy_name: str
    symbol: str
    index_name: str
    strike: Optional[int]
    option_type: Optional[str]
    entry_price: Optional[float]
    stop_loss: Optional[float]
    target_1: Optional[float]
    target_2: Optional[float]
    confidence: float
    action: str = "NO TRADE"
    current_price: Optional[float] = None
    trailing_stop: Optional[float] = None
    exit_reason: Optional[str] = None
    partial_exit_percent: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def decision(self) -> str:
        return self.action
