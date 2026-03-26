"""Replay service for running decision pipeline on historical snapshots."""

from __future__ import annotations

import csv
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, List

from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.replay_snapshot import ReplaySnapshot
from app.services.signal_service import SignalService, is_market_open

logger = logging.getLogger(__name__)


class ReplayService:
    """Load historical snapshots and run the same decision pipeline used in live mode."""

    def __init__(self, signal_service: SignalService) -> None:
        self.signal_service = signal_service

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        value = value.strip()
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
        return datetime.fromisoformat(value)

    @staticmethod
    def _parse_date(value: str | None) -> date | None:
        if not value:
            return None
        return datetime.fromisoformat(value).date()

    @staticmethod
    def _to_float(raw: dict, key: str, default: float = 0.0) -> float:
        value = raw.get(key, default)
        if value is None or value == "":
            return default
        return float(value)

    @staticmethod
    def _to_int(raw: dict, key: str, default: int = 0) -> int:
        value = raw.get(key, default)
        if value is None or value == "":
            return default
        return int(float(value))

    def _build_snapshot(self, raw: dict) -> ReplaySnapshot:
        ts = self._parse_timestamp(str(raw["timestamp"]))

        spot = SpotQuote(
            symbol=str(raw.get("index_name", "NSE:NIFTY 50")),
            last_price=self._to_float(raw, "spot_last_price", self._to_float(raw, "spot", 0.0)),
            ohlc=OHLC(
                open=self._to_float(raw, "spot_open"),
                high=self._to_float(raw, "spot_high"),
                low=self._to_float(raw, "spot_low"),
                close=self._to_float(raw, "spot_close", self._to_float(raw, "spot_last_price", 0.0)),
            ),
            quote_time=ts,
        )

        call_symbol = str(raw.get("call_symbol", "NIFTYREPLAYCE"))
        put_symbol = str(raw.get("put_symbol", "NIFTYREPLAYPE"))

        call = OptionQuote(
            symbol=call_symbol,
            last_price=self._to_float(raw, "call_last_price", self._to_float(raw, "call_ltp", 0.0)),
            oi=self._to_int(raw, "call_oi", 0),
            ohlc=OHLC(
                open=self._to_float(raw, "call_open", self._to_float(raw, "call_last_price", 0.0)),
                high=self._to_float(raw, "call_high", self._to_float(raw, "call_last_price", 0.0)),
                low=self._to_float(raw, "call_low", self._to_float(raw, "call_last_price", 0.0)),
                close=self._to_float(raw, "call_close", self._to_float(raw, "call_last_price", 0.0)),
            ),
            expiry=self._parse_date(raw.get("call_expiry")),
            quote_time=ts,
        )

        put = OptionQuote(
            symbol=put_symbol,
            last_price=self._to_float(raw, "put_last_price", self._to_float(raw, "put_ltp", 0.0)),
            oi=self._to_int(raw, "put_oi", 0),
            ohlc=OHLC(
                open=self._to_float(raw, "put_open", self._to_float(raw, "put_last_price", 0.0)),
                high=self._to_float(raw, "put_high", self._to_float(raw, "put_last_price", 0.0)),
                low=self._to_float(raw, "put_low", self._to_float(raw, "put_last_price", 0.0)),
                close=self._to_float(raw, "put_close", self._to_float(raw, "put_last_price", 0.0)),
            ),
            expiry=self._parse_date(raw.get("put_expiry")),
            quote_time=ts,
        )

        snapshot = MarketSnapshot(
            index_name=str(raw.get("index_name", "NSE:NIFTY 50")),
            options_exchange=str(raw.get("options_exchange", "NFO")),
            spot=spot,
            call=call,
            put=put,
            all_options={call_symbol: call, put_symbol: put},
        )
        return ReplaySnapshot(timestamp=ts, snapshot=snapshot)

    def load_file(self, path: str) -> List[ReplaySnapshot]:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"Replay file not found: {path}")

        if file_path.suffix.lower() == ".json":
            raw = json.loads(file_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Replay JSON must be a list of snapshot rows")
            return [self._build_snapshot(dict(row)) for row in raw]

        if file_path.suffix.lower() == ".csv":
            with file_path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                return [self._build_snapshot(dict(row)) for row in reader]

        raise ValueError("Replay file must be .json or .csv")

    def run(self, replay_file: str, mode: str) -> List[tuple[datetime, list[str]]]:
        snapshots = self.load_file(replay_file)
        outcomes: List[tuple[datetime, list[str]]] = []

        for item in snapshots:
            market_open = is_market_open(
                item.timestamp,
                self.signal_service.config.runtime.market_open_time,
                self.signal_service.config.runtime.market_close_time,
            )
            signals = self.signal_service.run_cycle_with_snapshot(
                snapshot=item.snapshot,
                mode=mode,
                market_open=market_open,
            )
            actions = [f"{s.strategy_name}:{s.action}" for s in signals]
            outcomes.append((item.timestamp, actions))
            logger.info("Replay cycle %s | actions=%s", item.timestamp.isoformat(sep=" "), actions)

        return outcomes
