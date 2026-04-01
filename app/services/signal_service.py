"""Signal orchestration service for strategy execution and notifications."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from app.config import AppConfig
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.decision_engine import DecisionEngine, DecisionTrace
from app.services.exit_service import ExitService
from app.services.market_data_service import MarketDataService
from app.services.signal_audit_service import SignalAuditService
from app.services.state_store import StateStore
from app.services.telegram_service import TelegramService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy

logger = logging.getLogger(__name__)


@dataclass
class SignalService:
    config: AppConfig
    market_data: MarketDataService
    telegram: TelegramService
    gamma_strategy: GammaStrategy
    scalping_strategy: ScalpingStrategy
    exit_service: ExitService
    decision_engine: DecisionEngine
    state_store: StateStore
    signal_audit: SignalAuditService
    _last_action_sent: dict[str, str] = field(default_factory=dict)
    _last_scalp_signature: tuple[str, str, str, int] | None = None

    @classmethod
    def from_config(cls, config: AppConfig) -> "SignalService":
        exit_service = ExitService(config.gamma, config.scalping)
        state_store = StateStore()
        positions, recent_exits = state_store.load()
        exit_service.set_state(positions, recent_exits)

        decision_engine = DecisionEngine(
            config=config,
            exit_service=exit_service,
            gamma_strategy=GammaStrategy(config.gamma, config.trap_filter),
            scalping_strategy=ScalpingStrategy(config.scalping, config.trap_filter),
        )

        return cls(
            config=config,
            market_data=MarketDataService(config.market),
            telegram=TelegramService(config.telegram),
            gamma_strategy=decision_engine.gamma_strategy,
            scalping_strategy=decision_engine.scalping_strategy,
            exit_service=exit_service,
            decision_engine=decision_engine,
            state_store=state_store,
            signal_audit=SignalAuditService(),
        )

    def _should_send(self, signal: Signal) -> tuple[bool, str]:
        if signal.action == "HOLD" and not self.config.runtime.send_hold_alerts:
            return False, "HOLD alerts disabled"

        prev = self._last_action_sent.get(signal.strategy_name)
        self._last_action_sent[signal.strategy_name] = signal.action

        if signal.strategy_name == "scalp":
            signature = (
                signal.action,
                signal.symbol,
                signal.reason,
                int(round(signal.confidence * 100)),
            )
            if self._last_scalp_signature == signature:
                return False, "Duplicate scalp alert suppressed"
            self._last_scalp_signature = signature

        if signal.action == "WAIT" and prev == "WAIT" and signal.metadata.get("session_guard"):
            return False, "Repeated session-guard WAIT suppressed"

        return True, ""

    def active_strategies(self, mode: str) -> list[str]:
        strategies: list[str] = []

        if mode in {"gamma", "both"} and self.config.gamma.enabled:
            strategies.append("gamma")

        if mode in {"scalp", "both"} and self.config.scalping.enabled:
            strategies.append("scalp")

        return strategies

    def send_startup_alerts(self, mode: str) -> None:
        for strategy_name in self.active_strategies(mode):
            self.telegram.send_startup_alert(strategy_name, mode)

    def run_cycle(self, mode: str, market_open: bool = True) -> list[Signal]:
        """Run one polling cycle for selected strategies."""
        include_watchlist = mode in {"gamma", "both"}
        active_symbols = self.exit_service.active_position_symbols(self.active_strategies(mode))
        snapshot = self.market_data.fetch_snapshot(
            include_watchlist=include_watchlist,
            extra_symbols=active_symbols,
        )
        return self.run_cycle_with_snapshot(snapshot, mode=mode, market_open=market_open)

    def run_cycle_with_snapshot(self, snapshot: MarketSnapshot, mode: str, market_open: bool) -> list[Signal]:
        """Run decision cycle using provided snapshot (used by live and replay modes)."""
        signals, traces = self.decision_engine.evaluate_cycle(snapshot, mode, market_open)

        for signal, trace in zip(signals, traces):
            should_send, suppressed_reason = self._should_send(signal)
            trace.sent = should_send
            trace.suppressed_reason = suppressed_reason

            logger.info(
                "DecisionTrace | strategy=%s market=%s freshness=%s active=%s entry=%s exit=%s final=%s reason=%s sent=%s suppressed=%s",
                trace.strategy,
                trace.market_status,
                trace.quote_freshness,
                trace.active_position,
                trace.entry_action,
                trace.exit_action,
                trace.final_action,
                trace.reason,
                trace.sent,
                trace.suppressed_reason,
            )

            if should_send:
                delivered = self.telegram.send(signal)
                if delivered:
                    self.signal_audit.record(signal)

        # Persist every cycle so restarts recover active positions and cooldown state.
        positions, recent_exits = self.exit_service.get_state()
        self.state_store.save(positions, recent_exits)

        return signals


def is_market_open(now: datetime, open_time: str, close_time: str) -> bool:
    if now.weekday() > 4:
        return False
    current = now.strftime("%H:%M")
    return open_time <= current <= close_time

