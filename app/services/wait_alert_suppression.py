"""Stateful suppression for repetitive outbound WAIT alerts."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import AlertConfig
from app.models.signal import Signal

logger = logging.getLogger(__name__)


def _ensure_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _normalize_text(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _confidence_bucket(confidence: float, bucket_size: int) -> int:
    pct = max(0.0, min(100.0, confidence * 100.0))
    return int(pct // bucket_size) * bucket_size


@dataclass(frozen=True)
class WaitAlertFingerprint:
    strategy_name: str
    index_name: str
    symbol: str
    reason: str
    bias: str
    regime: str
    breakout: str
    trigger: str
    confidence_bucket: int
    market_state: str
    trap_state: str


@dataclass
class WaitAlertSuppressionState:
    last_fingerprint: WaitAlertFingerprint | None = None
    consecutive_count: int = 0
    suppression_active: bool = False
    last_sent_at: datetime | None = None
    last_heartbeat_at: datetime | None = None


@dataclass
class WaitAlertSuppressor:
    config: AlertConfig
    _state_by_strategy: dict[str, WaitAlertSuppressionState] | None = None

    def __post_init__(self) -> None:
        if self._state_by_strategy is None:
            self._state_by_strategy = {}

    def should_emit(self, signal: Signal) -> tuple[bool, str]:
        if signal.action != "WAIT":
            self.reset(signal.strategy_name, f"action changed to {signal.action}")
            return True, ""

        if not self.config.wait_alert_suppression_enabled:
            return True, ""

        fingerprint = self.build_fingerprint(signal)
        state = self._state_by_strategy.setdefault(signal.strategy_name, WaitAlertSuppressionState())
        now = _ensure_datetime(signal.timestamp)

        if state.last_fingerprint != fingerprint:
            if state.last_fingerprint is not None:
                logger.info("WAIT suppression reset for %s due to state change", signal.strategy_name)
            state.last_fingerprint = fingerprint
            state.consecutive_count = 1
            state.suppression_active = False
            state.last_sent_at = now
            state.last_heartbeat_at = None
            logger.info("WAIT alert sent for %s (count=1)", signal.strategy_name)
            return True, "WAIT alert sent (count=1)"

        state.consecutive_count += 1
        if state.consecutive_count <= self.config.wait_alert_max_consecutive:
            state.last_sent_at = now
            logger.info(
                "WAIT alert sent for %s (count=%d/%d)",
                signal.strategy_name,
                state.consecutive_count,
                self.config.wait_alert_max_consecutive,
            )
            return True, f"WAIT alert sent (count={state.consecutive_count})"

        state.suppression_active = True
        if self._should_send_heartbeat(state, now):
            state.last_sent_at = now
            state.last_heartbeat_at = now
            logger.info(
                "WAIT heartbeat sent for %s after suppression (count=%d)",
                signal.strategy_name,
                state.consecutive_count,
            )
            return True, "WAIT heartbeat sent after suppression window"

        logger.info(
            "WAIT alert suppressed for %s (count=%d)",
            signal.strategy_name,
            state.consecutive_count,
        )
        return False, f"Repeated WAIT alert suppressed (count={state.consecutive_count})"

    def reset(self, strategy_name: str, reason: str) -> None:
        state = self._state_by_strategy.setdefault(strategy_name, WaitAlertSuppressionState())
        if state.last_fingerprint is not None or state.consecutive_count:
            logger.info("WAIT suppression reset for %s due to %s", strategy_name, reason)
        self._state_by_strategy[strategy_name] = WaitAlertSuppressionState()

    def build_fingerprint(self, signal: Signal) -> WaitAlertFingerprint:
        metadata = signal.metadata
        reason = _normalize_text(signal.reason or metadata.get("trigger_reason") or metadata.get("entry_block_reason"))
        bias = "|".join(
            filter(
                None,
                [
                    _normalize_text(metadata.get("active_bias")),
                    _normalize_text(metadata.get("direction")),
                    _normalize_text(metadata.get("spot_direction")),
                    _normalize_text(metadata.get("trade_side")),
                ],
            )
        )
        regime = "|".join(
            filter(
                None,
                [
                    _normalize_text(metadata.get("market_regime")),
                    _normalize_text(metadata.get("strategy_route")),
                    _normalize_text(metadata.get("time_window_state")),
                ],
            )
        )
        breakout = "|".join(
            filter(
                None,
                [
                    _normalize_text(metadata.get("breakout_state")),
                    _normalize_text(metadata.get("breakout_direction")),
                    _normalize_text(metadata.get("alignment_preferred_action")),
                ],
            )
        )
        trigger = "|".join(
            filter(
                None,
                [
                    _normalize_text(metadata.get("trigger_type")),
                    _normalize_text(metadata.get("trigger_stage")),
                    _normalize_text(metadata.get("entry_block_reason")),
                ],
            )
        )
        trap = self._trap_bucket(metadata)
        market_state = "closed" if bool(metadata.get("session_guard")) else "open"
        return WaitAlertFingerprint(
            strategy_name=_normalize_text(signal.strategy_name),
            index_name=_normalize_text(signal.index_name),
            symbol=_normalize_text(signal.symbol or "-"),
            reason=reason,
            bias=bias,
            regime=regime,
            breakout=breakout,
            trigger=trigger,
            confidence_bucket=_confidence_bucket(signal.confidence, self.config.wait_alert_confidence_bucket),
            market_state=market_state,
            trap_state=trap,
        )

    def _should_send_heartbeat(self, state: WaitAlertSuppressionState, now: datetime) -> bool:
        minutes = self.config.wait_alert_heartbeat_minutes
        if minutes <= 0:
            return False
        baseline = state.last_heartbeat_at or state.last_sent_at
        if baseline is None:
            return True
        return now - baseline >= timedelta(minutes=minutes)

    @staticmethod
    def _trap_bucket(metadata: dict[str, Any]) -> str:
        trap_analysis = metadata.get("trap_analysis")
        if isinstance(trap_analysis, dict):
            trap_type = _normalize_text(trap_analysis.get("trap_type"))
            trap_reason = _normalize_text(trap_analysis.get("trap_reason"))
            downgrade = "downgrade" if trap_analysis.get("downgrade_to_wait") else ""
            block = "block" if trap_analysis.get("block_entry") else ""
            return "|".join(filter(None, [trap_type, trap_reason, downgrade, block]))
        combined = metadata.get("combined_trap_analysis")
        if isinstance(combined, dict):
            trap_type = _normalize_text(combined.get("trap_type"))
            downgrade = "downgrade" if combined.get("downgrade_to_wait") else ""
            block = "block" if combined.get("block_entry") else ""
            return "|".join(filter(None, [trap_type, downgrade, block]))
        return ""
