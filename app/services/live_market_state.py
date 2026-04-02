"""Shared in-memory market state fed by streaming ticks."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Deque, Dict, Iterable, Mapping


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class LiveTick:
    symbol: str
    instrument_token: int
    last_price: float
    event_time: datetime
    oi: int = 0
    volume: int = 0
    bid_price: float | None = None
    ask_price: float | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MicroBar:
    symbol: str
    bucket_start: datetime
    bucket_end: datetime
    open: float
    high: float
    low: float
    close: float
    oi: int
    volume: int
    bid_price: float | None
    ask_price: float | None
    last_event_time: datetime


@dataclass(frozen=True)
class StreamStatus:
    state: str
    connected_at: datetime | None = None
    disconnected_at: datetime | None = None
    last_tick_at: datetime | None = None
    last_error: str = ""
    reconnect_attempts: int = 0


@dataclass
class LiveMarketState:
    max_ticks_per_symbol: int = 512
    _lock: RLock = field(default_factory=RLock, init=False, repr=False)
    _latest_by_symbol: Dict[str, LiveTick] = field(default_factory=dict, init=False, repr=False)
    _ticks_by_symbol: Dict[str, Deque[LiveTick]] = field(default_factory=dict, init=False, repr=False)
    _token_to_symbol: Dict[int, str] = field(default_factory=dict, init=False, repr=False)
    _symbol_to_token: Dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _status: StreamStatus = field(default_factory=lambda: StreamStatus(state="INIT"), init=False, repr=False)

    def register_instruments(self, mapping: Mapping[int, str]) -> None:
        with self._lock:
            self._token_to_symbol.update(mapping)
            for token, symbol in mapping.items():
                self._symbol_to_token[symbol] = token

    def token_for_symbol(self, symbol: str) -> int | None:
        with self._lock:
            return self._symbol_to_token.get(symbol)

    def symbol_for_token(self, instrument_token: int) -> str | None:
        with self._lock:
            return self._token_to_symbol.get(instrument_token)

    def mark_connecting(self) -> None:
        with self._lock:
            self._status = StreamStatus(
                state="CONNECTING",
                connected_at=self._status.connected_at,
                disconnected_at=self._status.disconnected_at,
                last_tick_at=self._status.last_tick_at,
                last_error=self._status.last_error,
                reconnect_attempts=self._status.reconnect_attempts,
            )

    def mark_connected(self) -> None:
        now = _utc_now()
        with self._lock:
            self._status = StreamStatus(
                state="LIVE",
                connected_at=now,
                disconnected_at=None,
                last_tick_at=self._status.last_tick_at,
                last_error="",
                reconnect_attempts=0,
            )

    def mark_disconnected(self, reason: str = "", reconnect_attempts: int = 0) -> None:
        now = _utc_now()
        with self._lock:
            self._status = StreamStatus(
                state="RECONNECTING" if reconnect_attempts else "DISCONNECTED",
                connected_at=self._status.connected_at,
                disconnected_at=now,
                last_tick_at=self._status.last_tick_at,
                last_error=reason,
                reconnect_attempts=reconnect_attempts,
            )

    def mark_error(self, message: str, reconnect_attempts: int = 0) -> None:
        now = _utc_now()
        with self._lock:
            self._status = StreamStatus(
                state="ERROR",
                connected_at=self._status.connected_at,
                disconnected_at=now,
                last_tick_at=self._status.last_tick_at,
                last_error=message,
                reconnect_attempts=reconnect_attempts,
            )

    def update_tick(self, tick: LiveTick) -> None:
        with self._lock:
            self._latest_by_symbol[tick.symbol] = tick
            if tick.instrument_token:
                self._token_to_symbol[tick.instrument_token] = tick.symbol
                self._symbol_to_token[tick.symbol] = tick.instrument_token
            series = self._ticks_by_symbol.setdefault(tick.symbol, deque(maxlen=self.max_ticks_per_symbol))
            series.append(tick)
            self._status = StreamStatus(
                state="LIVE",
                connected_at=self._status.connected_at or tick.event_time,
                disconnected_at=None,
                last_tick_at=tick.event_time,
                last_error="",
                reconnect_attempts=0,
            )

    def ingest_kite_ticks(self, ticks: Iterable[Mapping[str, Any]]) -> None:
        for raw in ticks:
            token = int(raw.get("instrument_token") or 0)
            symbol = self.symbol_for_token(token)
            if not symbol:
                continue
            depth = raw.get("depth") if isinstance(raw.get("depth"), Mapping) else {}
            buy_levels = depth.get("buy") if isinstance(depth, Mapping) else None
            sell_levels = depth.get("sell") if isinstance(depth, Mapping) else None
            bid_price = float(buy_levels[0]["price"]) if isinstance(buy_levels, list) and buy_levels else None
            ask_price = float(sell_levels[0]["price"]) if isinstance(sell_levels, list) and sell_levels else None
            event_time = raw.get("exchange_timestamp") or raw.get("last_trade_time") or _utc_now()
            if not isinstance(event_time, datetime):
                event_time = _utc_now()
            self.update_tick(
                LiveTick(
                    symbol=symbol,
                    instrument_token=token,
                    last_price=float(raw.get("last_price") or 0.0),
                    event_time=event_time,
                    oi=int(raw.get("oi") or 0),
                    volume=int(raw.get("volume") or 0),
                    bid_price=bid_price,
                    ask_price=ask_price,
                    raw=raw,
                )
            )

    def latest_tick(self, symbol: str) -> LiveTick | None:
        with self._lock:
            return self._latest_by_symbol.get(symbol)

    def recent_ticks(self, symbol: str, since: datetime) -> list[LiveTick]:
        with self._lock:
            series = self._ticks_by_symbol.get(symbol, ())
            return [tick for tick in series if tick.event_time >= since]

    def build_micro_bar(self, symbol: str, since: datetime, until: datetime) -> MicroBar | None:
        ticks = self.recent_ticks(symbol, since)
        in_bucket = [tick for tick in ticks if tick.event_time <= until]
        if not in_bucket:
            latest = self.latest_tick(symbol)
            if latest is None:
                return None
            in_bucket = [latest]

        prices = [tick.last_price for tick in in_bucket]
        latest = in_bucket[-1]
        return MicroBar(
            symbol=symbol,
            bucket_start=since,
            bucket_end=until,
            open=in_bucket[0].last_price,
            high=max(prices),
            low=min(prices),
            close=latest.last_price,
            oi=latest.oi,
            volume=latest.volume,
            bid_price=latest.bid_price,
            ask_price=latest.ask_price,
            last_event_time=latest.event_time,
        )

    def snapshot_status(self) -> StreamStatus:
        with self._lock:
            return self._status
