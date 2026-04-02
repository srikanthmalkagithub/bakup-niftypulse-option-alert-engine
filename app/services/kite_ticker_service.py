"""Lightweight KiteTicker wrapper that updates shared live market state."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Iterable

from app.config import MarketConfig, StreamConfig
from app.services.live_market_state import LiveMarketState

logger = logging.getLogger(__name__)


@dataclass
class KiteTickerService:
    market_config: MarketConfig
    stream_config: StreamConfig
    live_state: LiveMarketState
    _ticker: object | None = field(default=None, init=False, repr=False)
    _subscribed_tokens: list[int] = field(default_factory=list, init=False, repr=False)

    def connect(self, instrument_tokens: Iterable[int]) -> None:
        try:
            from kiteconnect import KiteTicker
        except ImportError as exc:
            raise RuntimeError("kiteconnect package with KiteTicker support is required for streaming mode") from exc

        self._subscribed_tokens = sorted({int(token) for token in instrument_tokens if int(token) > 0})
        if not self._subscribed_tokens:
            raise ValueError("No instrument tokens supplied for KiteTicker subscription")

        access_token = self.market_config.access_token
        self.live_state.mark_connecting()
        self._ticker = KiteTicker(self.market_config.api_key, access_token)
        self._ticker.on_connect = self._on_connect
        self._ticker.on_ticks = self._on_ticks
        self._ticker.on_close = self._on_close
        self._ticker.on_error = self._on_error
        self._ticker.on_reconnect = self._on_reconnect
        self._ticker.on_noreconnect = self._on_noreconnect
        self._ticker.connect(threaded=True)

    def close(self) -> None:
        if self._ticker is None:
            return
        close = getattr(self._ticker, "close", None)
        if callable(close):
            close()

    def wait_until_ready(self, timeout_seconds: int = 15) -> bool:
        deadline = time.time() + timeout_seconds
        while time.time() < deadline:
            if self.live_state.snapshot_status().state == "LIVE":
                return True
            time.sleep(0.2)
        return False

    def _on_connect(self, ws: object, response: object) -> None:
        logger.info("KiteTicker connected; subscribing to %d instruments", len(self._subscribed_tokens))
        self.live_state.mark_connected()
        subscribe = getattr(ws, "subscribe", None)
        set_mode = getattr(ws, "set_mode", None)
        mode_full = getattr(ws, "MODE_FULL", "full")
        if callable(subscribe):
            subscribe(self._subscribed_tokens)
        if callable(set_mode):
            set_mode(mode_full, self._subscribed_tokens)

    def _on_ticks(self, ws: object, ticks: list[dict]) -> None:
        self.live_state.ingest_kite_ticks(ticks)

    def _on_close(self, ws: object, code: int, reason: str) -> None:
        logger.warning("KiteTicker closed code=%s reason=%s", code, reason)
        self.live_state.mark_disconnected(reason=reason)

    def _on_error(self, ws: object, code: int, reason: str) -> None:
        message = f"code={code} reason={reason}"
        logger.exception("KiteTicker error %s", message)
        self.live_state.mark_error(message)

    def _on_reconnect(self, ws: object, attempts_count: int) -> None:
        logger.warning("KiteTicker reconnect attempt=%d", attempts_count)
        self.live_state.mark_disconnected(reason="reconnecting", reconnect_attempts=attempts_count)

    def _on_noreconnect(self, ws: object) -> None:
        logger.error("KiteTicker exhausted reconnect attempts")
        self.live_state.mark_error("reconnect attempts exhausted", reconnect_attempts=self.live_state.snapshot_status().reconnect_attempts)
