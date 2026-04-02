from datetime import datetime

from app.config import AppConfig, GammaConfig, MarketConfig, RuntimeConfig, ScalpingConfig, StreamConfig, TelegramConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.services.decision_engine import DecisionEngine
from app.services.exit_service import ExitService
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
    )


def _snapshot(with_time: bool = True) -> MarketSnapshot:
    ts = datetime.now() if with_time else None
    call = OptionQuote("NIFTY30MAR22550CE", 20.0, 1000, OHLC(15, 22, 14, 20), quote_time=ts)
    put = OptionQuote("NIFTY30MAR22450PE", 18.0, 1000, OHLC(14, 21, 13, 18), quote_time=ts)
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote("NSE:NIFTY 50", 22520.0, OHLC(22400, 22600, 22350, 22530), quote_time=ts),
        call=call,
        put=put,
        all_options={call.symbol: call, put.symbol: put},
    )


def _engine() -> tuple[DecisionEngine, ExitService]:
    config = _config()
    exit_service = ExitService(config.gamma, config.scalping)
    engine = DecisionEngine(config, exit_service, GammaStrategy(config.gamma), ScalpingStrategy(config.scalping))
    return engine, exit_service


def test_no_position_actions_are_entry_only():
    engine, _ = _engine()
    signals, _ = engine.evaluate_cycle(_snapshot(), mode="both", market_open=True)

    for signal in signals:
        assert signal.action in {"BUY", "WAIT", "NO TRADE"}


def test_active_position_actions_are_hold_or_sell_only():
    engine, exit_service = _engine()
    snapshot = _snapshot()

    entry_signals, _ = engine.evaluate_cycle(snapshot, mode="gamma", market_open=True)
    assert entry_signals[0].action in {"BUY", "WAIT", "NO TRADE"}

    # Force position open if strategy gave BUY; if not, create one manually via evaluate_entry path.
    if not exit_service.has_active_position("gamma"):
        exit_service.evaluate_entry(
            entry_signals[0].__class__(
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
                action="BUY",
                reason="forced",
                metadata={"decision": "BUY", "entry_spot": 22520.0, "direction": "CE"},
            )
        )

    active_signals, _ = engine.evaluate_cycle(snapshot, mode="gamma", market_open=True)
    assert active_signals[0].action in {"HOLD", "SELL"}


def test_market_closed_guard_returns_wait():
    engine, _ = _engine()
    signals, _ = engine.evaluate_cycle(_snapshot(), mode="both", market_open=False)

    for signal in signals:
        assert signal.action == "WAIT"
        assert signal.metadata.get("session_guard") is True


def test_stale_guard_returns_wait():
    engine, _ = _engine()
    signals, _ = engine.evaluate_cycle(_snapshot(with_time=False), mode="both", market_open=True)

    for signal in signals:
        assert signal.action == "WAIT"
        assert signal.metadata.get("session_guard") is True
