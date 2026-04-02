"""Breakout override detection with persistence-aware confirmation."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Sequence

from app.config import BreakoutConfig
from app.models.trap_analysis import TrapAnalysis
from app.services.market_regime_service import SnapshotFeature


@dataclass(frozen=True)
class BreakoutResult:
    state: str
    confidence: float
    direction: str
    score: float
    persistence_count: int
    metrics: dict[str, float | str | int]
    reasons: list[str] = field(default_factory=list)

    @property
    def is_override(self) -> bool:
        return self.state in {"BREAKOUT_UP_CONFIRMED", "BREAKOUT_DOWN_CONFIRMED"}

    @property
    def is_early(self) -> bool:
        return self.state in {"BREAKOUT_UP_EARLY", "BREAKOUT_DOWN_EARLY"}


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


@dataclass
class BreakoutService:
    config: BreakoutConfig
    _persistence_by_direction: dict[str, int] = field(default_factory=lambda: {"UP": 0, "DOWN": 0})

    def evaluate(
        self,
        feature: SnapshotFeature,
        history: Sequence[SnapshotFeature],
        trap_analysis: TrapAnalysis | None = None,
    ) -> BreakoutResult:
        trap_analysis = trap_analysis or TrapAnalysis(trap_risk_score=0.0)
        recent = list(history)[-self.config.range_lookback_bars :]
        if not recent:
            recent = [feature]

        range_high = max(item.spot_high for item in recent[:-1] or recent)
        range_low = min(item.spot_low for item in recent[:-1] or recent)
        break_up = feature.spot_price > range_high
        break_down = feature.spot_price < range_low
        direction = "UP" if break_up else ("DOWN" if break_down else "FLAT")
        dominant_price = feature.call_price if direction != "DOWN" else feature.put_price
        first_dominant_price = recent[0].call_price if direction != "DOWN" else recent[0].put_price
        premium_expansion_pct = (dominant_price - first_dominant_price) / max(first_dominant_price, 1e-6)
        spot_move_pct = abs((feature.spot_price - recent[0].spot_price) / max(recent[0].spot_price, 1e-6))
        oi_history = [max(item.total_oi, 1) for item in recent[:-1]] or [max(feature.total_oi, 1)]
        volume_multiplier = feature.total_oi / max(mean(oi_history), 1.0)
        session_range = max(feature.spot_high - feature.spot_low, 1e-6)
        wick_failure = feature.wickiness >= self.config.false_move_wick_threshold
        vwap_aligned = (
            (direction == "UP" and feature.vwap_state == "ABOVE")
            or (direction == "DOWN" and feature.vwap_state == "BELOW")
        )
        oi_supportive = feature.call_oi >= feature.put_oi if direction == "UP" else feature.put_oi >= feature.call_oi
        no_trap = trap_analysis.trap_risk_score < 0.55

        raw_score = _clamp(
            (1.0 if direction in {"UP", "DOWN"} else 0.0) * 0.22
            + _clamp(spot_move_pct / max(self.config.min_spot_move_pct, 1e-6)) * 0.18
            + _clamp(volume_multiplier / max(self.config.min_volume_multiplier, 1e-6)) * 0.16
            + _clamp(premium_expansion_pct / max(self.config.min_premium_expansion_pct, 1e-6)) * 0.18
            + (0.12 if vwap_aligned else 0.0)
            + (0.07 if oi_supportive else 0.03)
            + (0.07 if no_trap else 0.0)
            - (0.18 if wick_failure else 0.0)
        )

        if direction in {"UP", "DOWN"} and raw_score >= 0.55 and not wick_failure:
            self._persistence_by_direction[direction] = self._persistence_by_direction.get(direction, 0) + 1
            other = "DOWN" if direction == "UP" else "UP"
            self._persistence_by_direction[other] = 0
        else:
            self._persistence_by_direction = {"UP": 0, "DOWN": 0}

        persistence_count = self._persistence_by_direction.get(direction, 0) if direction in {"UP", "DOWN"} else 0

        reasons: list[str] = []
        if direction == "FLAT":
            state = "NONE"
            reasons.append("price remains inside recent range")
        elif wick_failure or trap_analysis.block_entry:
            state = "FALSE_BREAKOUT_RISK"
            reasons.append("rejection wick or trap filter contradicts breakout")
        elif persistence_count >= self.config.confirm_ticks and raw_score >= 0.7:
            state = f"BREAKOUT_{direction}_CONFIRMED"
            reasons.append("range break persisted across multiple polls")
        elif raw_score >= 0.64 and self.config.early_mode_enabled:
            state = f"BREAKOUT_{direction}_EARLY"
            reasons.append("breakout detected before full persistence confirmation")
        else:
            state = "NONE"
            reasons.append("breakout evidence did not clear override threshold")

        metrics: dict[str, float | str | int] = {
            "range_high": round(range_high, 2),
            "range_low": round(range_low, 2),
            "spot_move_pct": round(spot_move_pct, 5),
            "premium_expansion_pct": round(premium_expansion_pct, 4),
            "volume_multiplier": round(volume_multiplier, 3),
            "wickiness": round(feature.wickiness, 3),
            "vwap_state": feature.vwap_state,
            "oi_supportive": int(oi_supportive),
            "session_range": round(session_range, 2),
        }
        return BreakoutResult(
            state=state,
            confidence=round(_clamp(raw_score - (0.1 if state == "FALSE_BREAKOUT_RISK" else 0.0)), 3),
            direction=direction,
            score=round(raw_score, 3),
            persistence_count=persistence_count,
            metrics=metrics,
            reasons=reasons,
        )
