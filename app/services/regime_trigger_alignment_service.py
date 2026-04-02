"""Validate trigger compatibility with current regime, route, and veto rules."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import AlignmentConfig, TriggerConfig
from app.services.trigger_service import TriggerEvaluation
from app.services.market_regime_service import MarketRegimeResult
from app.services.strategy_router import StrategyRouteDecision


@dataclass(frozen=True)
class AlignmentResult:
    strategy_name: str
    alignment_ok: bool
    alignment_score: float
    preferred_action: str
    vetoes: list[str] = field(default_factory=list)
    reason: str = ""


def _clamp(value: float, lower: float = 0.0, upper: float = 1.0) -> float:
    return max(lower, min(upper, value))


@dataclass
class RegimeTriggerAlignmentService:
    trigger_config: TriggerConfig
    alignment_config: AlignmentConfig

    def evaluate(
        self,
        strategy_name: str,
        regime: MarketRegimeResult,
        route: StrategyRouteDecision,
        trigger: TriggerEvaluation,
    ) -> AlignmentResult:
        vetoes = list(trigger.vetoes)
        valid_triggers = self._valid_trigger_map(strategy_name).get(regime.regime, set())

        if trigger.trigger_type.startswith("NO_VALID_"):
            vetoes.append("no_valid_trigger")
        elif trigger.trigger_type == "FAILED_BREAKOUT_RISK":
            vetoes.append("failed_breakout_risk")
        elif trigger.trigger_type not in valid_triggers:
            vetoes.append("regime_trigger_mismatch")

        if trigger.trigger_stage == "EARLY" and not self.trigger_config.early_entry_allowed:
            vetoes.append("early_trigger_not_allowed")

        if route.time_window_state == "LUNCH_BLOCK":
            if strategy_name == "gamma":
                if self.alignment_config.lunch_allow_only_confirmed_gamma_triggers and trigger.trigger_stage != "CONFIRMED":
                    vetoes.append("lunch_requires_confirmed_gamma_trigger")
            else:
                vetoes.append("lunch_scalp_trigger_blocked")

        if strategy_name == "scalp" and self.alignment_config.block_scalp_when_gamma_priority:
            if route.priority_strategy == "gamma" and route.route in {"ENABLE_GAMMA_ONLY", "ENABLE_BOTH"}:
                vetoes.append("gamma_priority_active")

        if strategy_name == "gamma" and self.alignment_config.block_gamma_if_router_not_approved and not route.allow_gamma:
            vetoes.append("router_not_approved")

        if strategy_name == "scalp" and not route.allow_scalp:
            vetoes.append("router_not_approved")

        base_score = (
            trigger.trigger_confidence * 0.52
            + regime.confidence * 0.20
            + (0.18 if trigger.trigger_type in valid_triggers else 0.0)
            + (0.10 if trigger.trigger_stage == "CONFIRMED" else 0.0)
        )
        alignment_score = _clamp(base_score - (0.12 * len(set(vetoes))))
        alignment_ok = alignment_score >= self.alignment_config.min_score and not vetoes
        preferred_action = "BUY" if alignment_ok else ("WAIT" if trigger.trigger_type not in {"FAILED_BREAKOUT_RISK"} else "NO TRADE")

        if alignment_ok:
            reason = (
                f"{regime.regime} regime aligned with {trigger.trigger_stage.lower()} "
                f"{trigger.trigger_type.lower().replace('_', ' ')}"
            )
        elif "failed_breakout_risk" in vetoes:
            reason = "Breakout trigger detected but false-breakout risk too high; no trade"
        elif "no_valid_trigger" in vetoes:
            reason = "Valid regime but no aligned trigger pattern yet"
        elif "gamma_priority_active" in vetoes:
            reason = "Scalp trigger detected but gamma priority is active in the current expansion state"
        else:
            reason = "Trigger detected but regime-trigger alignment failed"

        return AlignmentResult(
            strategy_name=strategy_name,
            alignment_ok=alignment_ok,
            alignment_score=round(alignment_score, 3),
            preferred_action=preferred_action,
            vetoes=sorted(set(vetoes)),
            reason=reason,
        )

    @staticmethod
    def _valid_trigger_map(strategy_name: str) -> dict[str, set[str]]:
        if strategy_name == "scalp":
            return {
                "TREND_UP": {"PULLBACK_CONTINUATION_UP", "VWAP_RECLAIM_LONG", "MICRO_BREAKOUT_UP"},
                "TREND_DOWN": {"PULLBACK_CONTINUATION_DOWN", "VWAP_REJECTION_SHORT", "MICRO_BREAKDOWN_DOWN"},
                "BREAKOUT_SETUP": {"MICRO_BREAKOUT_UP", "VWAP_RECLAIM_LONG", "PULLBACK_CONTINUATION_UP"},
                "BREAKDOWN_SETUP": {"MICRO_BREAKDOWN_DOWN", "VWAP_REJECTION_SHORT", "PULLBACK_CONTINUATION_DOWN"},
                "EXPANSION_UP": {"MICRO_BREAKOUT_UP"},
                "EXPANSION_DOWN": {"MICRO_BREAKDOWN_DOWN"},
                "RANGE_BOUND": {"RANGE_FADE_LONG", "RANGE_FADE_SHORT"},
            }
        return {
            "EXPANSION_UP": {"BREAKOUT_EXPANSION_UP", "RANGE_ESCAPE_UP", "SHORT_COVERING_EXPANSION", "LATE_DAY_ACCELERATION_UP"},
            "EXPANSION_DOWN": {"BREAKOUT_EXPANSION_DOWN", "RANGE_ESCAPE_DOWN", "LONG_UNWINDING_EXPANSION", "LATE_DAY_ACCELERATION_DOWN"},
            "BREAKOUT_SETUP": {"BREAKOUT_EXPANSION_UP", "RANGE_ESCAPE_UP"},
            "BREAKDOWN_SETUP": {"BREAKOUT_EXPANSION_DOWN", "RANGE_ESCAPE_DOWN"},
            "RANGE_BOUND": {"RANGE_ESCAPE_UP", "RANGE_ESCAPE_DOWN"},
            "TREND_UP": {"BREAKOUT_EXPANSION_UP"},
            "TREND_DOWN": {"BREAKOUT_EXPANSION_DOWN"},
        }
