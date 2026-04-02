from __future__ import annotations

from app.config import AlignmentConfig, TriggerConfig
from app.services.market_regime_service import MarketRegimeResult
from app.services.regime_trigger_alignment_service import RegimeTriggerAlignmentService
from app.services.strategy_router import StrategyRouteDecision
from app.services.trigger_service import TriggerEvaluation


def _route(route: str, allow_scalp: bool, allow_gamma: bool, time_window_state: str = "OPENING_MOMENTUM", priority_strategy: str = "scalp") -> StrategyRouteDecision:
    return StrategyRouteDecision(
        route=route,
        time_window_state=time_window_state,
        priority_strategy=priority_strategy,
        entry_allowed=allow_scalp or allow_gamma,
        allow_scalp=allow_scalp,
        allow_gamma=allow_gamma,
        manage_only=False,
        trap_state="CLEAR",
        entry_block_reason=None,
        reason="test",
        metadata={},
    )


def _trigger(strategy_name: str, trigger_type: str, confidence: float, stage: str = "CONFIRMED", vetoes: list[str] | None = None) -> TriggerEvaluation:
    return TriggerEvaluation(
        strategy_name=strategy_name,
        trigger_type=trigger_type,
        trigger_confidence=confidence,
        trigger_stage=stage,
        component_scores={"score": confidence},
        reasons=["test"],
        vetoes=vetoes or [],
        persistence_confirmed=stage == "CONFIRMED",
        early_stage=stage == "EARLY",
        metrics={},
    )


def test_trend_up_pullback_continuation_allows_scalp():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig())
    result = service.evaluate(
        "scalp",
        MarketRegimeResult("TREND_UP", 0.8, "UP", {}, {}, []),
        _route("ENABLE_SCALP_ONLY", True, False),
        _trigger("scalp", "PULLBACK_CONTINUATION_UP", 0.78),
    )

    assert result.alignment_ok is True
    assert result.preferred_action == "BUY"


def test_trend_up_gamma_breakout_trigger_weak_is_blocked():
    service = RegimeTriggerAlignmentService(TriggerConfig(), AlignmentConfig())
    result = service.evaluate(
        "gamma",
        MarketRegimeResult("TREND_UP", 0.75, "UP", {}, {}, []),
        _route("ENABLE_NEITHER", False, False),
        _trigger("gamma", "NO_VALID_GAMMA_TRIGGER", 0.42, stage="INVALID"),
    )

    assert result.alignment_ok is False
    assert "no_valid_trigger" in result.vetoes


def test_expansion_up_breakout_expansion_confirmed_allows_gamma():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig())
    result = service.evaluate(
        "gamma",
        MarketRegimeResult("EXPANSION_UP", 0.86, "UP", {}, {}, []),
        _route("ENABLE_GAMMA_ONLY", False, True, time_window_state="LATE_DAY_GAMMA", priority_strategy="gamma"),
        _trigger("gamma", "BREAKOUT_EXPANSION_UP", 0.84, stage="CONFIRMED"),
    )

    assert result.alignment_ok is True


def test_lunch_block_early_breakout_still_blocked_for_gamma():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig(lunch_allow_only_confirmed_gamma_triggers=True))
    result = service.evaluate(
        "gamma",
        MarketRegimeResult("EXPANSION_UP", 0.83, "UP", {}, {}, []),
        _route("ENABLE_GAMMA_ONLY", False, True, time_window_state="LUNCH_BLOCK", priority_strategy="gamma"),
        _trigger("gamma", "BREAKOUT_EXPANSION_UP", 0.76, stage="EARLY"),
    )

    assert result.alignment_ok is False
    assert "lunch_requires_confirmed_gamma_trigger" in result.vetoes


def test_lunch_block_confirmed_gamma_breakout_allowed():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig(lunch_allow_only_confirmed_gamma_triggers=True))
    result = service.evaluate(
        "gamma",
        MarketRegimeResult("EXPANSION_UP", 0.83, "UP", {}, {}, []),
        _route("ENABLE_GAMMA_ONLY", False, True, time_window_state="LUNCH_BLOCK", priority_strategy="gamma"),
        _trigger("gamma", "BREAKOUT_EXPANSION_UP", 0.82, stage="CONFIRMED"),
    )

    assert result.alignment_ok is True


def test_range_bound_fades_disabled_are_blocked():
    service = RegimeTriggerAlignmentService(TriggerConfig(), AlignmentConfig())
    result = service.evaluate(
        "scalp",
        MarketRegimeResult("RANGE_BOUND", 0.7, "FLAT", {}, {}, []),
        _route("ENABLE_NEITHER", False, False),
        _trigger("scalp", "NO_VALID_SCALP_TRIGGER", 0.48, stage="INVALID"),
    )

    assert result.alignment_ok is False


def test_choppy_any_early_trigger_blocked():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig())
    result = service.evaluate(
        "scalp",
        MarketRegimeResult("CHOPPY_HIGH_NOISE", 0.68, "UP", {}, {}, []),
        _route("ENABLE_NEITHER", False, False),
        _trigger("scalp", "MICRO_BREAKOUT_UP", 0.7, stage="EARLY"),
    )

    assert result.alignment_ok is False
    assert "regime_trigger_mismatch" in result.vetoes


def test_false_breakout_risk_trigger_blocks_gamma():
    service = RegimeTriggerAlignmentService(TriggerConfig(), AlignmentConfig())
    result = service.evaluate(
        "gamma",
        MarketRegimeResult("BREAKOUT_SETUP", 0.74, "UP", {}, {}, []),
        _route("ENABLE_GAMMA_ONLY", False, True),
        _trigger("gamma", "FAILED_BREAKOUT_RISK", 0.8, stage="INVALID"),
    )

    assert result.alignment_ok is False
    assert result.preferred_action == "NO TRADE"


def test_gamma_priority_blocks_scalp():
    service = RegimeTriggerAlignmentService(TriggerConfig(early_entry_allowed=True), AlignmentConfig(block_scalp_when_gamma_priority=True))
    result = service.evaluate(
        "scalp",
        MarketRegimeResult("EXPANSION_UP", 0.84, "UP", {}, {}, []),
        _route("ENABLE_BOTH", True, True, time_window_state="LATE_DAY_GAMMA", priority_strategy="gamma"),
        _trigger("scalp", "PULLBACK_CONTINUATION_UP", 0.8, stage="CONFIRMED"),
    )

    assert result.alignment_ok is False
    assert "gamma_priority_active" in result.vetoes
