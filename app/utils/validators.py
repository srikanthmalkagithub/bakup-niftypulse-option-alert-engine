"""Validation helpers for external market-data payloads."""

from __future__ import annotations

from typing import Any, Mapping


REQUIRED_OHLC_KEYS = {"open", "high", "low", "close"}


def ensure_mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"Expected mapping for {name}.")
    return value


def ensure_ohlc(ohlc: Mapping[str, Any], name: str) -> None:
    missing = REQUIRED_OHLC_KEYS - set(ohlc.keys())
    if missing:
        raise ValueError(f"Missing OHLC keys for {name}: {sorted(missing)}")


def to_float(value: Any, name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid float for {name}: {value}") from exc


def to_int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid int for {name}: {value}") from exc
