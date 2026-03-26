"""Replay snapshot model for offline cycle-by-cycle simulation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.models.market_data import MarketSnapshot


@dataclass(frozen=True)
class ReplaySnapshot:
    timestamp: datetime
    snapshot: MarketSnapshot
