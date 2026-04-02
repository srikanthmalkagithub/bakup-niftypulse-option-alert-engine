"""Gamma setup alert strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.config import GammaConfig, TrapFilterConfig
from app.logger import log_trap_decision
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.trap_filter_service import TrapFilterService
from app.utils.helpers import get_price_change_direction, parse_option_details, vwap_proxy


@dataclass
class GammaStrategy:
    config: GammaConfig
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
        metadata.update(routing_context.get("strategy_trigger_metadata", {}).get("gamma", {}))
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

        if route.manage_only or not route.allow_gamma:
            reason = route.entry_block_reason or route.reason or "Gamma entry blocked by router"
            return Signal(
                strategy_name="gamma",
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
            reason = str(merged.metadata.get("trigger_reason") or "Trigger alignment blocked gamma entry")
            action = "NO TRADE" if preferred_action == "NO TRADE" else "WAIT"
            return Signal(
                strategy_name="gamma",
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

    def evaluate(
        self,
        snapshot: MarketSnapshot,
        routing_context: dict[str, Any] | None = None,
        enforce_routing: bool = True,
    ) -> Signal:
        """Evaluate gamma-style checklist and return a structured entry signal."""
        spot = snapshot.spot.last_price
        ohlc = snapshot.spot.ohlc
        spot_open = ohlc.open

        spot_direction = get_price_change_direction(spot, spot_open)
        vwap_state = vwap_proxy(spot, ohlc.high, ohlc.low)

        ce_ltp = snapshot.call.last_price
        pe_ltp = snapshot.put.last_price
        ce_oi = snapshot.call.oi
        pe_oi = snapshot.put.oi

        session_range = max(ohlc.high - ohlc.low, 1e-6)
        near_level = abs(spot - ohlc.close) <= (session_range * 0.60)
        breakout = spot_direction in {"UP", "DOWN"}
        strong_candle = abs(ohlc.close - ohlc.open) >= (session_range * 0.30)
        volume = (ce_oi + pe_oi) > 0

        premium_ok_ce = self.config.premium_min <= ce_ltp <= self.config.premium_max
        premium_ok_pe = self.config.premium_min <= pe_ltp <= self.config.premium_max

        if spot_direction == "UP":
            oi_unwinding = ce_oi > 0
            direction = "CE"
            candidate_symbol = snapshot.call.symbol
            candidate_ltp = ce_ltp
            candidate_oi = ce_oi
            premium_ok = premium_ok_ce
            expiry_date = snapshot.call.expiry.isoformat() if snapshot.call.expiry else None
        elif spot_direction == "DOWN":
            oi_unwinding = pe_oi > 0
            direction = "PE"
            candidate_symbol = snapshot.put.symbol
            candidate_ltp = pe_ltp
            candidate_oi = pe_oi
            premium_ok = premium_ok_pe
            expiry_date = snapshot.put.expiry.isoformat() if snapshot.put.expiry else None
        else:
            oi_unwinding = False
            direction = "NONE"
            candidate_symbol = "-"
            candidate_ltp = 0.0
            candidate_oi = 0
            premium_ok = False
            expiry_date = None

        trap_analysis = self.trap_filter_service.analyze_trap_risk(
            snapshot=snapshot,
            config=self.trap_config,
            direction=spot_direction,
            candidate_premium=candidate_ltp,
            candidate_oi=candidate_oi,
        )

        vwap_confirm = (
            (spot_direction == "UP" and vwap_state == "ABOVE")
            or (spot_direction == "DOWN" and vwap_state == "BELOW")
        )

        no_trap = trap_analysis.trap_risk_score < self.trap_config.wait_threshold
        checklist = {
            "near_level": near_level,
            "breakout": breakout,
            "strong_candle": strong_candle,
            "volume": volume,
            "oi_unwinding": oi_unwinding,
            "vwap_confirm": vwap_confirm,
            "premium_ok": premium_ok,
            "no_trap": no_trap,
        }

        score = sum(1 for passed in checklist.values() if passed)
        action_before = "BUY" if checklist["oi_unwinding"] and score >= self.config.buy_min_score else (
            "WAIT" if score >= self.config.wait_min_score else "NO TRADE"
        )

        if trap_analysis.block_entry:
            action = "NO TRADE"
            confidence = 0.10
            reason = f"TRAP DETECTED: {trap_analysis.trap_type} - {trap_analysis.trap_reason}"
        elif trap_analysis.downgrade_to_wait and action_before == "BUY":
            action = "WAIT"
            confidence = max(0.30, (score / 8) - trap_analysis.confidence_penalty)
            reason = f"TRAP RISK: {trap_analysis.trap_type} - {trap_analysis.trap_reason}"
        elif checklist["oi_unwinding"] and checklist["no_trap"] and score >= self.config.buy_min_score:
            action = "BUY"
            confidence = min(1.0, (score / 8) - trap_analysis.confidence_penalty)
            reason = f"BUY based on gamma checklist score {score}/8"
        elif score >= self.config.wait_min_score:
            action = "WAIT"
            confidence = max(0.20, 0.5 - (trap_analysis.confidence_penalty * 0.5))
            reason = f"WAIT based on gamma checklist score {score}/8"
        else:
            action = "NO TRADE"
            confidence = 0.2
            reason = f"NO TRADE based on gamma checklist score {score}/8"

        strike, option_type = parse_option_details(candidate_symbol)

        if action == "BUY":
            entry = round(candidate_ltp, 2)
            stop_loss = round(entry * (1 - self.config.stoploss_pct), 2)
            target_1 = round(entry * (1 + self.config.target_1_pct), 2)
            target_2 = round(entry * (1 + self.config.target_2_pct), 2)
        else:
            entry = stop_loss = target_1 = target_2 = None

        reward_to_risk = self.config.target_1_pct / max(self.config.stoploss_pct, 1e-6)
        signal = Signal(
            strategy_name="gamma",
            symbol=candidate_symbol,
            index_name=snapshot.index_name,
            strike=strike,
            option_type=option_type if direction != "NONE" else None,
            entry_price=entry,
            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            action=action,
            reason=reason,
            metadata={
                "decision": action,
                "score": score,
                "spot": round(spot, 2),
                "spot_direction": spot_direction,
                "entry_spot": round(spot, 2),
                "vwap_proxy": vwap_state,
                "direction": direction,
                "expiry_date": expiry_date,
                "ce_expiry_date": snapshot.call.expiry.isoformat() if snapshot.call.expiry else None,
                "pe_expiry_date": snapshot.put.expiry.isoformat() if snapshot.put.expiry else None,
                "reward_to_risk": round(reward_to_risk, 2),
                "max_premium_chase_pct": self.config.max_premium_chase_pct,
                "checklist": checklist,
                "ce_ltp": round(ce_ltp, 2),
                "pe_ltp": round(pe_ltp, 2),
                "ce_oi": ce_oi,
                "pe_oi": pe_oi,
                "trap_analysis": asdict(trap_analysis),
            },
        )

        log_trap_decision("gamma", action_before, trap_analysis, signal.action, signal.confidence)
        return self._apply_routing_gate(snapshot, signal, routing_context, enforce_routing)
