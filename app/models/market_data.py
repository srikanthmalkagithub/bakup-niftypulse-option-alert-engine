"""Market data models decoupled from external API response shape."""

from __future__ import annotations

from datetime import date, datetime
from dataclasses import dataclass
from typing import Dict, Mapping


@dataclass(frozen=True)
class OHLC:
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class SpotQuote:
    symbol: str
    last_price: float
    ohlc: OHLC
    quote_time: datetime | None = None


@dataclass(frozen=True)
class OptionQuote:
    symbol: str
    last_price: float
    oi: int
    ohlc: OHLC
    expiry: date | None = None
    quote_time: datetime | None = None
    bid_price: float | None = None
    ask_price: float | None = None


@dataclass(frozen=True)
class MarketSnapshot:
    index_name: str
    options_exchange: str
    spot: SpotQuote
    call: OptionQuote
    put: OptionQuote
    all_options: Mapping[str, OptionQuote]
