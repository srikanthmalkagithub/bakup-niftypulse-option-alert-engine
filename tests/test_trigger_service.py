from __future__ import annotations

from datetime import datetime

from app.config import BreakoutConfig, GammaConfig, RoutingConfig, ScalpingConfig, TimeWindowConfig, TriggerConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.trap_analysis import TrapAnalysis
from app.services.breakout_service import BreakoutResult
from app.services.market_regime_service import MarketRegimeResult, SnapshotFeature
from app.services.strategy_router import StrategyRouteDecision
from app.services.trigger_service import TriggerService


def _feature(
    spot_price: float,
    spot_open: float,
    spot_high: float,
    spot_low: float,
    spot_close: float,
    call_price: float,
    put_price: float,
    call_oi: int,
    put_oi: int,
    vwap_state: str = "ABOVE",
    wickiness: float = 0.2,
    quote_completeness: float = 1.0,
) -> SnapshotFeature:
    return SnapshotFeature(
        timestamp_label="x",
        spot_price=spot_price,
        spot_open=spot_open,
        spot_high=spot_high,
        spot_low=spot_low,
        spot_close=spot_close,
        call_price=call_price,
        put_price=put_price,
        call_oi=call_oi,
        put_oi=put_oi,
        quote_completeness=quote_completeness,
        vwap_state=vwap_state,
        wickiness=wickiness,
    )


def _snapshot(feature: SnapshotFeature) -> MarketSnapshot:
    ts = datetime.now()
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote("NSE:NIFTY 50", feature.spot_price, OHLC(feature.spot_open, feature.spot_high, feature.spot_low, feature.spot_close), quote_time=ts),
        call=OptionQuote("NIFTY30MAR22550CE", feature.call_price, feature.call_oi, OHLC(max(1, feature.call_price - 5), feature.call_price + 2, max(1, feature.call_price - 6), feature.call_price), quote_time=ts),
        put=OptionQuote("NIFTY30MAR22450PE", feature.put_price, feature.put_oi, OHLC(max(1, feature.put_price - 5), feature.put_price + 2, max(1, feature.put_price - 6), feature.put_price), quote_time=ts),
        all_options={},
    )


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


def test_scalp_trigger_detects_pullback_continuation_up():
    service = TriggerService(TriggerConfig())
    history = [
        _feature(22500, 22480, 22505, 22470, 22500, 15, 12, 1200, 950),
        _feature(22496, 22480, 22504, 22472, 22495, 14.5, 12.4, 1210, 960),
    ]
    current = _feature(22512, 22480, 22515, 22474, 22510, 16.8, 11.5, 1300, 920)
    trigger = service.evaluate_scalp(
        snapshot=_snapshot(current),
        feature=current,
        history=history,
        regime=MarketRegimeResult("TREND_UP", 0.79, "UP", {}, {"volume_multiplier": 1.12, "spot_move_pct": 0.0018}, []),
        breakout=BreakoutResult("NONE", 0.28, "FLAT", 0.28, 0, {"volume_multiplier": 1.12}, []),
        route=_route("ENABLE_SCALP_ONLY", True, False),
        trap_analysis=TrapAnalysis(trap_risk_score=0.1),
        config=ScalpingConfig(True, 8, 25, 0.2, 0.1, 2.0, 0.08, 12, 3, 0.03, 0.0015, 0.03, 8, 0.03),
    )

    assert trigger.trigger_type == "PULLBACK_CONTINUATION_UP"
    assert trigger.trigger_confidence >= 0.52


def test_gamma_trigger_detects_breakout_expansion_confirmed():
    service = TriggerService(TriggerConfig(confirm_ticks=2))
    history = [
        _feature(22500, 22480, 22505, 22470, 22498, 15, 12, 1200, 950),
        _feature(22520, 22480, 22524, 22472, 22518, 18, 10, 1400, 880),
    ]
    current = _feature(22540, 22480, 22544, 22474, 22538, 22, 8, 1750, 820)
    trigger = service.evaluate_gamma(
        snapshot=_snapshot(current),
        feature=current,
        history=history,
        regime=MarketRegimeResult("EXPANSION_UP", 0.84, "UP", {}, {"volume_multiplier": 1.35, "spot_move_pct": 0.0032}, []),
        breakout=BreakoutResult("BREAKOUT_UP_CONFIRMED", 0.82, "UP", 0.83, 2, {"volume_multiplier": 1.35}, []),
        route=_route("ENABLE_GAMMA_ONLY", False, True, time_window_state="LATE_DAY_GAMMA", priority_strategy="gamma"),
        trap_analysis=TrapAnalysis(trap_risk_score=0.08),
        config=GammaConfig(True, 6, 4, 5, 20, 0.2, 0.35, 0.12, 0.1, 45, 4, 0.4, 0.4, 0.12, 0.0015, 15, 0.05),
    )

    assert trigger.trigger_type in {"BREAKOUT_EXPANSION_UP", "LATE_DAY_ACCELERATION_UP", "SHORT_COVERING_EXPANSION"}
    assert trigger.trigger_stage == "CONFIRMED"


def test_trigger_engine_degrades_gracefully_on_reduced_data():
    service = TriggerService(TriggerConfig())
    current = _feature(22502, 22495, 22508, 22492, 22500, 14, 13, 0, 0, quote_completeness=0.5, wickiness=0.45)
    trigger = service.evaluate_scalp(
        snapshot=_snapshot(current),
        feature=current,
        history=[],
        regime=MarketRegimeResult("LOW_QUALITY", 0.42, "UP", {}, {"volume_multiplier": 0.9, "spot_move_pct": 0.0003}, []),
        breakout=BreakoutResult("NONE", 0.18, "FLAT", 0.18, 0, {"volume_multiplier": 0.9}, []),
        route=_route("ENABLE_NEITHER", False, False),
        trap_analysis=TrapAnalysis(trap_risk_score=0.2),
        config=ScalpingConfig(True, 8, 25, 0.2, 0.1, 2.0, 0.08, 12, 3, 0.03, 0.0015, 0.03, 8, 0.03),
    )

    assert trigger.trigger_type in {"NO_VALID_SCALP_TRIGGER", "VWAP_RECLAIM_LONG", "PULLBACK_CONTINUATION_UP"}
    assert 0.0 <= trigger.trigger_confidence <= 1.0
