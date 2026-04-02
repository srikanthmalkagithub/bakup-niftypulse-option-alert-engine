"""Build strategy snapshots from shared live market state."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.models.market_data import MarketSnapshot
from app.services.live_market_state import LiveMarketState
from app.services.market_data_service import MarketDataService


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class SnapshotEnvelope:
    strategy_name: str
    snapshot: MarketSnapshot
    bucket_start: datetime
    bucket_end: datetime
    snapshot_id: str
    source: str = "stream"


@dataclass
class SnapshotAggregator:
    live_state: LiveMarketState
    market_data: MarketDataService
    scalp_interval_ms: int
    gamma_interval_ms: int
    _last_emitted_end: dict[str, datetime] = field(default_factory=dict)

    def build_snapshot(self, strategy_name: str, extra_symbols: list[str] | None = None) -> SnapshotEnvelope | None:
        bucket_end = _utc_now()
        interval_ms = self._interval_ms(strategy_name)
        bucket_start = bucket_end - timedelta(milliseconds=interval_ms)
        snapshot = self.market_data.build_snapshot_from_live_state(
            self.live_state,
            include_watchlist=strategy_name == "gamma",
            extra_symbols=extra_symbols,
            strategy_name=strategy_name,
            bucket_start=bucket_start,
            bucket_end=bucket_end,
        )
        if snapshot is None:
            return None
        prior = self._last_emitted_end.get(strategy_name)
        if prior is not None and bucket_end <= prior:
            return None
        self._last_emitted_end[strategy_name] = bucket_end
        snapshot_id = f"{strategy_name}|{int(bucket_end.timestamp() * 1000)}"
        return SnapshotEnvelope(
            strategy_name=strategy_name,
            snapshot=snapshot,
            bucket_start=bucket_start,
            bucket_end=bucket_end,
            snapshot_id=snapshot_id,
        )

    def _interval_ms(self, strategy_name: str) -> int:
        if strategy_name == "scalp":
            return self.scalp_interval_ms
        if strategy_name == "gamma":
            return self.gamma_interval_ms
        raise ValueError(f"Unsupported strategy for streaming snapshot: {strategy_name}")
