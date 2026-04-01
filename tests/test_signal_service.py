from dataclasses import dataclass

from app.config import (
    AppConfig,
    GammaConfig,
    MarketConfig,
    RuntimeConfig,
    ScalpingConfig,
    TelegramConfig,
)
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.signal import Signal
from app.services.decision_engine import DecisionEngine
from app.services.exit_service import ExitService
from app.services.signal_audit_service import SignalAuditService
from app.services.signal_service import SignalService, is_market_open
from app.services.state_store import StateStore
from app.services.telegram_service import TelegramService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy


@dataclass
class FakeMarketDataService:
    snapshot: MarketSnapshot
    last_include_watchlist: bool | None = None
    last_extra_symbols: list[str] | None = None

    def fetch_snapshot(
        self,
        include_watchlist: bool = False,
        extra_symbols: list[str] | None = None,
    ) -> MarketSnapshot:
        self.last_include_watchlist = include_watchlist
        self.last_extra_symbols = extra_symbols or []
        return self.snapshot


def _sample_config() -> AppConfig:
    return AppConfig(
        market=MarketConfig(
            provider="kite",
            api_key="x",
            access_token="y",
            underlying_symbol="NSE:NIFTY 50",
            options_exchange="NFO",
            expiry_code="30MAR",
            strike_step=50,
            strikes_each_side=3,
        ),
        telegram=TelegramConfig(
            enabled=False,
            bot_token="",
            chat_id="",
            gamma_bot_token="",
            gamma_chat_id="",
            scalp_bot_token="",
            scalp_chat_id="",
            dedupe_window_seconds=180,
        ),
        runtime=RuntimeConfig(
            poll_seconds=60,
            market_open_time="09:15",
            market_close_time="15:30",
            timezone="Asia/Kolkata",
            mode="both",
            log_level="INFO",
            log_file="logs/app.log",
            quote_stale_seconds=180,
            send_hold_alerts=False,
        ),
        gamma=GammaConfig(
            enabled=True,
            buy_min_score=6,
            wait_min_score=4,
            premium_min=5,
            premium_max=20,
            target_1_pct=0.2,
            target_2_pct=0.35,
            stoploss_pct=0.12,
            trailing_stop_pct=0.1,
            max_hold_minutes=45,
            momentum_stall_cycles=4,
            partial_exit_1_pct=0.4,
            partial_exit_2_pct=0.4,
            reversal_drop_pct=0.12,
            invalidation_buffer_pct=0.0015,
            reentry_cooldown_minutes=15,
            reentry_min_move_pct=0.05,
        ),
        scalping=ScalpingConfig(
            enabled=True,
            premium_min=8,
            premium_max=25,
            target_pct=0.2,
            stoploss_pct=0.1,
            target2_multiplier=2.0,
            trailing_stop_pct=0.08,
            max_hold_minutes=12,
            momentum_stall_cycles=3,
            momentum_progress_pct=0.03,
            breakdown_buffer_pct=0.0015,
            time_exit_min_progress_pct=0.03,
            reentry_cooldown_minutes=8,
            reentry_min_move_pct=0.03,
        ),
    )


def test_signal_service_run_cycle_both_modes():
    config = _sample_config()
    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=18.0, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={},
    )

    exit_service = ExitService(config.gamma, config.scalping)
    service = SignalService(
        config=config,
        market_data=FakeMarketDataService(snapshot=snapshot),
        telegram=TelegramService(config.telegram),
        gamma_strategy=GammaStrategy(config.gamma),
        scalping_strategy=ScalpingStrategy(config.scalping),
        exit_service=exit_service,
        decision_engine=DecisionEngine(
            config=config,
            exit_service=exit_service,
            gamma_strategy=GammaStrategy(config.gamma),
            scalping_strategy=ScalpingStrategy(config.scalping),
        ),
        state_store=StateStore("logs/test_state.json"),
        signal_audit=SignalAuditService("logs/test_signal_audit"),
    )

    signals = service.run_cycle("both")

    assert len(signals) == 2
    assert {s.strategy_name for s in signals} == {"gamma", "scalp"}


def test_is_market_open():
    import datetime

    open_time = datetime.datetime(2026, 3, 25, 10, 0, 0)  # Wednesday
    closed_time = datetime.datetime(2026, 3, 28, 10, 0, 0)  # Saturday

    assert is_market_open(open_time, "09:15", "15:30")
    assert not is_market_open(closed_time, "09:15", "15:30")


def test_send_startup_alerts_respects_mode():
    config = _sample_config()
    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=18.0, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={},
    )

    exit_service = ExitService(config.gamma, config.scalping)
    service = SignalService(
        config=config,
        market_data=FakeMarketDataService(snapshot=snapshot),
        telegram=TelegramService(config.telegram),
        gamma_strategy=GammaStrategy(config.gamma),
        scalping_strategy=ScalpingStrategy(config.scalping),
        exit_service=exit_service,
        decision_engine=DecisionEngine(
            config=config,
            exit_service=exit_service,
            gamma_strategy=GammaStrategy(config.gamma),
            scalping_strategy=ScalpingStrategy(config.scalping),
        ),
        state_store=StateStore("logs/test_state.json"),
        signal_audit=SignalAuditService("logs/test_signal_audit"),
    )

    captured: list[tuple[str, str]] = []

    def fake_send_startup_alert(strategy_name: str, mode: str) -> bool:
        captured.append((strategy_name, mode))
        return True

    service.telegram.send_startup_alert = fake_send_startup_alert  # type: ignore[method-assign]

    service.send_startup_alerts("gamma")
    assert captured == [("gamma", "gamma")]

    captured.clear()
    service.send_startup_alerts("scalp")
    assert captured == [("scalp", "scalp")]

    captured.clear()
    service.send_startup_alerts("both")
    assert captured == [("gamma", "both"), ("scalp", "both")]


def test_run_cycle_requests_active_position_symbols():
    config = _sample_config()
    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=18.0, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={},
    )
    market_data = FakeMarketDataService(snapshot=snapshot)
    exit_service = ExitService(config.gamma, config.scalping)
    exit_service.evaluate_entry(
        Signal(
            strategy_name="gamma",
            symbol="NIFTY07APR22750PE",
            index_name="NSE:NIFTY 50",
            strike=22750,
            option_type="PE",
            entry_price=244.5,
            stop_loss=215.16,
            target_1=293.4,
            target_2=330.08,
            confidence=0.8,
            action="BUY",
            metadata={"entry_spot": 22520.0, "direction": "PE"},
        )
    )

    service = SignalService(
        config=config,
        market_data=market_data,
        telegram=TelegramService(config.telegram),
        gamma_strategy=GammaStrategy(config.gamma),
        scalping_strategy=ScalpingStrategy(config.scalping),
        exit_service=exit_service,
        decision_engine=DecisionEngine(
            config=config,
            exit_service=exit_service,
            gamma_strategy=GammaStrategy(config.gamma),
            scalping_strategy=ScalpingStrategy(config.scalping),
        ),
        state_store=StateStore("logs/test_state.json"),
        signal_audit=SignalAuditService("logs/test_signal_audit"),
    )

    service.run_cycle("gamma")

    assert market_data.last_include_watchlist is True
    assert market_data.last_extra_symbols == ["NIFTY07APR22750PE"]


def test_scalp_duplicate_alerts_are_suppressed():
    config = _sample_config()
    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=18.0, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={},
    )
    exit_service = ExitService(config.gamma, config.scalping)
    service = SignalService(
        config=config,
        market_data=FakeMarketDataService(snapshot=snapshot),
        telegram=TelegramService(config.telegram),
        gamma_strategy=GammaStrategy(config.gamma),
        scalping_strategy=ScalpingStrategy(config.scalping),
        exit_service=exit_service,
        decision_engine=DecisionEngine(
            config=config,
            exit_service=exit_service,
            gamma_strategy=GammaStrategy(config.gamma),
            scalping_strategy=ScalpingStrategy(config.scalping),
        ),
        state_store=StateStore("logs/test_state.json"),
        signal_audit=SignalAuditService("logs/test_signal_audit"),
    )

    first = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.61,
        action="WAIT",
        reason="Bullish bias exists but score 3/6 is below entry threshold 4",
        metadata={},
    )
    second = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.61,
        action="WAIT",
        reason="Bullish bias exists but score 3/6 is below entry threshold 4",
        metadata={},
    )

    should_send_first, _ = service._should_send(first)
    should_send_second, reason = service._should_send(second)

    assert should_send_first is True
    assert should_send_second is False
    assert reason == "Duplicate scalp alert suppressed"
