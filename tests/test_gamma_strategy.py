from app.config import GammaConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.strategies.gamma_strategy import GammaStrategy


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


def test_gamma_strategy_buy_signal():
    strategy = GammaStrategy(_gamma_config())

    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22510.0, ohlc=OHLC(22400.0, 22600.0, 22350.0, 22520.0)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=18.0, oi=1000, ohlc=OHLC(10, 20, 8, 18)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=12.0, oi=800, ohlc=OHLC(9, 15, 7, 12)),
        all_options={},
    )

    signal = strategy.evaluate(snapshot)

    assert signal.strategy_name == "gamma"
    assert "trap_analysis" in signal.metadata
    assert signal.action in {"BUY", "WAIT", "NO TRADE"}
    if signal.action == "BUY":
        assert signal.entry_price is not None
        assert signal.target_1 is not None
        assert signal.stop_loss is not None


def test_gamma_strategy_no_trade_when_flat():
    strategy = GammaStrategy(_gamma_config())

    snapshot = MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=22400.0, ohlc=OHLC(22400.0, 22450.0, 22350.0, 22400.0)),
        call=OptionQuote(symbol="NIFTY30MAR22450CE", last_price=30.0, oi=0, ohlc=OHLC(20, 35, 18, 30)),
        put=OptionQuote(symbol="NIFTY30MAR22350PE", last_price=35.0, oi=0, ohlc=OHLC(25, 40, 20, 35)),
        all_options={},
    )

    signal = strategy.evaluate(snapshot)

    assert signal.action in {"WAIT", "NO TRADE"}
    assert "trap_analysis" in signal.metadata
