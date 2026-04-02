"""Streaming runner that feeds snapshot-based strategy evaluation."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.config import AppConfig
from app.services.kite_ticker_service import KiteTickerService
from app.services.live_market_state import LiveMarketState
from app.services.signal_service import SignalService, is_market_open
from app.services.snapshot_aggregator import SnapshotAggregator

logger = logging.getLogger(__name__)


@dataclass
class LiveStreamRunner:
    config: AppConfig
    signal_service: SignalService
    market_data: object

    def run(self, mode: str) -> None:
        live_state = LiveMarketState()
        instrument_map = self.market_data.streaming_instrument_map(mode)
        live_state.register_instruments({token: symbol for symbol, token in instrument_map.items()})

        ticker = KiteTickerService(self.config.market, self.config.stream, live_state)
        aggregator = SnapshotAggregator(
            live_state=live_state,
            market_data=self.market_data,
            scalp_interval_ms=self.config.stream.scalp_interval_ms,
            gamma_interval_ms=self.config.stream.gamma_interval_ms,
        )
        ticker.connect(instrument_map.values())
        if not ticker.wait_until_ready():
            raise RuntimeError("Streaming connection did not become ready in time")

        next_run = {
            "scalp": datetime.now() + timedelta(milliseconds=self.config.stream.scalp_interval_ms),
            "gamma": datetime.now() + timedelta(milliseconds=self.config.stream.gamma_interval_ms),
        }

        try:
            while True:
                now = datetime.now()
                market_open = is_market_open(now, self.config.runtime.market_open_time, self.config.runtime.market_close_time)
                for strategy in self.signal_service.active_strategies(mode):
                    if now < next_run[strategy]:
                        continue
                    envelope = aggregator.build_snapshot(
                        strategy,
                        extra_symbols=self.signal_service.exit_service.active_position_symbols([strategy]),
                    )
                    if envelope is None:
                        next_run[strategy] = now + timedelta(milliseconds=self._interval_ms(strategy))
                        continue
                    self.signal_service.run_cycle_with_snapshot(
                        envelope.snapshot,
                        mode=strategy,
                        market_open=market_open,
                        snapshot_metadata={
                            "snapshot_id": envelope.snapshot_id,
                            "bucket_start": envelope.bucket_start.isoformat(),
                            "bucket_end": envelope.bucket_end.isoformat(),
                            "source_mode": envelope.source,
                            "strategy_window": strategy,
                        },
                    )
                    next_run[strategy] = now + timedelta(milliseconds=self._interval_ms(strategy))
                time.sleep(0.05)
        finally:
            ticker.close()

    def _interval_ms(self, strategy: str) -> int:
        return self.config.stream.scalp_interval_ms if strategy == "scalp" else self.config.stream.gamma_interval_ms
