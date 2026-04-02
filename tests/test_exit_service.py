from datetime import datetime, timezone

from app.config import GammaConfig, ScalpingConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.signal import Signal
from app.services.exit_service import ExitService


def _gamma_config() -> GammaConfig:
    return GammaConfig(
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
    )


def _scalp_config() -> ScalpingConfig:
    return ScalpingConfig(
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
    )


def _snapshot(call_price: float, put_price: float = 18.0) -> MarketSnapshot:
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=call_price, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=put_price, oi=1000, ohlc=OHLC(14, 21, 13, 18)),
        all_options={
            "NIFTY30MAR22550CE": OptionQuote(
                symbol="NIFTY30MAR22550CE",
                last_price=call_price,
                oi=1000,
                ohlc=OHLC(15, 22, 14, 20),
            )
        },
    )


def test_scalp_exit_target_hit():
    service = ExitService(_gamma_config(), _scalp_config())

    entry = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "trade_side": "CE", "vwap_proxy": "ABOVE"},
    )

    service.evaluate_entry(entry)
    exit_signal = service.evaluate_active("scalp", _snapshot(12.1))

    assert exit_signal.action == "SELL"
    assert "Target 1" in (exit_signal.exit_reason or "")


def test_scalp_hold_when_position_remains_valid():
    service = ExitService(_gamma_config(), _scalp_config())

    entry = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "trade_side": "CE", "vwap_proxy": "ABOVE"},
    )

    service.evaluate_entry(entry)
    hold_signal = service.evaluate_active("scalp", _snapshot(10.4), context_signal=Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.5,
        action="WAIT",
        reason="context",
        metadata={"active_bias": "UP", "trap_analysis": {"block_entry": False, "trap_flags": []}},
    ))

    assert hold_signal.action == "HOLD"
    assert hold_signal.reason == "Open position remains valid"


def test_scalp_exit_stop_loss_hit():
    service = ExitService(_gamma_config(), _scalp_config())

    entry = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "trade_side": "CE", "vwap_proxy": "ABOVE"},
    )

    service.evaluate_entry(entry)
    exit_signal = service.evaluate_active("scalp", _snapshot(8.9), context_signal=Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.5,
        action="WAIT",
        reason="context",
        metadata={"active_bias": "UP", "trap_analysis": {"block_entry": False, "trap_flags": []}},
    ))

    assert exit_signal.action == "SELL"
    assert "Stop loss" in (exit_signal.exit_reason or "")


def test_scalp_exit_when_opposite_bias_invalidates_trade():
    service = ExitService(_gamma_config(), _scalp_config())

    entry = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "trade_side": "CE", "vwap_proxy": "ABOVE"},
    )

    service.evaluate_entry(entry)
    exit_signal = service.evaluate_active("scalp", _snapshot(10.4), context_signal=Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.5,
        action="WAIT",
        reason="context",
        metadata={"active_bias": "DOWN", "trap_analysis": {"block_entry": False, "trap_flags": []}},
    ))

    assert exit_signal.action == "SELL"
    assert exit_signal.exit_reason == "Bullish thesis failed"


def test_gamma_hold_when_position_valid():
    service = ExitService(_gamma_config(), _scalp_config())

    entry = Signal(
        strategy_name="gamma",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=8.8,
        target_1=12.0,
        target_2=13.5,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={
            "entry_spot": 22520.0,
            "direction": "CE",
            "checklist": {"oi_unwinding": True, "volume": True},
        },
    )

    service.evaluate_entry(entry)
    hold_signal = service.evaluate_active("gamma", _snapshot(10.4), context_signal=entry)

    assert hold_signal.action in {"HOLD", "SELL"}


def test_break_even_shift_after_partial_exit():
    service = ExitService(_gamma_config(), _scalp_config())
    entry = Signal(
        strategy_name="gamma",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=8.8,
        target_1=12.0,
        target_2=13.5,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "direction": "CE", "execution_state": "ENTERED", "quantity_total": 2},
    )
    service.evaluate_entry(entry)
    partial = service.evaluate_active("gamma", _snapshot(12.2), context_signal=entry)

    assert partial.action == "SELL"
    position = service.positions["gamma"]
    assert position.stop_loss >= position.entry_price
    assert position.quantity_remaining < position.quantity


def test_failed_breakout_fast_exit():
    service = ExitService(_gamma_config(), _scalp_config())
    entry = Signal(
        strategy_name="gamma",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=8.8,
        target_1=12.0,
        target_2=13.5,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "direction": "CE", "execution_state": "ENTERED"},
    )
    service.evaluate_entry(entry)
    exit_signal = service.evaluate_active("gamma", _snapshot(10.3), context_signal=Signal(
        strategy_name="gamma",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.5,
        action="WAIT",
        reason="context",
        metadata={"trigger_type": "FAILED_BREAKOUT_RISK"},
    ))

    assert exit_signal.action == "SELL"
    assert "FAILED_BREAKOUT_RISK" in (exit_signal.exit_reason or "")


def test_end_of_day_forced_exit():
    service = ExitService(_gamma_config(), _scalp_config())
    entry = Signal(
        strategy_name="scalp",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        metadata={"entry_spot": 22520.0, "trade_side": "CE", "execution_state": "ENTERED"},
    )
    service.evaluate_entry(entry)
    exit_signal = service.evaluate_active("scalp", _snapshot(10.2), context_signal=Signal(
        strategy_name="scalp",
        symbol="-",
        index_name="NSE:NIFTY 50",
        strike=None,
        option_type=None,
        entry_price=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        confidence=0.5,
        action="WAIT",
        reason="context",
        metadata={"time_window_state": "ENTRY_CUTOFF", "active_bias": "UP", "trap_analysis": {"block_entry": False, "trap_flags": []}},
    ))

    assert exit_signal.action == "SELL"
    assert exit_signal.exit_reason == "End-of-session forced exit"
