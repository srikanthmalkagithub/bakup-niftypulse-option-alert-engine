"""Central decision engine enforcing one final action per strategy per cycle."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List

from app.config import AppConfig
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.exit_service import ExitService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy

logger = logging.getLogger(__name__)


@dataclass
class DecisionTrace:
    strategy: str
    market_status: str
    quote_freshness: str
    active_position: bool
    entry_action: str
    exit_action: str
    final_action: str
    reason: str
    sent: bool = False
    suppressed_reason: str = ""


@dataclass
class DecisionEngine:
    config: AppConfig
    exit_service: ExitService
    gamma_strategy: GammaStrategy
    scalping_strategy: ScalpingStrategy

    def _latest_quote_time(self, snapshot: MarketSnapshot) -> datetime | None:
        candidates = [snapshot.spot.quote_time, snapshot.call.quote_time, snapshot.put.quote_time]
        available = [t for t in candidates if t is not None]
        return max(available) if available else None

    def _quote_freshness(self, snapshot: MarketSnapshot) -> tuple[bool, str]:
        latest = self._latest_quote_time(snapshot)
        if latest is None:
            return False, "No quote timestamp available"
        if latest.year < 2000:
            return False, "Invalid/placeholder quote timestamp"

        now = datetime.now()
        age = now - latest
        limit = timedelta(seconds=self.config.runtime.quote_stale_seconds)
        if age > limit:
            return False, f"Stale quotes ({int(age.total_seconds())}s old)"
        return True, f"Fresh ({int(age.total_seconds())}s old)"

    @staticmethod
    def _session_guard_signal(strategy: str, snapshot: MarketSnapshot, reason: str) -> Signal:
        return Signal(
            strategy_name=strategy,
            symbol="-",
            index_name=snapshot.index_name,
            strike=None,
            option_type=None,
            entry_price=None,
            stop_loss=None,
            target_1=None,
            target_2=None,
            confidence=0.1,
            action="WAIT",
            reason=reason,
            metadata={"decision": "WAIT", "session_guard": True},
        )

    @staticmethod
    def _normalize_no_position(signal: Signal) -> Signal:
        if signal.action in {"BUY", "WAIT", "NO TRADE"}:
            return signal
        return Signal(
            strategy_name=signal.strategy_name,
            symbol=signal.symbol,
            index_name=signal.index_name,
            strike=signal.strike,
            option_type=signal.option_type,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_1=signal.target_1,
            target_2=signal.target_2,
            confidence=0.2,
            action="WAIT",
            reason=f"Invalid no-position action '{signal.action}' normalized to WAIT",
            metadata={**signal.metadata, "decision": "WAIT", "normalized": True},
        )

    @staticmethod
    def _normalize_active(signal: Signal) -> Signal:
        if signal.action in {"HOLD", "SELL"}:
            return signal
        if signal.action == "WAIT":
            return Signal(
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
                action="HOLD",
                current_price=signal.current_price,
                trailing_stop=signal.trailing_stop,
                unrealized_pnl=signal.unrealized_pnl,
                reason=f"{signal.reason} (normalized to HOLD)",
                metadata={**signal.metadata, "decision": "HOLD", "normalized": True},
            )

        return Signal(
            strategy_name=signal.strategy_name,
            symbol=signal.symbol,
            index_name=signal.index_name,
            strike=signal.strike,
            option_type=signal.option_type,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            target_1=signal.target_1,
            target_2=signal.target_2,
            confidence=0.3,
            action="HOLD",
            current_price=signal.current_price,
            trailing_stop=signal.trailing_stop,
            unrealized_pnl=signal.unrealized_pnl,
            reason=f"Invalid active-position action '{signal.action}' normalized to HOLD",
            metadata={**signal.metadata, "decision": "HOLD", "normalized": True},
        )

    def evaluate_cycle(self, snapshot: MarketSnapshot, mode: str, market_open: bool) -> tuple[List[Signal], List[DecisionTrace]]:
        strategies: list[str] = []
        if mode in {"gamma", "both"} and self.config.gamma.enabled:
            strategies.append("gamma")
        if mode in {"scalp", "both"} and self.config.scalping.enabled:
            strategies.append("scalp")

        traces: List[DecisionTrace] = []
        signals: List[Signal] = []

        fresh, freshness_reason = self._quote_freshness(snapshot)
        market_status = "OPEN" if market_open else "CLOSED"

        for strategy in strategies:
            active = self.exit_service.has_active_position(strategy)

            if not market_open:
                signal = self._session_guard_signal(strategy, snapshot, "Market closed")
                traces.append(
                    DecisionTrace(
                        strategy=strategy,
                        market_status=market_status,
                        quote_freshness=freshness_reason,
                        active_position=active,
                        entry_action="SKIPPED",
                        exit_action="SKIPPED",
                        final_action=signal.action,
                        reason=signal.reason,
                    )
                )
                signals.append(signal)
                continue

            if not fresh:
                signal = self._session_guard_signal(strategy, snapshot, f"Strategy skipped: {freshness_reason}")
                traces.append(
                    DecisionTrace(
                        strategy=strategy,
                        market_status=market_status,
                        quote_freshness=freshness_reason,
                        active_position=active,
                        entry_action="SKIPPED",
                        exit_action="SKIPPED",
                        final_action=signal.action,
                        reason=signal.reason,
                    )
                )
                signals.append(signal)
                continue

            if active:
                context = self.gamma_strategy.evaluate(snapshot) if strategy == "gamma" else self.scalping_strategy.evaluate(snapshot)
                exit_signal = self.exit_service.evaluate_active(strategy, snapshot, context)
                final = self._normalize_active(exit_signal)

                traces.append(
                    DecisionTrace(
                        strategy=strategy,
                        market_status=market_status,
                        quote_freshness=freshness_reason,
                        active_position=True,
                        entry_action="SKIPPED",
                        exit_action=exit_signal.action,
                        final_action=final.action,
                        reason=final.reason,
                    )
                )
                signals.append(final)
                continue

            entry_signal = self.gamma_strategy.evaluate(snapshot) if strategy == "gamma" else self.scalping_strategy.evaluate(snapshot)
            entry_eval = self.exit_service.evaluate_entry(entry_signal)
            final = self._normalize_no_position(entry_eval)

            traces.append(
                DecisionTrace(
                    strategy=strategy,
                    market_status=market_status,
                    quote_freshness=freshness_reason,
                    active_position=False,
                    entry_action=entry_signal.action,
                    exit_action="SKIPPED",
                    final_action=final.action,
                    reason=final.reason,
                )
            )
            signals.append(final)

        return signals, traces
