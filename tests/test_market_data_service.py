from __future__ import annotations

import sys
import types

from app.config import MarketConfig
from app.services.market_data_service import MarketDataService


class FakeKiteConnect:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.access_token = ""
        self.quote_calls: list[list[str]] = []

    def set_access_token(self, access_token: str) -> None:
        self.access_token = access_token

    def quote(self, instruments: list[str]) -> dict:
        self.quote_calls.append(list(instruments))

        if instruments == ["NSE:NIFTY 50"]:
            return {
                "NSE:NIFTY 50": {
                    "last_price": 22680.0,
                    "ohlc": {"open": 22600.0, "high": 22720.0, "low": 22550.0, "close": 22640.0},
                    "timestamp": "2026-04-01 12:50:00",
                }
            }

        payload: dict = {}
        for instrument in instruments:
            if instrument == "NFO:NIFTY07APR22750PE":
                payload[instrument] = {
                    "last_price": 251.25,
                    "oi": 1234,
                    "ohlc": {"open": 240.0, "high": 255.0, "low": 238.0, "close": 244.0},
                    "timestamp": "2026-04-01 12:50:00",
                }
            elif instrument in {"NFO:NIFTY07APR22750CE", "NFO:NIFTY07APR22650PE"}:
                payload[instrument] = {
                    "last_price": 20.0,
                    "oi": 1000,
                    "ohlc": {"open": 18.0, "high": 24.0, "low": 17.0, "close": 19.0},
                    "timestamp": "2026-04-01 12:50:00",
                }
        return payload

    def instruments(self, exchange: str) -> list[dict]:
        return [
            {"name": "NIFTY", "instrument_type": "CE", "tradingsymbol": "NIFTY07APR22750CE", "strike": 22750, "expiry": "2026-04-07"},
            {"name": "NIFTY", "instrument_type": "PE", "tradingsymbol": "NIFTY07APR22650PE", "strike": 22650, "expiry": "2026-04-07"},
            {"name": "NIFTY", "instrument_type": "PE", "tradingsymbol": "NIFTY07APR22750PE", "strike": 22750, "expiry": "2026-04-07"},
        ]


def test_fetch_snapshot_keeps_extra_symbols_during_auto_resolve(monkeypatch):
    fake_module = types.SimpleNamespace(KiteConnect=FakeKiteConnect)
    monkeypatch.setitem(sys.modules, "kiteconnect", fake_module)

    service = MarketDataService(
        MarketConfig(
            provider="kite",
            api_key="demo-key",
            access_token="demo-token",
            underlying_symbol="NSE:NIFTY 50",
            options_exchange="NFO",
            expiry_code="30MAR",
            strike_step=50,
            strikes_each_side=1,
        )
    )

    snapshot = service.fetch_snapshot(include_watchlist=False, extra_symbols=["NIFTY07APR22750PE"])

    assert "NIFTY07APR22750PE" in snapshot.all_options
    assert snapshot.all_options["NIFTY07APR22750PE"].last_price == 251.25
    assert service._kite.quote_calls[-1] == [  # type: ignore[attr-defined]
        "NFO:NIFTY07APR22750CE",
        "NFO:NIFTY07APR22650PE",
        "NFO:NIFTY07APR22750PE",
    ]
