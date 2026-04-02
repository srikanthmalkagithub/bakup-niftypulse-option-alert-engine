"""Centralized route selection based on time window, regime, breakout, and risk gating."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from app.config import BreakoutConfig, RiskConfig, RoutingConfig, TimeWindowConfig
from app.models.signal import Signal
from app.models.trap_analysis import TrapAnalysis
from app.services.breakout_service import BreakoutResult
from app.services.market_regime_service import MarketRegimeResult


@dataclass(frozen=True)
class StrategyRouteDecision:
    route: str
    time_window_state: str
    priority_strategy: str
    entry_allowed: bool
    allow_scalp: bool
    allow_gamma: bool
    manage_only: bool
    trap_state: str
    entry_block_reason: str | None
    reason: str
    metadata: dict[str, Any]


@dataclass
class StrategyRouter:
    time_windows: TimeWindowConfig
    breakout_config: BreakoutConfig
    risk_config: RiskConfig
    routing_config: RoutingConfig
    _current_day: date | None = None
    _entry_counts: dict[str, int] = field(default_factory=lambda: {"scalp": 0, "gamma": 0})
    _daily_loss_pct: float = 0.0
    _consecutive_failed_breakouts: int = 0
    _last_stop_by_strategy: dict[str, datetime] = field(default_factory=dict)
    _last_direction_exit: dict[str, tuple[datetime, str]] = field(default_factory=dict)

    def _reset_if_new_day(self, cycle_time: datetime) -> None:
        if self._current_day != cycle_time.date():
            self._current_day = cycle_time.date()
            self._entry_counts = {"scalp": 0, "gamma": 0}
            self._daily_loss_pct = 0.0
            self._consecutive_failed_breakouts = 0
            self._last_stop_by_strategy = {}
            self._last_direction_exit = {}

    def classify_time_window(self, cycle_time: datetime) -> str:
        hhmm = cycle_time.strftime("%H:%M")
        if hhmm < self.time_windows.morning_open_start:
            return "PRE_OPEN"
        if hhmm < self.time_windows.morning_open_end:
            return "OPENING_MOMENTUM"
        if hhmm < self.time_windows.mid_morning_end:
            return "MID_MORNING_TREND"
        if hhmm < self.time_windows.lunch_block_end:
            return "LUNCH_BLOCK"
        if hhmm < self.time_windows.entry_cutoff_time:
            return "LATE_DAY_GAMMA"
        return "ENTRY_CUTOFF"

    def decide(
        self,
        cycle_time: datetime,
        regime: MarketRegimeResult,
        breakout: BreakoutResult,
        trap_analysis: TrapAnalysis,
        recent_exits: dict[str, dict],
        has_active_positions: bool,
    ) -> StrategyRouteDecision:
        self._reset_if_new_day(cycle_time)
        time_window_state = self.classify_time_window(cycle_time)
        manage_only = time_window_state == "ENTRY_CUTOFF"
        trap_state = "BLOCKED" if trap_analysis.block_entry else ("CAUTION" if trap_analysis.downgrade_to_wait else "CLEAR")

        risk_block = self._risk_block_reason(cycle_time, regime.direction, recent_exits)
        if manage_only:
            return self._decision(
                route="MANAGE_ONLY",
                time_window_state=time_window_state,
                priority_strategy=self.routing_config.late_day_priority_strategy,
                allow_scalp=False,
                allow_gamma=False,
                manage_only=True,
                trap_state=trap_state,
                entry_block_reason="Entry cutoff reached; manage exits only",
                reason="No new entries after configured cutoff time",
                regime=regime,
                breakout=breakout,
            )

        if risk_block:
            return self._decision(
                route="ENABLE_NEITHER",
                time_window_state=time_window_state,
                priority_strategy=self._priority_for_window(time_window_state),
                allow_scalp=False,
                allow_gamma=False,
                manage_only=False,
                trap_state=trap_state,
                entry_block_reason=risk_block,
                reason=risk_block,
                regime=regime,
                breakout=breakout,
            )

        if trap_analysis.block_entry:
            return self._decision(
                route="ENABLE_NEITHER",
                time_window_state=time_window_state,
                priority_strategy=self._priority_for_window(time_window_state),
                allow_scalp=False,
                allow_gamma=False,
                manage_only=False,
                trap_state=trap_state,
                entry_block_reason="Trap filter veto active",
                reason="Trap filter veto blocked new entries",
                regime=regime,
                breakout=breakout,
            )

        allow_scalp = False
        allow_gamma = False
        entry_block_reason: str | None = None

        if time_window_state == "LUNCH_BLOCK":
            if breakout.state == "FALSE_BREAKOUT_RISK":
                entry_block_reason = "Lunch block active and breakout flagged as false-breakout risk"
            elif breakout.is_override and self.breakout_config.allow_during_lunch:
                allow_gamma = regime.regime in {"EXPANSION_UP", "EXPANSION_DOWN"} or breakout.direction in {"UP", "DOWN"}
                allow_scalp = regime.regime in {"BREAKOUT_SETUP", "BREAKDOWN_SETUP", "TREND_UP", "TREND_DOWN"}
            elif breakout.is_early and self.breakout_config.allow_during_lunch:
                allow_scalp = True
                entry_block_reason = "Lunch block active; only early breakout scalp is permitted"
            else:
                entry_block_reason = "Lunch block active; no valid breakout override"
        elif regime.regime in {"RANGE_BOUND", "CHOPPY_HIGH_NOISE", "LOW_QUALITY"}:
            entry_block_reason = f"{regime.regime} regime does not support fresh entries"
        elif time_window_state in {"OPENING_MOMENTUM", "MID_MORNING_TREND"}:
            if regime.regime in {"TREND_UP", "TREND_DOWN", "BREAKOUT_SETUP", "BREAKDOWN_SETUP"}:
                allow_scalp = True
            if (
                regime.regime in {"EXPANSION_UP", "EXPANSION_DOWN"}
                and (self.routing_config.allow_gamma_in_opening_window or breakout.is_override)
            ):
                allow_gamma = True
        elif time_window_state == "LATE_DAY_GAMMA":
            if regime.regime in {"EXPANSION_UP", "EXPANSION_DOWN"}:
                allow_gamma = True
                allow_scalp = self.routing_config.allow_scalp_in_late_day and breakout.state != "FALSE_BREAKOUT_RISK"
            elif breakout.is_override:
                allow_gamma = True
            elif breakout.is_early and breakout.confidence >= 0.75:
                allow_gamma = True
            elif regime.regime in {"TREND_UP", "TREND_DOWN"} and self.routing_config.allow_scalp_in_late_day:
                allow_scalp = True
        else:
            if breakout.is_override and self.breakout_config.allow_outside_time_window:
                allow_gamma = regime.regime in {"EXPANSION_UP", "EXPANSION_DOWN"}
                allow_scalp = not allow_gamma
            else:
                entry_block_reason = "Outside configured entry windows"

        if breakout.state == "FALSE_BREAKOUT_RISK":
            allow_scalp = False
            allow_gamma = False
            entry_block_reason = "False breakout risk due to rejection or trap signal"

        route = "ENABLE_NEITHER"
        if allow_scalp and allow_gamma:
            route = "ENABLE_BOTH"
        elif allow_scalp:
            route = "ENABLE_SCALP_ONLY"
        elif allow_gamma:
            route = "ENABLE_GAMMA_ONLY"
        elif not entry_block_reason:
            entry_block_reason = "Regime and time window did not align for entry"

        priority_strategy = self._priority_for_window(time_window_state)
        if route == "ENABLE_BOTH":
            if time_window_state in {"LATE_DAY_GAMMA", "LUNCH_BLOCK"} and regime.regime in {"EXPANSION_UP", "EXPANSION_DOWN"}:
                priority_strategy = self.routing_config.late_day_priority_strategy
            elif regime.regime in {"TREND_UP", "TREND_DOWN"}:
                priority_strategy = self.routing_config.morning_priority_strategy

        if route == "ENABLE_SCALP_ONLY":
            reason = "Morning trend regime confirmed; scalp continuation allowed"
        elif route == "ENABLE_GAMMA_ONLY":
            reason = "Late-day expansion regime active; gamma prioritized over scalp"
        elif route == "ENABLE_BOTH":
            reason = "Breakout and regime support both strategies; priority applied to reduce overlap"
        else:
            reason = entry_block_reason or "No eligible route"

        return self._decision(
            route=route,
            time_window_state=time_window_state,
            priority_strategy=priority_strategy,
            allow_scalp=allow_scalp,
            allow_gamma=allow_gamma,
            manage_only=False,
            trap_state=trap_state,
            entry_block_reason=entry_block_reason,
            reason=reason,
            regime=regime,
            breakout=breakout,
        )

    def register_signal(self, signal: Signal) -> None:
        timestamp = signal.timestamp
        self._reset_if_new_day(timestamp)

        if signal.action == "BUY":
            self._entry_counts[signal.strategy_name] = self._entry_counts.get(signal.strategy_name, 0) + 1
            return

        if signal.action != "SELL":
            return

        pnl_pct = float(signal.metadata.get("pnl_pct") or signal.unrealized_pnl or 0.0)
        if pnl_pct < 0:
            self._daily_loss_pct += abs(pnl_pct)
            if "stop" in (signal.exit_reason or signal.reason).lower():
                self._last_stop_by_strategy[signal.strategy_name] = timestamp

        direction = str(signal.metadata.get("direction") or signal.metadata.get("trade_side") or "")
        if direction:
            self._last_direction_exit[signal.strategy_name] = (timestamp, direction)

        breakout_state = str(signal.metadata.get("breakout_state") or "")
        if breakout_state.startswith("BREAKOUT_") and pnl_pct < 0:
            self._consecutive_failed_breakouts += 1
        elif signal.action == "SELL" and pnl_pct >= 0:
            self._consecutive_failed_breakouts = 0

    def _risk_block_reason(
        self,
        cycle_time: datetime,
        direction: str,
        recent_exits: dict[str, dict],
    ) -> str | None:
        if self._daily_loss_pct >= self.risk_config.max_daily_loss_pct:
            return f"Daily loss limit reached ({self._daily_loss_pct:.2f}%)"

        if self._consecutive_failed_breakouts >= self.risk_config.max_consecutive_failed_breakouts:
            return "Consecutive failed breakouts limit reached"

        for strategy, limit in {
            "scalp": self.risk_config.max_scalp_entries_per_day,
            "gamma": self.risk_config.max_gamma_entries_per_day,
        }.items():
            if self._entry_counts.get(strategy, 0) >= limit:
                return f"{strategy} daily entry limit reached"

        for strategy, info in recent_exits.items():
            timestamp = info.get("timestamp")
            if not isinstance(timestamp, datetime):
                continue
            pnl_pct = float(info.get("pnl_pct") or 0.0)
            if pnl_pct < 0 and "stop" in str(info.get("reason") or "").lower():
                if cycle_time - timestamp < timedelta(minutes=self.risk_config.post_stop_cooldown_minutes):
                    return f"Post-stop cooldown active for {strategy}"

            exit_direction = str(info.get("direction") or "")
            if direction in {"UP", "DOWN"} and exit_direction:
                normalized = "CE" if direction == "UP" else "PE"
                if (
                    exit_direction == normalized
                    and cycle_time - timestamp < timedelta(minutes=self.risk_config.same_direction_reentry_cooldown_minutes)
                ):
                    return "Same-direction re-entry cooldown active"

        return None

    def _priority_for_window(self, time_window_state: str) -> str:
        if time_window_state in {"OPENING_MOMENTUM", "MID_MORNING_TREND"}:
            return self.routing_config.morning_priority_strategy
        return self.routing_config.late_day_priority_strategy

    def _decision(
        self,
        route: str,
        time_window_state: str,
        priority_strategy: str,
        allow_scalp: bool,
        allow_gamma: bool,
        manage_only: bool,
        trap_state: str,
        entry_block_reason: str | None,
        reason: str,
        regime: MarketRegimeResult,
        breakout: BreakoutResult,
    ) -> StrategyRouteDecision:
        metadata = {
            "time_window_state": time_window_state,
            "market_regime": regime.regime,
            "regime_confidence": regime.confidence,
            "breakout_state": breakout.state,
            "breakout_confidence": breakout.confidence,
            "strategy_route": route,
            "trap_state": trap_state,
            "entry_allowed": allow_scalp or allow_gamma,
            "entry_block_reason": entry_block_reason,
            "priority_strategy": priority_strategy,
            "router_decision": route,
            "router_reason": reason,
            "spot_move_pct": regime.metrics.get("spot_move_pct"),
            "premium_expansion_pct": breakout.metrics.get("premium_expansion_pct", regime.metrics.get("premium_expansion_pct")),
            "volume_multiplier": breakout.metrics.get("volume_multiplier", regime.metrics.get("volume_multiplier")),
            "vwap_state": regime.metrics.get("vwap_state"),
            "regime_component_scores": regime.component_scores,
            "regime_reasons": regime.reasons,
            "breakout_reasons": breakout.reasons,
        }
        return StrategyRouteDecision(
            route=route,
            time_window_state=time_window_state,
            priority_strategy=priority_strategy,
            entry_allowed=allow_scalp or allow_gamma,
            allow_scalp=allow_scalp,
            allow_gamma=allow_gamma,
            manage_only=manage_only,
            trap_state=trap_state,
            entry_block_reason=entry_block_reason,
            reason=reason,
            metadata=metadata,
        )
