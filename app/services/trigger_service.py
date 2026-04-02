"""Explicit trigger detection layer for scalp and gamma entries."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Any, Sequence

from app.config import GammaConfig, ScalpingConfig, TriggerConfig
from app.models.market_data import MarketSnapshot
from app.models.trap_analysis import TrapAnalysis
from app.services.breakout_service import BreakoutResult
from app.services.market_regime_service import MarketRegimeResult, SnapshotFeature
from app.services.strategy_router import StrategyRouteDecision


@dataclass(frozen=True)
class TriggerEvaluation:
    strategy_name: str
    trigger_type: str
    trigger_confidence: float
    trigger_stage: str
    component_scores: dict[str, float]
    reasons: list[str] = field(default_factory=list)
    vetoes: list[str] = field(default_factory=list)
    persistence_confirmed: bool = False
    early_stage: bool = False
    metrics: dict[str, float | str | int] = field(default_factory=dict)


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


@dataclass
class TriggerService:
    trigger_config: TriggerConfig

    def evaluate_scalp(
        self,
        snapshot: MarketSnapshot,
        feature: SnapshotFeature,
        history: Sequence[SnapshotFeature],
        regime: MarketRegimeResult,
        breakout: BreakoutResult,
        route: StrategyRouteDecision,
        trap_analysis: TrapAnalysis,
        config: ScalpingConfig,
    ) -> TriggerEvaluation:
        recent = list(history)[-5:]
        prev = recent[-1] if recent else feature
        recent_high = max([item.spot_high for item in recent] or [feature.spot_high])
        recent_low = min([item.spot_low for item in recent] or [feature.spot_low])
        recent_mid = (recent_high + recent_low) / 2
        current_move_pct = (feature.spot_price - feature.spot_open) / max(feature.spot_open, 1e-6)
        extension_pct = abs(current_move_pct)
        premium_move_pct = (
            (feature.call_price - prev.call_price) / max(prev.call_price, 1e-6)
            if regime.direction != "DOWN"
            else (feature.put_price - prev.put_price) / max(prev.put_price, 1e-6)
        )
        vwap_flip = prev.vwap_state != feature.vwap_state
        pullback_depth = abs((prev.spot_price - recent_mid) / max(feature.spot_open, 1e-6)) if recent else 0.0
        resumed_up = feature.spot_price > prev.spot_price and feature.vwap_state == "ABOVE"
        resumed_down = feature.spot_price < prev.spot_price and feature.vwap_state == "BELOW"
        near_range_low = (feature.spot_price - recent_low) / max(feature.spot_high - recent_low, 1e-6) < 0.35
        near_range_high = (recent_high - feature.spot_price) / max(recent_high - feature.spot_low, 1e-6) < 0.35
        micro_break_up = feature.spot_price > recent_high and breakout.direction == "UP"
        micro_break_down = feature.spot_price < recent_low and breakout.direction == "DOWN"
        persistence_confirmed = breakout.persistence_count >= self.trigger_config.confirm_ticks
        too_extended = extension_pct >= self.trigger_config.max_extension_pct or premium_move_pct >= config.max_premium_chase_pct
        weak_participation = breakout.metrics.get("volume_multiplier", regime.metrics.get("volume_multiplier", 1.0)) < 0.95

        candidates: list[tuple[str, float, list[str], list[str], dict[str, float]]] = []

        pullback_up_score = _clamp(
            (1.0 if regime.direction == "UP" else 0.0) * 0.24
            + (1.0 if resumed_up else 0.0) * 0.22
            + _clamp(pullback_depth / 0.0025) * 0.18
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.18
            + _clamp(premium_move_pct / 0.05) * 0.10
            + (1.0 - feature.wickiness) * 0.08
        )
        candidates.append((
            "PULLBACK_CONTINUATION_UP",
            pullback_up_score,
            ["bullish pullback resumed with VWAP support"],
            [],
            {"pullback_quality": round(pullback_depth / 0.0025, 3), "premium_reexpansion": round(max(premium_move_pct, 0.0), 3)},
        ))

        pullback_down_score = _clamp(
            (1.0 if regime.direction == "DOWN" else 0.0) * 0.24
            + (1.0 if resumed_down else 0.0) * 0.22
            + _clamp(pullback_depth / 0.0025) * 0.18
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.18
            + _clamp((-premium_move_pct) / 0.05) * 0.10
            + (1.0 - feature.wickiness) * 0.08
        )
        candidates.append((
            "PULLBACK_CONTINUATION_DOWN",
            pullback_down_score,
            ["bearish pullback resumed with VWAP resistance"],
            [],
            {"pullback_quality": round(pullback_depth / 0.0025, 3), "premium_reexpansion": round(max(-premium_move_pct, 0.0), 3)},
        ))

        vwap_reclaim_score = _clamp(
            (1.0 if feature.vwap_state == "ABOVE" and vwap_flip else 0.0) * 0.42
            + (1.0 if resumed_up else 0.0) * 0.22
            + _clamp(premium_move_pct / 0.04) * 0.18
            + (1.0 - feature.wickiness) * 0.18
        )
        candidates.append(("VWAP_RECLAIM_LONG", vwap_reclaim_score, ["VWAP reclaim detected"], [], {"vwap_reclaim_score": round(vwap_reclaim_score, 3)}))

        vwap_reject_score = _clamp(
            (1.0 if feature.vwap_state == "BELOW" and vwap_flip else 0.0) * 0.42
            + (1.0 if resumed_down else 0.0) * 0.22
            + _clamp((-premium_move_pct) / 0.04) * 0.18
            + (1.0 - feature.wickiness) * 0.18
        )
        candidates.append(("VWAP_REJECTION_SHORT", vwap_reject_score, ["VWAP rejection detected"], [], {"vwap_rejection_score": round(vwap_reject_score, 3)}))

        fade_long_score = _clamp(
            (1.0 if near_range_low else 0.0) * 0.30
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.16
            + (1.0 - feature.wickiness) * 0.20
            + _clamp((recent_mid - feature.spot_price) / max(feature.spot_open * 0.0015, 1e-6)) * 0.18
            + (1.0 if route.time_window_state != "LUNCH_BLOCK" else 0.0) * 0.16
        )
        candidates.append(("RANGE_FADE_LONG", fade_long_score, ["range fade long setup"], [], {"range_fade_score": round(fade_long_score, 3)}))

        fade_short_score = _clamp(
            (1.0 if near_range_high else 0.0) * 0.30
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.16
            + (1.0 - feature.wickiness) * 0.20
            + _clamp((feature.spot_price - recent_mid) / max(feature.spot_open * 0.0015, 1e-6)) * 0.18
            + (1.0 if route.time_window_state != "LUNCH_BLOCK" else 0.0) * 0.16
        )
        candidates.append(("RANGE_FADE_SHORT", fade_short_score, ["range fade short setup"], [], {"range_fade_score": round(fade_short_score, 3)}))

        micro_breakout_score = _clamp(
            (1.0 if micro_break_up else 0.0) * 0.32
            + _clamp(breakout.confidence) * 0.24
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.18
            + (1.0 if not too_extended else 0.0) * 0.14
            + (1.0 if persistence_confirmed else 0.0) * 0.12
        )
        candidates.append(("MICRO_BREAKOUT_UP", micro_breakout_score, ["micro breakout above local structure"], [], {"micro_breakout_score": round(micro_breakout_score, 3)}))

        micro_breakdown_score = _clamp(
            (1.0 if micro_break_down else 0.0) * 0.32
            + _clamp(breakout.confidence) * 0.24
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.18
            + (1.0 if not too_extended else 0.0) * 0.14
            + (1.0 if persistence_confirmed else 0.0) * 0.12
        )
        candidates.append(("MICRO_BREAKDOWN_DOWN", micro_breakdown_score, ["micro breakdown below local structure"], [], {"micro_breakdown_score": round(micro_breakdown_score, 3)}))

        trigger_type, score, reasons, vetoes, components = max(candidates, key=lambda item: item[1])
        if trap_analysis.downgrade_to_wait:
            vetoes.append("trap_risk")
        if feature.wickiness > self.trigger_config.max_wick_ratio:
            vetoes.append("wick_rejection_large")
        if weak_participation:
            vetoes.append("weak_participation")
        if too_extended:
            vetoes.append("move_too_extended")
        if trigger_type.startswith("RANGE_FADE") and not config.allow_range_fades:
            vetoes.append("range_fades_disabled")

        threshold = {
            "PULLBACK_CONTINUATION_UP": config.min_pullback_quality,
            "PULLBACK_CONTINUATION_DOWN": config.min_pullback_quality,
            "VWAP_RECLAIM_LONG": config.min_vwap_reclaim_score,
            "VWAP_REJECTION_SHORT": config.min_vwap_reclaim_score,
            "MICRO_BREAKOUT_UP": config.min_micro_breakout_score,
            "MICRO_BREAKDOWN_DOWN": config.min_micro_breakout_score,
            "RANGE_FADE_LONG": max(config.min_pullback_quality, 0.62),
            "RANGE_FADE_SHORT": max(config.min_pullback_quality, 0.62),
        }.get(trigger_type, self.trigger_config.min_confidence)

        if score < threshold:
            return TriggerEvaluation(
                strategy_name="scalp",
                trigger_type="NO_VALID_SCALP_TRIGGER",
                trigger_confidence=round(score, 3),
                trigger_stage="INVALID",
                component_scores=components,
                reasons=["Valid regime but no aligned trigger pattern yet"],
                vetoes=vetoes,
                metrics={
                    "extension_pct": round(extension_pct, 5),
                    "premium_move_pct": round(premium_move_pct, 4),
                    "pullback_depth_pct": round(pullback_depth, 5),
                },
            )

        stage = "CONFIRMED" if persistence_confirmed else "EARLY"
        return TriggerEvaluation(
            strategy_name="scalp",
            trigger_type=trigger_type,
            trigger_confidence=round(score, 3),
            trigger_stage=stage,
            component_scores=components,
            reasons=reasons,
            vetoes=vetoes,
            persistence_confirmed=persistence_confirmed,
            early_stage=stage == "EARLY",
            metrics={
                "extension_pct": round(extension_pct, 5),
                "premium_move_pct": round(premium_move_pct, 4),
                "pullback_depth_pct": round(pullback_depth, 5),
            },
        )

    def evaluate_gamma(
        self,
        snapshot: MarketSnapshot,
        feature: SnapshotFeature,
        history: Sequence[SnapshotFeature],
        regime: MarketRegimeResult,
        breakout: BreakoutResult,
        route: StrategyRouteDecision,
        trap_analysis: TrapAnalysis,
        config: GammaConfig,
    ) -> TriggerEvaluation:
        recent = list(history)[-5:]
        prev = recent[-1] if recent else feature
        recent_ranges = [max(item.spot_high - item.spot_low, 1e-6) for item in recent] or [max(feature.spot_high - feature.spot_low, 1e-6)]
        compression = mean(recent_ranges) / max(feature.spot_open * 0.004, 1e-6)
        spot_impulse_pct = abs((feature.spot_price - prev.spot_price) / max(prev.spot_price, 1e-6))
        call_expansion = (feature.call_price - prev.call_price) / max(prev.call_price, 1e-6)
        put_expansion = (feature.put_price - prev.put_price) / max(prev.put_price, 1e-6)
        premium_expansion = call_expansion if regime.direction != "DOWN" else put_expansion
        participation_proxy = float(breakout.metrics.get("volume_multiplier", regime.metrics.get("volume_multiplier", 1.0)))
        persistence_confirmed = breakout.persistence_count >= self.trigger_config.confirm_ticks
        false_breakout_risk = max(trap_analysis.trap_risk_score, feature.wickiness, 1.0 - breakout.confidence)
        extension_pct = abs((feature.spot_price - feature.spot_open) / max(feature.spot_open, 1e-6))
        too_extended = extension_pct >= self.trigger_config.max_extension_pct or premium_expansion >= config.max_premium_chase_pct
        late_day = route.time_window_state == "LATE_DAY_GAMMA"

        candidates: list[tuple[str, float, list[str], dict[str, float]]] = []
        breakout_expansion_up = _clamp(
            (1.0 if breakout.direction == "UP" else 0.0) * 0.30
            + breakout.confidence * 0.22
            + _clamp(premium_expansion / 0.12) * 0.20
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.14
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.14
        )
        candidates.append(("BREAKOUT_EXPANSION_UP", breakout_expansion_up, ["upside breakout expansion active"], {"participation_proxy": round(participation_proxy, 3)}))

        breakout_expansion_down = _clamp(
            (1.0 if breakout.direction == "DOWN" else 0.0) * 0.30
            + breakout.confidence * 0.22
            + _clamp((-premium_expansion) / 0.12) * 0.20
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.14
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.14
        )
        candidates.append(("BREAKOUT_EXPANSION_DOWN", breakout_expansion_down, ["downside breakout expansion active"], {"participation_proxy": round(participation_proxy, 3)}))

        range_escape_up = _clamp(
            (1.0 if compression < 0.85 and breakout.direction == "UP" else 0.0) * 0.30
            + breakout.confidence * 0.22
            + _clamp(premium_expansion / 0.1) * 0.18
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.16
            + (1.0 if late_day else 0.0) * 0.14
        )
        candidates.append(("RANGE_ESCAPE_UP", range_escape_up, ["range compression escaped to upside"], {"compression_proxy": round(compression, 3)}))

        range_escape_down = _clamp(
            (1.0 if compression < 0.85 and breakout.direction == "DOWN" else 0.0) * 0.30
            + breakout.confidence * 0.22
            + _clamp((-premium_expansion) / 0.1) * 0.18
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.16
            + (1.0 if late_day else 0.0) * 0.14
        )
        candidates.append(("RANGE_ESCAPE_DOWN", range_escape_down, ["range compression escaped to downside"], {"compression_proxy": round(compression, 3)}))

        short_cover = _clamp(
            (1.0 if regime.direction == "UP" else 0.0) * 0.24
            + _clamp(premium_expansion / 0.14) * 0.24
            + _clamp(spot_impulse_pct / 0.0015) * 0.18
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.18
            + (1.0 if feature.vwap_state == "ABOVE" else 0.0) * 0.16
        )
        candidates.append(("SHORT_COVERING_EXPANSION", short_cover, ["short-covering style expansion"], {"spot_impulse_pct": round(spot_impulse_pct, 5)}))

        long_unwind = _clamp(
            (1.0 if regime.direction == "DOWN" else 0.0) * 0.24
            + _clamp((-premium_expansion) / 0.14) * 0.24
            + _clamp(spot_impulse_pct / 0.0015) * 0.18
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.18
            + (1.0 if feature.vwap_state == "BELOW" else 0.0) * 0.16
        )
        candidates.append(("LONG_UNWINDING_EXPANSION", long_unwind, ["long-unwinding style expansion"], {"spot_impulse_pct": round(spot_impulse_pct, 5)}))

        late_accel_up = _clamp(
            (1.0 if late_day and regime.direction == "UP" else 0.0) * 0.34
            + breakout.confidence * 0.20
            + _clamp(premium_expansion / 0.12) * 0.20
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.16
            + (1.0 if persistence_confirmed else 0.0) * 0.10
        )
        candidates.append(("LATE_DAY_ACCELERATION_UP", late_accel_up, ["late-day upside acceleration active"], {"late_day": 1.0 if late_day else 0.0}))

        late_accel_down = _clamp(
            (1.0 if late_day and regime.direction == "DOWN" else 0.0) * 0.34
            + breakout.confidence * 0.20
            + _clamp((-premium_expansion) / 0.12) * 0.20
            + _clamp(participation_proxy / max(config.min_participation_proxy, 1e-6)) * 0.16
            + (1.0 if persistence_confirmed else 0.0) * 0.10
        )
        candidates.append(("LATE_DAY_ACCELERATION_DOWN", late_accel_down, ["late-day downside acceleration active"], {"late_day": 1.0 if late_day else 0.0}))

        if false_breakout_risk >= config.max_false_breakout_risk:
            return TriggerEvaluation(
                strategy_name="gamma",
                trigger_type="FAILED_BREAKOUT_RISK",
                trigger_confidence=round(false_breakout_risk, 3),
                trigger_stage="INVALID",
                component_scores={"false_breakout_risk": round(false_breakout_risk, 3)},
                reasons=["Breakout trigger detected but false-breakout risk too high; no trade"],
                vetoes=["false_breakout_risk"],
                metrics={
                    "extension_pct": round(extension_pct, 5),
                    "premium_expansion_pct": round(premium_expansion, 4),
                    "participation_proxy": round(participation_proxy, 3),
                },
            )

        trigger_type, score, reasons, components = max(candidates, key=lambda item: item[1])
        vetoes: list[str] = []
        if too_extended:
            vetoes.append("move_too_extended")
        if participation_proxy < config.min_participation_proxy:
            vetoes.append("weak_participation")
        if trap_analysis.downgrade_to_wait:
            vetoes.append("trap_risk")
        if feature.wickiness > self.trigger_config.max_wick_ratio:
            vetoes.append("wick_rejection_large")

        threshold = {
            "BREAKOUT_EXPANSION_UP": config.min_breakout_expansion_score,
            "BREAKOUT_EXPANSION_DOWN": config.min_breakout_expansion_score,
            "RANGE_ESCAPE_UP": config.min_range_escape_score,
            "RANGE_ESCAPE_DOWN": config.min_range_escape_score,
            "SHORT_COVERING_EXPANSION": config.min_acceleration_score,
            "LONG_UNWINDING_EXPANSION": config.min_acceleration_score,
            "LATE_DAY_ACCELERATION_UP": config.min_acceleration_score,
            "LATE_DAY_ACCELERATION_DOWN": config.min_acceleration_score,
        }.get(trigger_type, self.trigger_config.min_confidence)

        if score < threshold:
            return TriggerEvaluation(
                strategy_name="gamma",
                trigger_type="NO_VALID_GAMMA_TRIGGER",
                trigger_confidence=round(score, 3),
                trigger_stage="INVALID",
                component_scores=components,
                reasons=["Valid regime but no aligned gamma trigger pattern yet"],
                vetoes=vetoes,
                metrics={
                    "extension_pct": round(extension_pct, 5),
                    "premium_expansion_pct": round(premium_expansion, 4),
                    "participation_proxy": round(participation_proxy, 3),
                },
            )

        stage = "CONFIRMED" if persistence_confirmed else "EARLY"
        return TriggerEvaluation(
            strategy_name="gamma",
            trigger_type=trigger_type,
            trigger_confidence=round(score, 3),
            trigger_stage=stage,
            component_scores=components,
            reasons=reasons,
            vetoes=vetoes,
            persistence_confirmed=persistence_confirmed,
            early_stage=stage == "EARLY",
            metrics={
                "extension_pct": round(extension_pct, 5),
                "premium_expansion_pct": round(premium_expansion, 4),
                "participation_proxy": round(participation_proxy, 3),
            },
        )
