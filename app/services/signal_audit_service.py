"""Persistent audit log for delivered trading alerts."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from app.models.signal import Signal


@dataclass
class SignalAuditService:
    base_dir: str = "logs/signal_audit"

    def _path_for_timestamp(self, timestamp: datetime) -> Path:
        return Path(self.base_dir) / f"{timestamp.astimezone().strftime('%Y-%m-%d')}.jsonl"

    def _payload(self, signal: Signal) -> dict[str, Any]:
        return {
            "timestamp": signal.timestamp.astimezone().isoformat(),
            "strategy_name": signal.strategy_name,
            "symbol": signal.symbol,
            "index_name": signal.index_name,
            "strike": signal.strike,
            "option_type": signal.option_type,
            "entry_price": signal.entry_price,
            "stop_loss": signal.stop_loss,
            "target_1": signal.target_1,
            "target_2": signal.target_2,
            "confidence": signal.confidence,
            "action": signal.action,
            "current_price": signal.current_price,
            "trailing_stop": signal.trailing_stop,
            "exit_reason": signal.exit_reason,
            "partial_exit_percent": signal.partial_exit_percent,
            "unrealized_pnl": signal.unrealized_pnl,
            "reason": signal.reason,
            "metadata": asdict(signal).get("metadata", signal.metadata),
        }

    def record(self, signal: Signal) -> None:
        path = self._path_for_timestamp(signal.timestamp)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(self._payload(signal), ensure_ascii=True) + "\n")
