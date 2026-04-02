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
from app.services.wait_alert_suppression import WaitAlertSuppressor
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
    _wait_alert_suppressor: WaitAlertSuppressor | None = None
    _last_scalp_signature: tuple[str, str, str, int] | None = None

    def __post_init__(self) -> None:
        if self._wait_alert_suppressor is None:
            self._wait_alert_suppressor = WaitAlertSuppressor(self.config.alerting)

    @classmethod
    def from_config(cls, config: AppConfig) -> "SignalService":
        exit_service = ExitService(config.gamma, config.scalping, config.execution)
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
        if signal.action == "WAIT":
            should_send, reason = self._wait_alert_suppressor.should_emit(signal)
            if not should_send:
                return False, reason
        else:
            self._wait_alert_suppressor.reset(signal.strategy_name, f"action changed to {signal.action}")

        if signal.action == "HOLD" and not self.config.runtime.send_hold_alerts:
            return False, "HOLD alerts disabled"

        if signal.strategy_name == "scalp" and signal.action not in {"WAIT", "BUY", "SELL"}:
            signature = (
                signal.action,
                signal.symbol,
                signal.reason,
                int(round(signal.confidence * 100)),
            )
            if self._last_scalp_signature == signature:
                return False, "Duplicate scalp alert suppressed"
            self._last_scalp_signature = signature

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

    def run_cycle_with_snapshot(
        self,
        snapshot: MarketSnapshot,
        mode: str,
        market_open: bool,
        snapshot_metadata: dict[str, object] | None = None,
    ) -> list[Signal]:
        """Run decision cycle using provided snapshot (used by live and replay modes)."""
        signals, traces = self.decision_engine.evaluate_cycle(snapshot, mode, market_open)
        snapshot_metadata = snapshot_metadata or {}

        if snapshot_metadata:
            enriched_signals: list[Signal] = []
            for signal in signals:
                enriched_signals.append(
                    Signal(
                        strategy_name=signal.strategy_name,
                        symbol=signal.symbol,
                        index_name=signal.index_name,
                        strike=signal.strike,
                        option_type=signal.option_type,
                        entry_price=signal.entry_price,
                        stop_loss=signal.stop_loss,
                        target_1=signal.target_1,
                        target_2=signal.target_2,
                        confidence=signal.confidence,
                        action=signal.action,
                        current_price=signal.current_price,
                        trailing_stop=signal.trailing_stop,
                        exit_reason=signal.exit_reason,
                        partial_exit_percent=signal.partial_exit_percent,
                        unrealized_pnl=signal.unrealized_pnl,
                        timestamp=signal.timestamp,
                        reason=signal.reason,
                        metadata={**signal.metadata, **snapshot_metadata},
                    )
                )
            signals = enriched_signals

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

