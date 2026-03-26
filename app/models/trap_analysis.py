"""Trap analysis output model for pre-entry filtering."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TrapAnalysis:
    trap_risk_score: float
    trap_flags: list[str] = field(default_factory=list)
    trap_type: str = "NONE"
    trap_reason: str = "No trap risk detected"
    block_entry: bool = False
    downgrade_to_wait: bool = False
    confidence_penalty: float = 0.0
    follow_through_strength: float = 1.0
    premium_spot_health: float = 1.0
