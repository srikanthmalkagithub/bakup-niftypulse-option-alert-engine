from __future__ import annotations

from datetime import datetime, timedelta

from app.config import MarketConfig
from app.services.live_market_state import LiveMarketState, LiveTick
from app.services.market_data_service import MarketDataService


def _service() -> MarketDataService:
    service = object.__new__(MarketDataService)
    service.config = MarketConfig(
        provider="kite",
        api_key="x",
        access_token="y",
        underlying_symbol="NSE:NIFTY 50",
        options_exchange="NFO",
        expiry_code="07APR",
        strike_step=50,
        strikes_each_side=1,
    )
    service._instrument_rows = [
        {"tradingsymbol": "NIFTY07APR22750CE", "expiry": "2026-04-07", "instrument_token": 101, "name": "NIFTY", "instrument_type": "CE", "strike": 22750},
        {"tradingsymbol": "NIFTY07APR22650PE", "expiry": "2026-04-07", "instrument_token": 102, "name": "NIFTY", "instrument_type": "PE", "strike": 22650},
    ]
    service._symbol_expiry_map = None
    return service


def test_live_market_state_builds_micro_bar():
    state = LiveMarketState()
    base = datetime(2026, 4, 2, 9, 30, 0)
    state.update_tick(LiveTick("NSE:NIFTY 50", 1, 22700.0, base, oi=0, volume=100))
    state.update_tick(LiveTick("NSE:NIFTY 50", 1, 22710.0, base + timedelta(milliseconds=400), oi=0, volume=120))
    state.update_tick(LiveTick("NSE:NIFTY 50", 1, 22695.0, base + timedelta(milliseconds=800), oi=0, volume=140))

    bar = state.build_micro_bar("NSE:NIFTY 50", base, base + timedelta(seconds=1))

    assert bar is not None
    assert bar.open == 22700.0
    assert bar.high == 22710.0
    assert bar.low == 22695.0
    assert bar.close == 22695.0


def test_build_snapshot_from_live_state_uses_latest_bars():
    service = _service()
    state = LiveMarketState()
    base = datetime(2026, 4, 2, 9, 30, 0)

    state.update_tick(LiveTick("NSE:NIFTY 50", 1, 22700.0, base, volume=100))
    state.update_tick(LiveTick("NSE:NIFTY 50", 1, 22700.0, base + timedelta(milliseconds=200), volume=110))
    state.update_tick(LiveTick("NIFTY07APR22750CE", 101, 21.5, base + timedelta(milliseconds=300), oi=1000, volume=50, bid_price=21.4, ask_price=21.6))
    state.update_tick(LiveTick("NIFTY07APR22650PE", 102, 18.25, base + timedelta(milliseconds=350), oi=900, volume=55, bid_price=18.2, ask_price=18.3))

    snapshot = service.build_snapshot_from_live_state(
        state,
        include_watchlist=False,
        bucket_start=base,
        bucket_end=base + timedelta(seconds=1),
    )

    assert snapshot is not None
    assert snapshot.spot.last_price == 22700.0
    assert snapshot.call.symbol == "NIFTY07APR22750CE"
    assert snapshot.call.bid_price == 21.4
    assert snapshot.put.ask_price == 18.3
