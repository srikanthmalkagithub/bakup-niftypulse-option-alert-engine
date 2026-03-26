from app.config import ScalpingConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.strategies.scalping_strategy import ScalpingStrategy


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


def test_scalping_strategy_ce_buy_signal():
    strategy = ScalpingStrategy(_scalp_config())

    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22520.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22530.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=20.0, oi=1000, ohlc=OHLC(15, 22, 14, 20)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=30.0, oi=1000, ohlc=OHLC(25, 35, 20, 30)),
        all_options={},
    )

    signal = strategy.evaluate(snapshot)

    assert signal.strategy_name == "scalp"
    assert "trap_analysis" in signal.metadata
    assert signal.action == "BUY"
    assert signal.entry_price == 20.0
    assert signal.target_1 == 24.0
    assert signal.stop_loss == 18.0


def test_scalping_strategy_no_trade():
    strategy = ScalpingStrategy(_scalp_config())

    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22400.0, ohlc=OHLC(22400.0, 22450.0, 22350.0, 22400.0)),
        call=OptionQuote(symbol="NIFTY30MAR22450CE", last_price=40.0, oi=500, ohlc=OHLC(35, 42, 30, 40)),
        put=OptionQuote(symbol="NIFTY30MAR22350PE", last_price=40.0, oi=500, ohlc=OHLC(35, 42, 30, 40)),
        all_options={},
    )

    signal = strategy.evaluate(snapshot)

    assert signal.action in {"WAIT", "NO TRADE"}
    assert "trap_analysis" in signal.metadata
    assert signal.entry_price is None
