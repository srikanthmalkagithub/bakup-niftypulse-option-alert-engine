"""Central decision engine enforcing one final action per strategy per cycle."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.config import AppConfig
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.breakout_service import BreakoutService
from app.services.execution_service import ExecutionService
from app.services.exit_service import ExitService
from app.services.market_regime_service import MarketRegimeService, SnapshotFeature
from app.services.regime_trigger_alignment_service import RegimeTriggerAlignmentService
from app.services.strategy_router import StrategyRouteDecision, StrategyRouter
from app.services.trap_filter_service import TrapFilterService
from app.services.trigger_service import TriggerService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy
from app.utils.helpers import vwap_proxy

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
    trap_filter_service: TrapFilterService = field(default_factory=TrapFilterService)
    regime_service: MarketRegimeService | None = None
    breakout_service: BreakoutService | None = None
    strategy_router: StrategyRouter | None = None
    trigger_service: TriggerService | None = None
    alignment_service: RegimeTriggerAlignmentService | None = None
    execution_service: ExecutionService | None = None
    _history: deque[SnapshotFeature] = field(default_factory=lambda: deque(maxlen=20))

    def __post_init__(self) -> None:
        if self.regime_service is None:
            self.regime_service = MarketRegimeService(self.config.regime)
        if self.breakout_service is None:
            self.breakout_service = BreakoutService(self.config.breakout)
        if self.strategy_router is None:
            self.strategy_router = StrategyRouter(
                time_windows=self.config.time_windows,
                breakout_config=self.config.breakout,
                risk_config=self.config.risk,
                routing_config=self.config.routing,
            )
        if self.trigger_service is None:
            self.trigger_service = TriggerService(self.config.trigger)
        if self.alignment_service is None:
            self.alignment_service = RegimeTriggerAlignmentService(self.config.trigger, self.config.alignment)
        if self.execution_service is None:
            self.execution_service = ExecutionService(self.config.execution, self.config.risk, self.config.alignment, self.config.time_windows)

    def _latest_quote_time(self, snapshot: MarketSnapshot) -> datetime | None:
        candidates = [snapshot.spot.quote_time, snapshot.call.quote_time, snapshot.put.quote_time]
        available = [t for t in candidates if t is not None]
        return max(available) if available else None

    def _cycle_timestamp(self, snapshot: MarketSnapshot) -> datetime:
        return self._latest_quote_time(snapshot) or datetime.now()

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
            metadata={"decision": "WAIT", "session_guard": True, "entry_allowed": False},
        )

    @staticmethod
    def _merge_metadata(signal: Signal, extra: dict[str, Any]) -> Signal:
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
            action=signal.action,
            current_price=signal.current_price,
            trailing_stop=signal.trailing_stop,
            exit_reason=signal.exit_reason,
            partial_exit_percent=signal.partial_exit_percent,
            unrealized_pnl=signal.unrealized_pnl,
            timestamp=signal.timestamp,
            reason=signal.reason,
            metadata={**signal.metadata, **extra},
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

    def _feature_from_snapshot(self, snapshot: MarketSnapshot) -> SnapshotFeature:
        ohlc = snapshot.spot.ohlc
        session_range = max(ohlc.high - ohlc.low, 1e-6)
        body_ratio = abs(ohlc.close - ohlc.open) / session_range
        present_fields = [
            snapshot.spot.quote_time is not None,
            snapshot.call.quote_time is not None,
            snapshot.put.quote_time is not None,
            snapshot.call.oi > 0 or snapshot.put.oi > 0,
        ]
        completeness = sum(1 for item in present_fields if item) / len(present_fields)
        return SnapshotFeature(
            timestamp_label=self._cycle_timestamp(snapshot).isoformat(),
            spot_price=snapshot.spot.last_price,
            spot_open=ohlc.open,
            spot_high=ohlc.high,
            spot_low=ohlc.low,
            spot_close=ohlc.close,
            call_price=snapshot.call.last_price,
            put_price=snapshot.put.last_price,
            call_oi=snapshot.call.oi,
            put_oi=snapshot.put.oi,
            quote_completeness=round(completeness, 3),
            vwap_state=vwap_proxy(snapshot.spot.last_price, ohlc.high, ohlc.low),
            wickiness=round(1.0 - body_ratio, 3),
        )

    def _shared_context(self, snapshot: MarketSnapshot) -> tuple[dict[str, Any], StrategyRouteDecision]:
        feature = self._feature_from_snapshot(snapshot)
        cycle_time = self._cycle_timestamp(snapshot)
        direction = "UP" if snapshot.spot.last_price > snapshot.spot.ohlc.open else (
            "DOWN" if snapshot.spot.last_price < snapshot.spot.ohlc.open else "FLAT"
        )
        candidate_premium = snapshot.call.last_price if direction != "DOWN" else snapshot.put.last_price
        candidate_oi = snapshot.call.oi if direction != "DOWN" else snapshot.put.oi
        combined_trap = self.trap_filter_service.analyze_trap_risk(
            snapshot=snapshot,
            config=self.config.trap_filter,
            direction=direction,
            candidate_premium=candidate_premium,
            candidate_oi=candidate_oi,
        )
        history = list(self._history)
        regime = self.regime_service.classify(feature, history, combined_trap)
        breakout = self.breakout_service.evaluate(feature, history, combined_trap)
        route = self.strategy_router.decide(
            cycle_time=cycle_time,
            regime=regime,
            breakout=breakout,
            trap_analysis=combined_trap,
            recent_exits=self.exit_service.recent_exits,
            has_active_positions=bool(self.exit_service.positions),
        )
        scalp_trigger = self.trigger_service.evaluate_scalp(
            snapshot=snapshot,
            feature=feature,
            history=history,
            regime=regime,
            breakout=breakout,
            route=route,
            trap_analysis=combined_trap,
            config=self.config.scalping,
        )
        gamma_trigger = self.trigger_service.evaluate_gamma(
            snapshot=snapshot,
            feature=feature,
            history=history,
            regime=regime,
            breakout=breakout,
            route=route,
            trap_analysis=combined_trap,
            config=self.config.gamma,
        )
        scalp_alignment = self.alignment_service.evaluate("scalp", regime, route, scalp_trigger)
        gamma_alignment = self.alignment_service.evaluate("gamma", regime, route, gamma_trigger)
        self._history.append(feature)

        context = {
            "cycle_time": cycle_time,
            "feature": feature,
            "history": history,
            "market_regime": regime,
            "breakout": breakout,
            "route_decision": route,
            "routing_metadata": route.metadata,
            "regime_metadata": {
                "market_regime": regime.regime,
                "regime_confidence": regime.confidence,
                "regime_component_scores": regime.component_scores,
                "regime_metrics": regime.metrics,
                "regime_reasons": regime.reasons,
            },
            "breakout_metadata": {
                "breakout_state": breakout.state,
                "breakout_confidence": breakout.confidence,
                "breakout_score": breakout.score,
                "breakout_persistence_count": breakout.persistence_count,
                "breakout_metrics": breakout.metrics,
                "breakout_reasons": breakout.reasons,
            },
            "combined_trap_metadata": {
                "combined_trap_analysis": asdict(combined_trap),
            },
            "strategy_trigger_metadata": {
                "scalp": {
                    "trigger_type": scalp_trigger.trigger_type,
                    "trigger_confidence": scalp_trigger.trigger_confidence,
                    "trigger_stage": scalp_trigger.trigger_stage,
                    "trigger_component_scores": scalp_trigger.component_scores,
                    "trigger_persistence_confirmed": scalp_trigger.persistence_confirmed,
                    "trigger_early_stage": scalp_trigger.early_stage,
                    "trigger_reasons": scalp_trigger.reasons,
                    "trigger_vetoes": scalp_trigger.vetoes,
                    "trigger_metrics": scalp_trigger.metrics,
                    "trigger_reason": scalp_alignment.reason,
                    "alignment_ok": scalp_alignment.alignment_ok,
                    "alignment_score": scalp_alignment.alignment_score,
                    "alignment_vetoes": scalp_alignment.vetoes,
                    "alignment_preferred_action": scalp_alignment.preferred_action,
                },
                "gamma": {
                    "trigger_type": gamma_trigger.trigger_type,
                    "trigger_confidence": gamma_trigger.trigger_confidence,
                    "trigger_stage": gamma_trigger.trigger_stage,
                    "trigger_component_scores": gamma_trigger.component_scores,
                    "trigger_persistence_confirmed": gamma_trigger.persistence_confirmed,
                    "trigger_early_stage": gamma_trigger.early_stage,
                    "trigger_reasons": gamma_trigger.reasons,
                    "trigger_vetoes": gamma_trigger.vetoes,
                    "trigger_metrics": gamma_trigger.metrics,
                    "trigger_reason": gamma_alignment.reason,
                    "alignment_ok": gamma_alignment.alignment_ok,
                    "alignment_score": gamma_alignment.alignment_score,
                    "alignment_vetoes": gamma_alignment.vetoes,
                    "alignment_preferred_action": gamma_alignment.preferred_action,
                },
            },
        }
        return context, route

    @staticmethod
    def _apply_priority(
        signals: list[Signal],
        traces: list[DecisionTrace],
        route: StrategyRouteDecision,
    ) -> tuple[list[Signal], list[DecisionTrace]]:
        if route.route != "ENABLE_BOTH":
            return signals, traces

        buys = [signal for signal in signals if signal.action == "BUY"]
        if len(buys) < 2:
            return signals, traces

        prioritized = route.priority_strategy
        updated_signals: list[Signal] = []
        for signal in signals:
            if signal.action == "BUY" and signal.strategy_name != prioritized:
                updated_signals.append(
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
                        confidence=max(0.2, signal.confidence - 0.2),
                        action="WAIT",
                        reason=f"Priority strategy {prioritized} selected for this breakout cycle",
                        metadata={
                            **signal.metadata,
                            "decision": "WAIT",
                            "entry_allowed": False,
                            "entry_block_reason": f"Priority strategy {prioritized} selected",
                        },
                    )
                )
            else:
                updated_signals.append(signal)

        updated_traces: list[DecisionTrace] = []
        for trace, signal in zip(traces, updated_signals):
            updated_traces.append(
                DecisionTrace(
                    strategy=trace.strategy,
                    market_status=trace.market_status,
                    quote_freshness=trace.quote_freshness,
                    active_position=trace.active_position,
                    entry_action=trace.entry_action,
                    exit_action=trace.exit_action,
                    final_action=signal.action,
                    reason=signal.reason,
                    sent=trace.sent,
                    suppressed_reason=trace.suppressed_reason,
                )
            )
        return updated_signals, updated_traces

    def _apply_entry_hygiene(self, signal: Signal) -> Signal:
        if signal.action != "BUY":
            return signal

        reward_to_risk = float(signal.metadata.get("reward_to_risk") or 0.0)
        if reward_to_risk < self.config.risk.min_reward_to_risk:
            return Signal(
                strategy_name=signal.strategy_name,
                symbol="-",
                index_name=signal.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=max(0.2, signal.confidence - 0.15),
                action="WAIT",
                reason=f"Reward/risk below minimum threshold {self.config.risk.min_reward_to_risk:.2f}",
                metadata={
                    **signal.metadata,
                    "decision": "WAIT",
                    "entry_allowed": False,
                    "entry_block_reason": "Reward/risk below minimum threshold",
                },
            )
        return signal

    def evaluate_cycle(self, snapshot: MarketSnapshot, mode: str, market_open: bool) -> tuple[list[Signal], list[DecisionTrace]]:
        strategies: list[str] = []
        if mode in {"gamma", "both"} and self.config.gamma.enabled:
            strategies.append("gamma")
        if mode in {"scalp", "both"} and self.config.scalping.enabled:
            strategies.append("scalp")

        traces: list[DecisionTrace] = []
        signals: list[Signal] = []

        fresh, freshness_reason = self._quote_freshness(snapshot)
        market_status = "OPEN" if market_open else "CLOSED"
        shared_context, route_decision = self._shared_context(snapshot)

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
                context = (
                    self.gamma_strategy.evaluate(snapshot, routing_context=shared_context, enforce_routing=False)
                    if strategy == "gamma"
                    else self.scalping_strategy.evaluate(snapshot, routing_context=shared_context, enforce_routing=False)
                )
                exit_signal = self.exit_service.evaluate_active(strategy, snapshot, context)
                managed = self.execution_service.annotate_manage(exit_signal)
                final = self._merge_metadata(self._normalize_active(managed), route_decision.metadata)
                if final.action == "SELL":
                    self.execution_service.register_exit(final, self._cycle_timestamp(snapshot))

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

            entry_signal = (
                self.gamma_strategy.evaluate(snapshot, routing_context=shared_context)
                if strategy == "gamma"
                else self.scalping_strategy.evaluate(snapshot, routing_context=shared_context)
            )
            entry_signal = self._apply_entry_hygiene(entry_signal)
            executed_entry = self.execution_service.process_entry(entry_signal, snapshot, self._cycle_timestamp(snapshot))
            entry_eval = self.exit_service.evaluate_entry(executed_entry)
            final = self._merge_metadata(self._normalize_no_position(entry_eval), route_decision.metadata)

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

        signals, traces = self._apply_priority(signals, traces, route_decision)
        for signal in signals:
            self.strategy_router.register_signal(signal)

        return signals, traces
