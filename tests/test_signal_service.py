from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.config import (
    AppConfig,
    GammaConfig,
    MarketConfig,
    RuntimeConfig,
    ScalpingConfig,
    StreamConfig,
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
        stream=StreamConfig(
            enabled=False,
            scalp_interval_ms=1000,
            gamma_interval_ms=2000,
            heartbeat_stale_seconds=3,
            scalp_quote_stale_seconds=3,
            gamma_quote_stale_seconds=5,
            reconnect_min_backoff_seconds=1,
            reconnect_max_backoff_seconds=30,
            fallback_to_rest_for_gamma=True,
            manage_only_on_stream_stale=True,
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


def _sample_snapshot() -> MarketSnapshot:
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=18.0, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={},
    )


def _build_service(config: AppConfig | None = None) -> SignalService:
    config = config or _sample_config()
    snapshot = _sample_snapshot()
    exit_service = ExitService(config.gamma, config.scalping, config.execution)
    return SignalService(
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


def _wait_signal(
    *,
    strategy_name: str = "scalp",
    symbol: str = "NIFTY30MAR22550CE",
    confidence: float = 0.61,
    reason: str = "Bullish bias exists but score 3/6 is below entry threshold 4",
    timestamp: datetime | None = None,
    metadata: dict | None = None,
) -> Signal:
    return Signal(
        strategy_name=strategy_name,
        symbol=symbol,
        index_name="NSE:NIFTY 50",
        strike=22550 if symbol != "-" else None,
        option_type="CE" if symbol.endswith("CE") else None,
        entry_price=20.0 if symbol != "-" else None,
        stop_loss=18.0 if symbol != "-" else None,
        target_1=24.0 if symbol != "-" else None,
        target_2=28.0 if symbol != "-" else None,
        confidence=confidence,
        action="WAIT",
        reason=reason,
        timestamp=timestamp or datetime.now(timezone.utc),
        metadata=metadata or {
            "active_bias": "UP",
            "market_regime": "TREND",
            "breakout_state": "NONE",
            "trigger_type": "NO_VALID_SCALP_TRIGGER",
        },
    )


def _buy_signal(timestamp: datetime | None = None) -> Signal:
    return Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.82,
        action="BUY",
        reason="Breakout confirmed",
        timestamp=timestamp or datetime.now(timezone.utc),
        metadata={"trigger_type": "MICRO_BREAKOUT_UP"},
    )


def _sell_signal(timestamp: datetime | None = None) -> Signal:
    return Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.78,
        action="SELL",
        current_price=24.0,
        reason="Target achieved",
        timestamp=timestamp or datetime.now(timezone.utc),
        metadata={"trigger_type": "EXIT_TARGET"},
    )


def test_signal_service_run_cycle_both_modes():
    config = _sample_config()
    snapshot = _sample_snapshot()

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
    import datetime as dt

    open_time = dt.datetime(2026, 3, 25, 10, 0, 0)
    closed_time = dt.datetime(2026, 3, 28, 10, 0, 0)

    assert is_market_open(open_time, "09:15", "15:30")
    assert not is_market_open(closed_time, "09:15", "15:30")


def test_send_startup_alerts_respects_mode():
    service = _build_service()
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
    snapshot = _sample_snapshot()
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


def test_same_wait_repeated_five_times_first_three_sent():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)
    outcomes = []

    for offset in range(5):
        outcomes.append(service._should_send(_wait_signal(timestamp=base + timedelta(minutes=offset))))

    assert outcomes[:3] == [(True, ""), (True, ""), (True, "")]
    assert outcomes[3][0] is False
    assert outcomes[4][0] is False


def test_wait_repeated_then_buy_resets_suppression():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    for offset in range(4):
        service._should_send(_wait_signal(timestamp=base + timedelta(minutes=offset)))

    assert service._should_send(_buy_signal(base + timedelta(minutes=5))) == (True, "")
    assert service._should_send(_wait_signal(timestamp=base + timedelta(minutes=6))) == (True, "")


def test_wait_reason_change_reactivates_alert():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    for offset in range(4):
        service._should_send(_wait_signal(timestamp=base + timedelta(minutes=offset)))

    changed = _wait_signal(
        reason="Range compression escaped to upside but breakout persistence still incomplete",
        timestamp=base + timedelta(minutes=5),
    )
    assert service._should_send(changed) == (True, "")


def test_wait_confidence_within_same_bucket_stays_suppressed():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    service._should_send(_wait_signal(confidence=0.61, timestamp=base))
    service._should_send(_wait_signal(confidence=0.63, timestamp=base + timedelta(minutes=1)))
    service._should_send(_wait_signal(confidence=0.64, timestamp=base + timedelta(minutes=2)))
    fourth = service._should_send(_wait_signal(confidence=0.64, timestamp=base + timedelta(minutes=3)))

    assert fourth[0] is False


def test_wait_confidence_bucket_change_reactivates_alert():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    for offset in range(4):
        service._should_send(_wait_signal(confidence=0.61, timestamp=base + timedelta(minutes=offset)))

    resumed = service._should_send(_wait_signal(confidence=0.70, timestamp=base + timedelta(minutes=5)))
    assert resumed == (True, "")


def test_wait_heartbeat_sends_periodically_when_enabled():
    config = _sample_config()
    object.__setattr__(config.alerting, "wait_alert_heartbeat_minutes", 10)
    service = _build_service(config)
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    for offset in range(4):
        service._should_send(_wait_signal(timestamp=base + timedelta(minutes=offset)))

    before_heartbeat = service._should_send(_wait_signal(timestamp=base + timedelta(minutes=9)))
    heartbeat = service._should_send(_wait_signal(timestamp=base + timedelta(minutes=13)))

    assert before_heartbeat[0] is False
    assert heartbeat == (True, "")


def test_buy_and_sell_are_never_blocked_by_wait_suppression():
    service = _build_service()
    base = datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc)

    for offset in range(5):
        service._should_send(_wait_signal(timestamp=base + timedelta(minutes=offset)))

    assert service._should_send(_buy_signal(base + timedelta(minutes=6))) == (True, "")
    assert service._should_send(_sell_signal(base + timedelta(minutes=7))) == (True, "")


def test_non_wait_duplicate_scalp_suppression_remains():
    service = _build_service()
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
        action="HOLD",
        reason="Managing open scalp position",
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
        action="HOLD",
        reason="Managing open scalp position",
        metadata={},
    )

    assert service._should_send(first) == (False, "HOLD alerts disabled")
    config = _sample_config()
    object.__setattr__(config.runtime, "send_hold_alerts", True)
    service = _build_service(config)
    assert service._should_send(first) == (True, "")
    assert service._should_send(second) == (False, "Duplicate scalp alert suppressed")
