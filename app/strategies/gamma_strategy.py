"""Gamma setup alert strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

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

    def evaluate(self, snapshot: MarketSnapshot) -> Signal:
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
                "checklist": checklist,
                "ce_ltp": round(ce_ltp, 2),
                "pe_ltp": round(pe_ltp, 2),
                "ce_oi": ce_oi,
                "pe_oi": pe_oi,
                "trap_analysis": asdict(trap_analysis),
            },
        )

        log_trap_decision("gamma", action_before, trap_analysis, signal.action, signal.confidence)
        return signal
