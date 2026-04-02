"""Scalping setup alert strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.config import ScalpingConfig, TrapFilterConfig
from app.logger import log_trap_decision
from app.models.market_data import MarketSnapshot, OptionQuote
from app.models.signal import Signal
from app.services.trap_filter_service import TrapFilterService
from app.utils.helpers import parse_option_details, vwap_proxy


@dataclass(frozen=True)
class ScalpCandidate:
    symbol: str
    option_type: str
    trade_side: str
    direction: str
    premium: float
    oi: int
    expiry_date: str | None
    score: int
    score_components: dict[str, bool]
    raw_bias: bool
    aligned_bias: bool
    option_momentum: bool


@dataclass
class ScalpingStrategy:
    config: ScalpingConfig
    trap_config: TrapFilterConfig = field(default_factory=TrapFilterConfig)
    trap_filter_service: TrapFilterService = field(default_factory=TrapFilterService)

    @staticmethod
    def _with_router_metadata(signal: Signal, routing_context: dict[str, Any] | None) -> Signal:
        if not routing_context:
            return signal

        metadata = dict(signal.metadata)
        metadata.update(routing_context.get("routing_metadata", {}))
        metadata.update(routing_context.get("regime_metadata", {}))
        metadata.update(routing_context.get("breakout_metadata", {}))
        metadata.update(routing_context.get("combined_trap_metadata", {}))
        metadata.update(routing_context.get("strategy_trigger_metadata", {}).get("scalp", {}))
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
            metadata=metadata,
        )

    def _apply_routing_gate(
        self,
        snapshot: MarketSnapshot,
        signal: Signal,
        routing_context: dict[str, Any] | None,
        enforce_routing: bool,
    ) -> Signal:
        merged = self._with_router_metadata(signal, routing_context)
        if not enforce_routing or not routing_context:
            return merged

        route = routing_context.get("route_decision")
        if route is None:
            return merged

        if route.manage_only or not route.allow_scalp:
            reason = route.entry_block_reason or route.reason or "Scalp entry blocked by router"
            return Signal(
                strategy_name="scalp",
                symbol="-",
                index_name=snapshot.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=max(0.2, merged.confidence - 0.15),
                action="WAIT",
                reason=reason,
                metadata={**merged.metadata, "decision": "WAIT", "entry_allowed": False, "entry_block_reason": reason},
            )

        if not bool(merged.metadata.get("alignment_ok")):
            preferred_action = str(merged.metadata.get("alignment_preferred_action") or "WAIT")
            reason = str(merged.metadata.get("trigger_reason") or "Trigger alignment blocked scalp entry")
            action = "NO TRADE" if preferred_action == "NO TRADE" else "WAIT"
            return Signal(
                strategy_name="scalp",
                symbol="-",
                index_name=snapshot.index_name,
                strike=None,
                option_type=None,
                entry_price=None,
                stop_loss=None,
                target_1=None,
                target_2=None,
                confidence=max(0.2, min(merged.confidence, float(merged.metadata.get("trigger_confidence") or merged.confidence))),
                action=action,
                reason=reason,
                metadata={
                    **merged.metadata,
                    "decision": action,
                    "entry_allowed": False,
                    "entry_block_reason": reason,
                },
            )
        return merged

    def _score_candidate(
        self,
        option: OptionQuote,
        trade_side: str,
        direction: str,
        spot: float,
        open_price: float,
        vwap_state: str,
    ) -> ScalpCandidate:
        bullish = direction == "UP"
        raw_bias = spot > open_price if bullish else spot < open_price
        aligned_bias = raw_bias and (
            (bullish and vwap_state == "ABOVE") or ((not bullish) and vwap_state == "BELOW")
        )
        premium_in_range = self.config.premium_min <= option.last_price <= self.config.premium_max
        spot_move_pct = abs((spot - open_price) / max(open_price, 1e-6))
        impulse_ok = spot_move_pct >= self.config.min_spot_move_pct
        oi_ok = option.oi > 0
        option_momentum = (
            option.last_price >= option.ohlc.open if bullish else option.last_price <= option.ohlc.open
        )

        components = {
            "open_bias": raw_bias,
            "vwap_alignment": aligned_bias,
            "premium_in_range": premium_in_range,
            "spot_impulse": impulse_ok,
            "oi_valid": oi_ok,
            "option_momentum": option_momentum,
        }

        return ScalpCandidate(
            symbol=option.symbol,
            option_type=trade_side,
            trade_side=trade_side,
            direction=direction,
            premium=round(option.last_price, 2),
            oi=option.oi,
            expiry_date=option.expiry.isoformat() if option.expiry else None,
            score=sum(1 for passed in components.values() if passed),
            score_components=components,
            raw_bias=raw_bias,
            aligned_bias=aligned_bias,
            option_momentum=option_momentum,
        )

    def _base_metadata(
        self,
        snapshot: MarketSnapshot,
        state: str,
        ce_candidate: ScalpCandidate,
        pe_candidate: ScalpCandidate,
        trap_analysis: dict,
        active_bias: str,
        selected: ScalpCandidate | None = None,
    ) -> dict:
        spot = snapshot.spot.last_price
        ohlc = snapshot.spot.ohlc
        reward_to_risk = self.config.target_pct / max(self.config.stoploss_pct, 1e-6)
        return {
            "decision": "NO TRADE",
            "trade_side": selected.trade_side if selected else "NONE",
            "spot": round(spot, 2),
            "entry_spot": round(spot, 2),
            "open": ohlc.open,
            "high": ohlc.high,
            "low": ohlc.low,
            "vwap_proxy": state,
            "active_bias": active_bias,
            "spot_move_pct": round((spot - ohlc.open) / max(ohlc.open, 1e-6), 4),
            "entry_score": selected.score if selected else 0,
            "entry_threshold": self.config.min_entry_score,
            "wait_threshold": self.config.wait_entry_score,
            "ce_score": ce_candidate.score,
            "pe_score": pe_candidate.score,
            "ce_score_components": ce_candidate.score_components,
            "pe_score_components": pe_candidate.score_components,
            "ce_symbol": snapshot.call.symbol,
            "pe_symbol": snapshot.put.symbol,
            "ce_ltp": round(snapshot.call.last_price, 2),
            "pe_ltp": round(snapshot.put.last_price, 2),
            "ce_oi": snapshot.call.oi,
            "pe_oi": snapshot.put.oi,
            "expiry_date": selected.expiry_date if selected else None,
            "ce_expiry_date": snapshot.call.expiry.isoformat() if snapshot.call.expiry else None,
            "pe_expiry_date": snapshot.put.expiry.isoformat() if snapshot.put.expiry else None,
            "reward_to_risk": round(reward_to_risk, 2),
            "block_if_too_extended": self.config.block_if_too_extended,
            "max_premium_chase_pct": self.config.max_premium_chase_pct,
            "trap_analysis": trap_analysis,
        }

    def _build_buy_signal(
        self,
        snapshot: MarketSnapshot,
        candidate: ScalpCandidate,
        confidence: float,
        reason: str,
        metadata: dict,
    ) -> Signal:
        strike, option_type = parse_option_details(candidate.symbol)
        entry = round(candidate.premium, 2)
        stop_loss = round(entry * (1 - self.config.stoploss_pct), 2)
        target_1 = round(entry * (1 + self.config.target_pct), 2)
        target_2 = round(entry * (1 + (self.config.target_pct * self.config.target2_multiplier)), 2)
        metadata["decision"] = "BUY"
        return Signal(
            strategy_name="scalp",
            symbol=candidate.symbol,
            index_name=snapshot.index_name,
            strike=strike,
            option_type=option_type,
            entry_price=entry,
            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            action="BUY",
            reason=reason,
            metadata=metadata,
        )

    def _build_wait_signal(
        self,
        snapshot: MarketSnapshot,
        reason: str,
        confidence: float,
        metadata: dict,
    ) -> Signal:
        metadata["decision"] = "WAIT"
        return Signal(
            strategy_name="scalp",
            symbol="-",
            index_name=snapshot.index_name,
            strike=None,
            option_type=None,
            entry_price=None,
            stop_loss=None,
            target_1=None,
            target_2=None,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            action="WAIT",
            reason=reason,
            metadata=metadata,
        )

    def _build_no_trade_signal(
        self,
        snapshot: MarketSnapshot,
        reason: str,
        confidence: float,
        metadata: dict,
    ) -> Signal:
        metadata["decision"] = "NO TRADE"
        return Signal(
            strategy_name="scalp",
            symbol="-",
            index_name=snapshot.index_name,
            strike=None,
            option_type=None,
            entry_price=None,
            stop_loss=None,
            target_1=None,
            target_2=None,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            action="NO TRADE",
            reason=reason,
            metadata=metadata,
        )

    def evaluate(
        self,
        snapshot: MarketSnapshot,
        routing_context: dict[str, Any] | None = None,
        enforce_routing: bool = True,
    ) -> Signal:
        """Evaluate scalping conditions and produce structured entry signal output."""
        spot = snapshot.spot.last_price
        ohlc = snapshot.spot.ohlc
        state = vwap_proxy(spot, ohlc.high, ohlc.low)

        ce_candidate = self._score_candidate(snapshot.call, "CE", "UP", spot, ohlc.open, state)
        pe_candidate = self._score_candidate(snapshot.put, "PE", "DOWN", spot, ohlc.open, state)

        if ce_candidate.raw_bias and not pe_candidate.raw_bias:
            active_bias = "UP"
            selected = ce_candidate
        elif pe_candidate.raw_bias and not ce_candidate.raw_bias:
            active_bias = "DOWN"
            selected = pe_candidate
        else:
            active_bias = "FLAT"
            selected = ce_candidate if ce_candidate.score >= pe_candidate.score else pe_candidate

        trap_analysis = self.trap_filter_service.analyze_trap_risk(
            snapshot=snapshot,
            config=self.trap_config,
            direction=selected.direction if active_bias != "FLAT" else "FLAT",
            candidate_premium=selected.premium,
            candidate_oi=selected.oi,
        )

        metadata = self._base_metadata(
            snapshot=snapshot,
            state=state,
            ce_candidate=ce_candidate,
            pe_candidate=pe_candidate,
            trap_analysis=asdict(trap_analysis),
            active_bias=active_bias,
            selected=selected if active_bias != "FLAT" else None,
        )

        action_before = "NO TRADE"
        if active_bias == "FLAT":
            signal = self._build_no_trade_signal(
                snapshot,
                reason="Directional bias absent",
                confidence=0.2,
                metadata=metadata,
            )
            log_trap_decision("scalp", action_before, trap_analysis, signal.action, signal.confidence)
            return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)

        if trap_analysis.block_entry and selected.score >= self.config.min_entry_score:
            signal = self._build_no_trade_signal(
                snapshot,
                reason=f"TRAP DETECTED: {trap_analysis.trap_type} - {trap_analysis.trap_reason}",
                confidence=0.1,
                metadata=metadata,
            )
            log_trap_decision("scalp", "BUY", trap_analysis, signal.action, signal.confidence)
            return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)

        if selected.score >= self.config.min_entry_score and not trap_analysis.downgrade_to_wait:
            reason = (
                f"{selected.trade_side} setup score {selected.score}/6, "
                f"{'bullish' if selected.trade_side == 'CE' else 'bearish'} bias aligned, premium in range"
            )
            signal = self._build_buy_signal(
                snapshot,
                candidate=selected,
                confidence=max(0.0, 0.78 - trap_analysis.confidence_penalty),
                reason=reason,
                metadata=metadata,
            )
            log_trap_decision("scalp", "BUY", trap_analysis, signal.action, signal.confidence)
            return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)

        if trap_analysis.downgrade_to_wait and selected.score >= self.config.min_entry_score:
            reason = f"TRAP RISK: {trap_analysis.trap_type} - {trap_analysis.trap_reason}"
            signal = self._build_wait_signal(
                snapshot,
                reason=reason,
                confidence=max(0.3, 0.68 - trap_analysis.confidence_penalty),
                metadata=metadata,
            )
            log_trap_decision("scalp", "BUY", trap_analysis, signal.action, signal.confidence)
            return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)

        wait_reason = (
            f"{'Bullish' if active_bias == 'UP' else 'Bearish'} bias exists but "
            f"score {selected.score}/6 is below entry threshold {self.config.min_entry_score}"
        )
        signal = self._build_wait_signal(
            snapshot,
            reason=wait_reason,
            confidence=0.45 if selected.score >= self.config.wait_entry_score else 0.35,
            metadata=metadata,
        )
        log_trap_decision("scalp", action_before, trap_analysis, signal.action, signal.confidence)
        return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)
