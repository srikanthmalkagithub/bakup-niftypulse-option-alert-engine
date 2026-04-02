from __future__ import annotations

from datetime import datetime, timedelta

from app.config import (
    AppConfig,
    BreakoutConfig,
    GammaConfig,
    MarketConfig,
    RegimeConfig,
    RiskConfig,
    RoutingConfig,
    RuntimeConfig,
    ScalpingConfig,
    StreamConfig,
    TelegramConfig,
    TimeWindowConfig,
)
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.signal import Signal
from app.models.trap_analysis import TrapAnalysis
from app.services.breakout_service import BreakoutResult, BreakoutService
from app.services.decision_engine import DecisionEngine
from app.services.exit_service import ExitService
from app.services.market_regime_service import MarketRegimeResult, MarketRegimeService, SnapshotFeature
from app.services.strategy_router import StrategyRouter
from app.services.telegram_service import TelegramService
from app.services.signal_service import SignalService
from app.services.signal_audit_service import SignalAuditService
from app.services.state_store import StateStore
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy


def _config() -> AppConfig:
    return AppConfig(
        market=MarketConfig("kite", "x", "y", "NSE:NIFTY 50", "NFO", "30MAR", 50, 3),
        telegram=TelegramConfig(False, "", "", "", "", "", "", 180),
        runtime=RuntimeConfig(60, "09:15", "15:30", "Asia/Kolkata", "both", "INFO", "logs/app.log", 180, False),
        stream=StreamConfig(False, 1000, 2000, 3, 3, 5, 1, 30, True, True),
        gamma=GammaConfig(True, 6, 4, 5, 20, 0.2, 0.35, 0.12, 0.1, 45, 4, 0.4, 0.4, 0.12, 0.0015, 15, 0.05),
        scalping=ScalpingConfig(True, 8, 25, 0.2, 0.1, 2.0, 0.08, 12, 3, 0.03, 0.0015, 0.03, 8, 0.03),
        time_windows=TimeWindowConfig(),
        regime=RegimeConfig(),
        breakout=BreakoutConfig(),
        risk=RiskConfig(),
        routing=RoutingConfig(),
    )


def _timestamp(hour: int, minute: int) -> datetime:
    now = datetime.now()
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0)


def _snapshot(
    *,
    spot: float,
    open_price: float,
    high: float,
    low: float,
    close: float,
    ce_price: float,
    pe_price: float,
    ce_oi: int = 1200,
    pe_oi: int = 900,
    ts: datetime | None = None,
) -> MarketSnapshot:
    ts = ts or datetime.now()
    call = OptionQuote("NIFTY30MAR22550CE", ce_price, ce_oi, OHLC(max(5.0, ce_price - 4), ce_price + 2, max(1.0, ce_price - 5), ce_price), quote_time=ts)
    put = OptionQuote("NIFTY30MAR22450PE", pe_price, pe_oi, OHLC(max(5.0, pe_price - 4), pe_price + 2, max(1.0, pe_price - 5), pe_price), quote_time=ts)
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote("NSE:NIFTY 50", spot, OHLC(open_price, high, low, close), quote_time=ts),
        call=call,
        put=put,
        all_options={call.symbol: call, put.symbol: put},
    )


def _feature(
    *,
    spot_price: float,
    spot_open: float,
    spot_high: float,
    spot_low: float,
    spot_close: float,
    call_price: float,
    put_price: float,
    call_oi: int,
    put_oi: int,
    quote_completeness: float = 1.0,
    vwap_state: str = "ABOVE",
    wickiness: float = 0.2,
) -> SnapshotFeature:
    return SnapshotFeature(
        timestamp_label="test",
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


def _engine() -> DecisionEngine:
    config = _config()
    exit_service = ExitService(config.gamma, config.scalping)
    return DecisionEngine(config, exit_service, GammaStrategy(config.gamma), ScalpingStrategy(config.scalping))


def test_time_window_classification():
    router = StrategyRouter(TimeWindowConfig(), BreakoutConfig(), RiskConfig(), RoutingConfig())

    assert router.classify_time_window(_timestamp(9, 30)) == "OPENING_MOMENTUM"
    assert router.classify_time_window(_timestamp(10, 30)) == "MID_MORNING_TREND"
    assert router.classify_time_window(_timestamp(12, 30)) == "LUNCH_BLOCK"
    assert router.classify_time_window(_timestamp(14, 0)) == "LATE_DAY_GAMMA"
    assert router.classify_time_window(_timestamp(15, 21)) == "ENTRY_CUTOFF"


def test_regime_scoring_degrades_gracefully_with_reduced_data():
    service = MarketRegimeService(RegimeConfig())
    feature = _feature(
        spot_price=22510,
        spot_open=22480,
        spot_high=22520,
        spot_low=22470,
        spot_close=22508,
        call_price=18,
        put_price=14,
        call_oi=0,
        put_oi=0,
        quote_completeness=0.5,
        vwap_state="ABOVE",
        wickiness=0.35,
    )

    result = service.classify(feature, [feature], TrapAnalysis(trap_risk_score=0.15))

    assert result.regime in {"LOW_QUALITY", "RANGE_BOUND", "TREND_UP"}
    assert 0.0 <= result.confidence <= 1.0
    assert "quote_completeness" in result.metrics


def test_breakout_confirmation_requires_persistence():
    service = BreakoutService(BreakoutConfig(confirm_ticks=2))
    history = [
        _feature(spot_price=22490, spot_open=22480, spot_high=22500, spot_low=22470, spot_close=22492, call_price=13, put_price=12, call_oi=900, put_oi=900),
        _feature(spot_price=22495, spot_open=22480, spot_high=22502, spot_low=22472, spot_close=22496, call_price=14, put_price=12, call_oi=920, put_oi=910),
    ]
    early_feature = _feature(
        spot_price=22520,
        spot_open=22480,
        spot_high=22525,
        spot_low=22476,
        spot_close=22518,
        call_price=19,
        put_price=10,
        call_oi=1350,
        put_oi=820,
        vwap_state="ABOVE",
        wickiness=0.18,
    )
    confirmed_feature = _feature(
        spot_price=22528,
        spot_open=22480,
        spot_high=22532,
        spot_low=22478,
        spot_close=22526,
        call_price=22,
        put_price=9,
        call_oi=1500,
        put_oi=800,
        vwap_state="ABOVE",
        wickiness=0.16,
    )

    early = service.evaluate(early_feature, history, TrapAnalysis(trap_risk_score=0.1))
    confirmed = service.evaluate(confirmed_feature, history + [early_feature], TrapAnalysis(trap_risk_score=0.1))

    assert early.state in {"BREAKOUT_UP_EARLY", "BREAKOUT_UP_CONFIRMED"}
    assert confirmed.state == "BREAKOUT_UP_CONFIRMED"
    assert confirmed.persistence_count >= 2


def test_morning_trend_allows_scalp():
    engine = _engine()
    warmup = _snapshot(
        spot=22500,
        open_price=22480,
        high=22508,
        low=22472,
        close=22498,
        ce_price=15,
        pe_price=12,
        ce_oi=1200,
        pe_oi=920,
        ts=_timestamp(9, 58),
    )
    snapshot = _snapshot(
        spot=22535,
        open_price=22480,
        high=22545,
        low=22470,
        close=22532,
        ce_price=19,
        pe_price=11,
        ce_oi=1500,
        pe_oi=850,
        ts=_timestamp(10, 0),
    )

    engine.evaluate_cycle(warmup, mode="both", market_open=True)
    signals, _ = engine.evaluate_cycle(snapshot, mode="both", market_open=True)
    scalp = next(signal for signal in signals if signal.strategy_name == "scalp")

    assert scalp.metadata["strategy_route"] in {"ENABLE_SCALP_ONLY", "ENABLE_BOTH"}
    assert scalp.metadata["time_window_state"] == "OPENING_MOMENTUM"
    assert scalp.metadata["market_regime"] in {"TREND_UP", "BREAKOUT_SETUP", "EXPANSION_UP"}


def test_lunch_block_prevents_entry_without_override():
    engine = _engine()
    snapshot = _snapshot(
        spot=22505,
        open_price=22490,
        high=22515,
        low=22480,
        close=22500,
        ce_price=15,
        pe_price=14,
        ce_oi=980,
        pe_oi=960,
        ts=_timestamp(12, 20),
    )

    signals, _ = engine.evaluate_cycle(snapshot, mode="both", market_open=True)

    assert all(signal.metadata["strategy_route"] == "ENABLE_NEITHER" for signal in signals)
    assert all(signal.metadata["time_window_state"] == "LUNCH_BLOCK" for signal in signals)
    assert all("Lunch block" in str(signal.metadata.get("entry_block_reason")) for signal in signals)


def test_lunch_breakout_override_allows_entry():
    engine = _engine()
    first = _snapshot(
        spot=22510,
        open_price=22480,
        high=22514,
        low=22470,
        close=22509,
        ce_price=16,
        pe_price=12,
        ce_oi=1250,
        pe_oi=900,
        ts=_timestamp(12, 10),
    )
    second = _snapshot(
        spot=22542,
        open_price=22480,
        high=22545,
        low=22470,
        close=22540,
        ce_price=22,
        pe_price=9,
        ce_oi=1700,
        pe_oi=820,
        ts=_timestamp(12, 11),
    )
    third = _snapshot(
        spot=22555,
        open_price=22480,
        high=22560,
        low=22472,
        close=22553,
        ce_price=24,
        pe_price=8,
        ce_oi=1850,
        pe_oi=790,
        ts=_timestamp(12, 12),
    )

    engine.evaluate_cycle(first, mode="both", market_open=True)
    engine.evaluate_cycle(second, mode="both", market_open=True)
    signals, _ = engine.evaluate_cycle(third, mode="both", market_open=True)

    assert any(signal.metadata["breakout_state"] == "BREAKOUT_UP_CONFIRMED" for signal in signals)
    assert any(signal.metadata["strategy_route"] in {"ENABLE_GAMMA_ONLY", "ENABLE_BOTH"} for signal in signals)
    assert any(signal.metadata["trigger_type"] != "NO_VALID_GAMMA_TRIGGER" for signal in signals if signal.strategy_name == "gamma")


def test_lunch_block_early_breakout_only_still_blocked():
    engine = _engine()
    first = _snapshot(
        spot=22500,
        open_price=22480,
        high=22504,
        low=22472,
        close=22498,
        ce_price=15,
        pe_price=12,
        ce_oi=1200,
        pe_oi=900,
        ts=_timestamp(12, 5),
    )
    second = _snapshot(
        spot=22528,
        open_price=22480,
        high=22530,
        low=22474,
        close=22526,
        ce_price=18,
        pe_price=10,
        ce_oi=1500,
        pe_oi=860,
        ts=_timestamp(12, 6),
    )

    engine.evaluate_cycle(first, mode="both", market_open=True)
    signals, _ = engine.evaluate_cycle(second, mode="both", market_open=True)
    gamma = next(signal for signal in signals if signal.strategy_name == "gamma")

    assert gamma.metadata["time_window_state"] == "LUNCH_BLOCK"
    assert gamma.metadata["trigger_stage"] == "EARLY"
    assert gamma.action in {"WAIT", "NO TRADE"}


def test_choppy_regime_blocks_both():
    router = StrategyRouter(TimeWindowConfig(), BreakoutConfig(), RiskConfig(), RoutingConfig())
    regime = MarketRegimeResult(
        regime="CHOPPY_HIGH_NOISE",
        confidence=0.7,
        direction="FLAT",
        component_scores={"choppy_score": 0.82},
        metrics={"spot_move_pct": 0.0004, "vwap_state": "MIXED"},
        reasons=["noise and rejection dominate directional structure"],
    )
    breakout = BreakoutResult("NONE", 0.2, "FLAT", 0.2, 0, {"volume_multiplier": 0.9}, ["inside range"])
    decision = router.decide(_timestamp(10, 45), regime, breakout, TrapAnalysis(trap_risk_score=0.1), {}, False)

    assert decision.route == "ENABLE_NEITHER"
    assert "CHOPPY_HIGH_NOISE" in str(decision.entry_block_reason)


def test_late_day_expansion_prefers_gamma():
    engine = _engine()
    first = _snapshot(
        spot=22500,
        open_price=22470,
        high=22505,
        low=22460,
        close=22498,
        ce_price=15,
        pe_price=11,
        ce_oi=1200,
        pe_oi=900,
        ts=_timestamp(14, 0),
    )
    second = _snapshot(
        spot=22570,
        open_price=22470,
        high=22575,
        low=22462,
        close=22568,
        ce_price=25,
        pe_price=8,
        ce_oi=1900,
        pe_oi=760,
        ts=_timestamp(14, 1),
    )

    engine.evaluate_cycle(first, mode="both", market_open=True)
    signals, _ = engine.evaluate_cycle(second, mode="both", market_open=True)

    gamma = next(signal for signal in signals if signal.strategy_name == "gamma")
    assert gamma.metadata["time_window_state"] == "LATE_DAY_GAMMA"
    assert gamma.metadata["priority_strategy"] == "gamma"
    assert gamma.metadata["strategy_route"] in {"ENABLE_GAMMA_ONLY", "ENABLE_BOTH"}


def test_false_breakout_is_blocked():
    router = StrategyRouter(TimeWindowConfig(), BreakoutConfig(), RiskConfig(), RoutingConfig())
    regime = MarketRegimeResult(
        regime="BREAKOUT_SETUP",
        confidence=0.72,
        direction="UP",
        component_scores={"breakout_setup_score": 0.71},
        metrics={"spot_move_pct": 0.0032, "vwap_state": "ABOVE"},
        reasons=["price is pressing recent edge"],
    )
    breakout = BreakoutResult("FALSE_BREAKOUT_RISK", 0.41, "UP", 0.66, 1, {"wickiness": 0.72}, ["rejection wick or trap filter contradicts breakout"])
    decision = router.decide(_timestamp(12, 15), regime, breakout, TrapAnalysis(trap_risk_score=0.2), {}, False)

    assert decision.route == "ENABLE_NEITHER"
    assert decision.entry_block_reason == "False breakout risk due to rejection or trap signal"


def test_too_extended_move_blocks_scalp_even_when_bullish():
    engine = _engine()
    first = _snapshot(
        spot=22500,
        open_price=22480,
        high=22505,
        low=22475,
        close=22499,
        ce_price=14,
        pe_price=12,
        ce_oi=1200,
        pe_oi=900,
        ts=_timestamp(10, 10),
    )
    second = _snapshot(
        spot=22610,
        open_price=22480,
        high=22618,
        low=22476,
        close=22605,
        ce_price=26,
        pe_price=7,
        ce_oi=2100,
        pe_oi=720,
        ts=_timestamp(10, 11),
    )

    engine.evaluate_cycle(first, mode="both", market_open=True)
    signals, _ = engine.evaluate_cycle(second, mode="both", market_open=True)
    scalp = next(signal for signal in signals if signal.strategy_name == "scalp")

    assert scalp.action in {"WAIT", "NO TRADE"}
    assert "move_too_extended" in scalp.metadata.get("alignment_vetoes", []) or "move_too_extended" in scalp.metadata.get("trigger_vetoes", [])


def test_entry_cutoff_blocks_fresh_entries():
    engine = _engine()
    snapshot = _snapshot(
        spot=22560,
        open_price=22480,
        high=22568,
        low=22472,
        close=22558,
        ce_price=22,
        pe_price=9,
        ce_oi=1600,
        pe_oi=800,
        ts=_timestamp(15, 22),
    )

    signals, _ = engine.evaluate_cycle(snapshot, mode="both", market_open=True)

    assert all(signal.metadata["strategy_route"] == "MANAGE_ONLY" for signal in signals)
    assert all(signal.metadata["entry_block_reason"] == "Entry cutoff reached; manage exits only" for signal in signals)


def test_failed_breakout_limit_blocks_repeated_attempts():
    router = StrategyRouter(TimeWindowConfig(), BreakoutConfig(), RiskConfig(max_consecutive_failed_breakouts=2), RoutingConfig())
    loss_signal = Signal(
        strategy_name="gamma",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=27.0,
        confidence=0.8,
        action="SELL",
        timestamp=_timestamp(14, 4),
        reason="Stop loss hit",
        metadata={"pnl_pct": -0.9, "breakout_state": "BREAKOUT_UP_CONFIRMED", "direction": "CE"},
    )
    router.register_signal(loss_signal)
    router.register_signal(loss_signal)

    blocked = router.decide(
        _timestamp(14, 5),
        MarketRegimeResult("EXPANSION_UP", 0.82, "UP", {"expansion_score": 0.8}, {"spot_move_pct": 0.004, "vwap_state": "ABOVE"}, ["expansion"]),
        BreakoutResult("BREAKOUT_UP_CONFIRMED", 0.83, "UP", 0.85, 2, {"volume_multiplier": 1.5}, ["confirmed"]),
        TrapAnalysis(trap_risk_score=0.1),
        {},
        False,
    )

    assert blocked.route == "ENABLE_NEITHER"
    assert blocked.entry_block_reason == "Consecutive failed breakouts limit reached"


def test_duplicate_alert_suppression_compatible_with_router_metadata():
    config = _config()
    exit_service = ExitService(config.gamma, config.scalping)
    service = SignalService(
        config=config,
        market_data=None,  # type: ignore[arg-type]
        telegram=TelegramService(config.telegram),
        gamma_strategy=GammaStrategy(config.gamma),
        scalping_strategy=ScalpingStrategy(config.scalping),
        exit_service=exit_service,
        decision_engine=DecisionEngine(config, exit_service, GammaStrategy(config.gamma), ScalpingStrategy(config.scalping)),
        state_store=StateStore("logs/test_state.json"),
        signal_audit=SignalAuditService("logs/test_signal_audit"),
    )

    first = Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.55,
        action="WAIT",
        reason="Lunch block active; no valid breakout override",
        metadata={"strategy_route": "ENABLE_NEITHER", "time_window_state": "LUNCH_BLOCK"},
    )
    second = Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.55,
        action="WAIT",
        reason="Lunch block active; no valid breakout override",
        metadata={"strategy_route": "ENABLE_NEITHER", "time_window_state": "LUNCH_BLOCK"},
    )

    third = Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.55,
        action="WAIT",
        reason="Lunch block active; no valid breakout override",
        metadata={"strategy_route": "ENABLE_NEITHER", "time_window_state": "LUNCH_BLOCK"},
    )
    fourth = Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.55,
        action="WAIT",
        reason="Lunch block active; no valid breakout override",
        metadata={"strategy_route": "ENABLE_NEITHER", "time_window_state": "LUNCH_BLOCK"},
    )

    assert service._should_send(first) == (True, "")
    assert service._should_send(second) == (True, "")
    assert service._should_send(third) == (True, "")
    assert service._should_send(fourth)[0] is False
