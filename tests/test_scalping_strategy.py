from dataclasses import dataclass

from app.config import ScalpingConfig, TrapFilterConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.trap_analysis import TrapAnalysis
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


@dataclass
class FakeTrapFilterService:
    analysis: TrapAnalysis

    def analyze_trap_risk(self, snapshot, config, direction, candidate_premium, candidate_oi):
        return self.analysis


def _snapshot(
    spot: float,
    open_price: float,
    ce_price: float,
    pe_price: float,
    ce_oi: int = 1000,
    pe_oi: int = 1000,
) -> MarketSnapshot:
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(symbol="NSE:NIFTY 50", last_price=spot, ohlc=OHLC(open_price, max(spot, open_price) + 30, min(spot, open_price) - 30, spot)),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=ce_price, oi=ce_oi, ohlc=OHLC(18, 24, 16, ce_price)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=pe_price, oi=pe_oi, ohlc=OHLC(18, 24, 16, pe_price)),
        all_options={},
    )


def test_scalping_strategy_emits_buy_when_entry_score_passes():
    strategy = ScalpingStrategy(_scalp_config())

    signal = strategy.evaluate(_snapshot(spot=22520.0, open_price=22400.0, ce_price=20.0, pe_price=30.0))

    assert signal.action == "BUY"
    assert signal.symbol == "NIFTY30MAR22550CE"
    assert signal.metadata["ce_score"] >= strategy.config.min_entry_score
    assert "setup score" in signal.reason


def test_scalping_strategy_waits_when_bias_exists_but_score_too_low():
    strategy = ScalpingStrategy(
        _scalp_config(),
        trap_config=TrapFilterConfig(),
        trap_filter_service=FakeTrapFilterService(TrapAnalysis(trap_risk_score=0.0)),
    )

    signal = strategy.evaluate(_snapshot(spot=22405.0, open_price=22400.0, ce_price=32.0, pe_price=30.0, ce_oi=0))

    assert signal.action == "WAIT"
    assert "score" in signal.reason
    assert signal.entry_price is None


def test_scalping_strategy_no_trade_when_directional_bias_absent():
    strategy = ScalpingStrategy(_scalp_config())

    signal = strategy.evaluate(_snapshot(spot=22400.0, open_price=22400.0, ce_price=20.0, pe_price=20.0))

    assert signal.action == "NO TRADE"
    assert signal.reason == "Directional bias absent"


def test_scalping_strategy_wait_when_trap_downgrades_entry():
    strategy = ScalpingStrategy(
        _scalp_config(),
        trap_config=TrapFilterConfig(),
        trap_filter_service=FakeTrapFilterService(
            TrapAnalysis(
                trap_risk_score=0.6,
                trap_flags=["VWAP_MISMATCH"],
                trap_type="VWAP_TRAP",
                trap_reason="VWAP_MISMATCH",
                downgrade_to_wait=True,
                confidence_penalty=0.15,
            )
        ),
    )

    signal = strategy.evaluate(_snapshot(spot=22520.0, open_price=22400.0, ce_price=20.0, pe_price=30.0))

    assert signal.action == "WAIT"
    assert signal.reason.startswith("TRAP RISK:")


def test_scalping_strategy_no_trade_when_trap_blocks_entry():
    strategy = ScalpingStrategy(
        _scalp_config(),
        trap_config=TrapFilterConfig(),
        trap_filter_service=FakeTrapFilterService(
            TrapAnalysis(
                trap_risk_score=0.9,
                trap_flags=["REVERSAL_RISK"],
                trap_type="FAKE_BREAKOUT",
                trap_reason="REVERSAL_RISK",
                block_entry=True,
                confidence_penalty=0.3,
            )
        ),
    )

    signal = strategy.evaluate(_snapshot(spot=22520.0, open_price=22400.0, ce_price=20.0, pe_price=30.0))

    assert signal.action == "NO TRADE"
    assert signal.reason.startswith("TRAP DETECTED:")
