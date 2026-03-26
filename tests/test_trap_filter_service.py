from app.config import TrapFilterConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.services.trap_filter_service import TrapFilterService


def _snapshot(
    spot_last: float,
    spot_open: float,
    spot_high: float,
    spot_low: float,
    spot_close: float,
    ce_ltp: float,
    pe_ltp: float,
    ce_oi: int,
    pe_oi: int,
) -> MarketSnapshot:
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote(
            symbol="NSE:NIFTY 50",
            last_price=spot_last,
            ohlc=OHLC(open=spot_open, high=spot_high, low=spot_low, close=spot_close),
        ),
        call=OptionQuote(symbol="NIFTY30MAR22550CE", last_price=ce_ltp, oi=ce_oi, ohlc=OHLC(10, 20, 8, 15)),
        put=OptionQuote(symbol="NIFTY30MAR22450PE", last_price=pe_ltp, oi=pe_oi, ohlc=OHLC(10, 20, 8, 15)),
        all_options={},
    )


def _cfg() -> TrapFilterConfig:
    return TrapFilterConfig(
        trap_enabled=True,
        block_threshold=0.75,
        wait_threshold=0.50,
        premium_spot_div_threshold=0.40,
        weak_follow_through_threshold=0.35,
        oi_trap_threshold=0.40,
        vwap_trap_threshold=0.45,
        reversal_risk_threshold=0.50,
        confidence_penalty_high=0.30,
        confidence_penalty_medium=0.15,
    )


def test_clean_setup_low_trap_risk():
    service = TrapFilterService()
    snap = _snapshot(spot_last=22580, spot_open=22500, spot_high=22620, spot_low=22490, spot_close=22595, ce_ltp=18, pe_ltp=12, ce_oi=1800, pe_oi=900)

    result = service.analyze_trap_risk(snap, _cfg(), "UP", candidate_premium=18, candidate_oi=1800)

    assert result.trap_type == "NONE"
    assert result.block_entry is False
    assert result.downgrade_to_wait is False
    assert result.trap_risk_score < 0.5


def test_fake_breakout_block_entry_on_multiple_flags():
    service = TrapFilterService()
    snap = _snapshot(spot_last=22502, spot_open=22500, spot_high=22600, spot_low=22480, spot_close=22490, ce_ltp=30, pe_ltp=10, ce_oi=200, pe_oi=2000)

    result = service.analyze_trap_risk(snap, _cfg(), "UP", candidate_premium=30, candidate_oi=200)

    assert result.block_entry is True or result.trap_risk_score >= 0.75
    assert result.trap_type in {"VWAP_TRAP", "BEAR_TRAP", "PREMIUM_TRAP", "OI_TRAP", "FAKE_BREAKOUT"}
    assert len(result.trap_flags) >= 2


def test_fake_breakdown_detected():
    service = TrapFilterService()
    snap = _snapshot(spot_last=22498, spot_open=22500, spot_high=22540, spot_low=22400, spot_close=22530, ce_ltp=25, pe_ltp=9, ce_oi=2200, pe_oi=300)

    result = service.analyze_trap_risk(snap, _cfg(), "DOWN", candidate_premium=9, candidate_oi=300)

    assert result.trap_type in {"VWAP_TRAP", "BULL_TRAP", "OI_TRAP", "FAKE_BREAKDOWN"}
    assert result.trap_risk_score > 0


def test_directionless_market_downgrade_wait():
    service = TrapFilterService()
    snap = _snapshot(spot_last=22500, spot_open=22500, spot_high=22520, spot_low=22480, spot_close=22500, ce_ltp=12, pe_ltp=12, ce_oi=1200, pe_oi=1200)

    result = service.analyze_trap_risk(snap, _cfg(), "FLAT", candidate_premium=12, candidate_oi=1200)

    assert result.downgrade_to_wait is True
    assert result.block_entry is False
    assert result.trap_type == "WEAK_FOLLOW_THROUGH"
