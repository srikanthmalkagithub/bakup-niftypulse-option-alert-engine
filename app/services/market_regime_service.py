"""Deterministic market regime classification from live snapshot plus rolling context."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Sequence

from app.config import RegimeConfig
from app.models.trap_analysis import TrapAnalysis


@dataclass(frozen=True)
class SnapshotFeature:
    timestamp_label: str
    spot_price: float
    spot_open: float
    spot_high: float
    spot_low: float
    spot_close: float
    call_price: float
    put_price: float
    call_oi: int
    put_oi: int
    quote_completeness: float
    vwap_state: str
    wickiness: float

    @property
    def total_oi(self) -> int:
        return max(0, self.call_oi) + max(0, self.put_oi)


@dataclass(frozen=True)
class MarketRegimeResult:
    regime: str
    confidence: float
    direction: str
    component_scores: dict[str, float]
    metrics: dict[str, float | str | int]
    reasons: list[str] = field(default_factory=list)


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


@dataclass
class MarketRegimeService:
    config: RegimeConfig

    def classify(
        self,
        feature: SnapshotFeature,
        history: Sequence[SnapshotFeature],
        trap_analysis: TrapAnalysis | None = None,
    ) -> MarketRegimeResult:
        trap_analysis = trap_analysis or TrapAnalysis(trap_risk_score=0.0)
        context = list(history) if history else [feature]
        recent = context[-5:]
        first = recent[0]

        short_move_pct = (feature.spot_price - first.spot_price) / max(first.spot_price, 1e-6)
        day_move_pct = (feature.spot_price - feature.spot_open) / max(feature.spot_open, 1e-6)
        body_size = abs(feature.spot_close - feature.spot_open)
        session_range = max(feature.spot_high - feature.spot_low, 1e-6)
        body_ratio = body_size / session_range
        price_step_signs: list[int] = []
        for left, right in zip(recent, recent[1:]):
            delta = right.spot_price - left.spot_price
            price_step_signs.append(1 if delta > 0 else (-1 if delta < 0 else 0))

        positive_steps = sum(1 for sign in price_step_signs if sign > 0)
        negative_steps = sum(1 for sign in price_step_signs if sign < 0)
        persistence = max(positive_steps, negative_steps) / max(len(price_step_signs), 1)
        direction = "UP" if short_move_pct > 0 else ("DOWN" if short_move_pct < 0 else "FLAT")

        range_history = [max(item.spot_high - item.spot_low, 1e-6) for item in recent[:-1]] or [session_range]
        range_expansion = session_range / max(mean(range_history), 1e-6)
        dominant_premium = feature.call_price if direction != "DOWN" else feature.put_price
        first_dominant_premium = first.call_price if direction != "DOWN" else first.put_price
        premium_expansion_pct = (dominant_premium - first_dominant_premium) / max(first_dominant_premium, 1e-6)
        oi_history = [max(item.total_oi, 1) for item in recent[:-1]] or [max(feature.total_oi, 1)]
        volume_multiplier = feature.total_oi / max(mean(oi_history), 1.0)
        near_high = (feature.spot_high - feature.spot_price) / session_range
        near_low = (feature.spot_price - feature.spot_low) / session_range
        range_mid_distance = abs(((feature.spot_price - feature.spot_low) / session_range) - 0.5) * 2
        vwap_alignment = 1.0 if (
            (direction == "UP" and feature.vwap_state == "ABOVE")
            or (direction == "DOWN" and feature.vwap_state == "BELOW")
        ) else 0.25 if direction == "FLAT" else 0.0
        repeated_vwap_flips = sum(1 for item in recent if item.vwap_state != feature.vwap_state)
        trap_penalty = trap_analysis.trap_risk_score

        trend_score = _clamp(
            (abs(short_move_pct) / 0.004) * 0.32
            + persistence * 0.28
            + body_ratio * 0.16
            + vwap_alignment * 0.16
            + _clamp(volume_multiplier / 1.4) * 0.08
            - (feature.wickiness * 0.15)
            - (trap_penalty * 0.18)
        )
        expansion_score = _clamp(
            (abs(short_move_pct) / 0.005) * 0.20
            + _clamp((range_expansion - 1.0) / 0.8) * 0.20
            + _clamp(premium_expansion_pct / 0.25) * 0.22
            + _clamp(volume_multiplier / 1.6) * 0.16
            + vwap_alignment * 0.10
            + persistence * 0.12
            - trap_penalty * 0.12
        )
        breakout_setup_score = _clamp(
            _clamp(range_mid_distance) * 0.22
            + _clamp(abs(short_move_pct) / 0.0035) * 0.18
            + _clamp(volume_multiplier / 1.4) * 0.14
            + _clamp(premium_expansion_pct / 0.18) * 0.18
            + vwap_alignment * 0.12
            + persistence * 0.10
            - feature.wickiness * 0.10
        )
        choppy_score = _clamp(
            feature.wickiness * 0.35
            + (1.0 - persistence) * 0.20
            + _clamp(repeated_vwap_flips / max(len(recent), 1)) * 0.20
            + (1.0 - body_ratio) * 0.15
            + trap_penalty * 0.10
        )
        low_quality_score = _clamp(
            (1.0 - feature.quote_completeness) * 0.40
            + (1.0 - abs(day_move_pct) / 0.005) * 0.12
            + feature.wickiness * 0.16
            + max(0.0, 1.0 - volume_multiplier) * 0.16
            + trap_penalty * 0.16
        )

        completeness_bonus = 0.55 + (feature.quote_completeness * 0.45)
        confidence = _clamp(
            max(trend_score, expansion_score, breakout_setup_score, 1.0 - low_quality_score) * completeness_bonus
            - (0.12 if repeated_vwap_flips >= 3 else 0.0)
        )

        reasons: list[str] = []
        if trend_score >= self.config.min_trend_score:
            reasons.append("trend score cleared minimum threshold")
        if expansion_score >= self.config.min_expansion_score:
            reasons.append("expansion score cleared minimum threshold")
        if choppy_score >= self.config.max_choppy_score:
            reasons.append("choppy score elevated")
        if feature.quote_completeness < 1.0:
            reasons.append("reduced confidence due to missing live fields")

        if confidence < self.config.min_confidence or low_quality_score >= 0.72:
            regime = "LOW_QUALITY"
            reasons.append("confidence below minimum regime threshold")
        elif choppy_score >= self.config.max_choppy_score and trend_score < self.config.min_trend_score:
            regime = "CHOPPY_HIGH_NOISE"
            reasons.append("noise and rejection dominate directional structure")
        elif expansion_score >= self.config.min_expansion_score and direction in {"UP", "DOWN"}:
            regime = f"EXPANSION_{direction}"
            reasons.append("range and premium expansion support directional continuation")
        elif breakout_setup_score >= (self.config.min_trend_score - 0.04) and direction in {"UP", "DOWN"}:
            regime = "BREAKOUT_SETUP" if direction == "UP" else "BREAKDOWN_SETUP"
            reasons.append("price is pressing recent edge with early expansion evidence")
        elif trend_score >= self.config.min_trend_score and direction in {"UP", "DOWN"}:
            regime = f"TREND_{direction}"
            reasons.append("persistent directional move with VWAP support")
        else:
            regime = "RANGE_BOUND"
            reasons.append("move quality insufficient for directional continuation")

        metrics: dict[str, float | str | int] = {
            "spot_move_pct": round(short_move_pct, 5),
            "day_move_pct": round(day_move_pct, 5),
            "persistence": round(persistence, 3),
            "range_expansion": round(range_expansion, 3),
            "premium_expansion_pct": round(premium_expansion_pct, 4),
            "volume_multiplier": round(volume_multiplier, 3),
            "wickiness": round(feature.wickiness, 3),
            "vwap_state": feature.vwap_state,
            "quote_completeness": round(feature.quote_completeness, 3),
            "trap_risk_score": round(trap_penalty, 3),
            "repeated_vwap_flips": repeated_vwap_flips,
        }
        component_scores = {
            "trend_score": round(trend_score, 3),
            "expansion_score": round(expansion_score, 3),
            "breakout_setup_score": round(breakout_setup_score, 3),
            "choppy_score": round(choppy_score, 3),
            "low_quality_score": round(low_quality_score, 3),
        }

        return MarketRegimeResult(
            regime=regime,
            confidence=round(confidence, 3),
            direction=direction,
            component_scores=component_scores,
            metrics=metrics,
            reasons=reasons,
        )
