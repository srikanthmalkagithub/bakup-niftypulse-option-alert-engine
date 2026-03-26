"""Persistent state store for strategy positions and recent exits."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from app.models.position import Position


class StateStore:
    """JSON-backed persistence for open positions and recent exit memory."""

    def __init__(self, path: str = "logs/state.json") -> None:
        self.path = Path(path)

    @staticmethod
    def _serialize_position(position: Position) -> Dict[str, Any]:
        data = asdict(position)
        data["entry_time"] = position.entry_time.isoformat()
        return data

    @staticmethod
    def _deserialize_position(raw: Dict[str, Any]) -> Position:
        raw = dict(raw)
        raw["entry_time"] = datetime.fromisoformat(raw["entry_time"])
        return Position(**raw)

    @staticmethod
    def _serialize_recent_exits(recent_exits: Dict[str, dict]) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for strategy, value in recent_exits.items():
            item = dict(value)
            ts = item.get("timestamp")
            if isinstance(ts, datetime):
                item["timestamp"] = ts.isoformat()
            out[strategy] = item
        return out

    @staticmethod
    def _deserialize_recent_exits(raw: Dict[str, dict]) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for strategy, value in raw.items():
            item = dict(value)
            ts = item.get("timestamp")
            if isinstance(ts, str):
                item["timestamp"] = datetime.fromisoformat(ts)
            out[strategy] = item
        return out

    def load(self) -> tuple[Dict[str, Position], Dict[str, dict]]:
        if not self.path.exists():
            return {}, {}

        payload = json.loads(self.path.read_text(encoding="utf-8"))

        positions_raw = payload.get("positions", {})
        positions = {
            strategy: self._deserialize_position(data)
            for strategy, data in positions_raw.items()
        }

        recent_exits_raw = payload.get("recent_exits", {})
        recent_exits = self._deserialize_recent_exits(recent_exits_raw)

        return positions, recent_exits

    def save(self, positions: Dict[str, Position], recent_exits: Dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "positions": {
                strategy: self._serialize_position(position)
                for strategy, position in positions.items()
            },
            "recent_exits": self._serialize_recent_exits(recent_exits),
        }

        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
