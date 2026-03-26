"""Scalping setup alert strategy."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.config import ScalpingConfig, TrapFilterConfig
from app.logger import log_trap_decision
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.services.trap_filter_service import TrapFilterService
from app.utils.helpers import parse_option_details, vwap_proxy


@dataclass
class ScalpingStrategy:
    config: ScalpingConfig
    trap_config: TrapFilterConfig = field(default_factory=TrapFilterConfig)
    trap_filter_service: TrapFilterService = field(default_factory=TrapFilterService)

    def evaluate(self, snapshot: MarketSnapshot) -> Signal:
        """Evaluate scalping conditions and produce structured entry signal output."""
        spot = snapshot.spot.last_price
        ohlc = snapshot.spot.ohlc

        state = vwap_proxy(spot, ohlc.high, ohlc.low)
        ce_ltp = snapshot.call.last_price
        pe_ltp = snapshot.put.last_price

        bullish_bias = spot > ohlc.open and state == "ABOVE"
        bearish_bias = spot < ohlc.open and state == "BELOW"

        ce_trade_ok = bullish_bias and self.config.premium_min <= ce_ltp <= self.config.premium_max
        pe_trade_ok = bearish_bias and self.config.premium_min <= pe_ltp <= self.config.premium_max

        if ce_trade_ok:
            symbol = snapshot.call.symbol
            premium = ce_ltp
            action = "BUY"
            confidence = 0.8
            trade_side = "CE"
            direction = "UP"
            candidate_oi = snapshot.call.oi
            expiry_date = snapshot.call.expiry.isoformat() if snapshot.call.expiry else None
        elif pe_trade_ok:
            symbol = snapshot.put.symbol
            premium = pe_ltp
            action = "BUY"
            confidence = 0.8
            trade_side = "PE"
            direction = "DOWN"
            candidate_oi = snapshot.put.oi
            expiry_date = snapshot.put.expiry.isoformat() if snapshot.put.expiry else None
        elif bullish_bias or bearish_bias:
            symbol = "-"
            premium = 0.0
            action = "WAIT"
            confidence = 0.4
            trade_side = "NONE"
            direction = "UP" if bullish_bias else "DOWN"
            candidate_oi = snapshot.call.oi if bullish_bias else snapshot.put.oi
            expiry_date = None
        else:
            symbol = "-"
            premium = 0.0
            action = "NO TRADE"
            confidence = 0.2
            trade_side = "NONE"
            direction = "FLAT"
            candidate_oi = 0
            expiry_date = None

        trap_analysis = self.trap_filter_service.analyze_trap_risk(
            snapshot=snapshot,
            config=self.trap_config,
            direction=direction,
            candidate_premium=premium,
            candidate_oi=candidate_oi,
        )

        action_before = action
        if action == "BUY":
            if trap_analysis.block_entry:
                action = "NO TRADE"
                confidence = 0.1
            elif trap_analysis.downgrade_to_wait:
                action = "WAIT"
                confidence = max(0.3, confidence - trap_analysis.confidence_penalty)
            else:
                confidence = max(0.0, confidence - trap_analysis.confidence_penalty)

        if action == "BUY":
            entry = round(premium, 2)
            stop_loss = round(entry * (1 - self.config.stoploss_pct), 2)
            target_1 = round(entry * (1 + self.config.target_pct), 2)
            target_2 = round(entry * (1 + (self.config.target_pct * self.config.target2_multiplier)), 2)
            strike, option_type = parse_option_details(symbol)
            reason = "BUY based on spot bias + premium range"
        else:
            entry = stop_loss = target_1 = target_2 = None
            strike = option_type = None
            if trap_analysis.block_entry and action_before == "BUY":
                reason = f"TRAP DETECTED: {trap_analysis.trap_type} - {trap_analysis.trap_reason}"
            elif trap_analysis.downgrade_to_wait and action_before == "BUY":
                reason = f"TRAP RISK: {trap_analysis.trap_type} - {trap_analysis.trap_reason}"
            else:
                reason = f"{action} based on spot bias + premium range"

        signal = Signal(
            strategy_name="scalp",
            symbol=symbol,
            index_name=snapshot.index_name,
            strike=strike,
            option_type=option_type,
            entry_price=entry,
            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            action=action,
            reason=reason,
            metadata={
                "decision": action,
                "trade_side": trade_side,
                "spot": round(spot, 2),
                "entry_spot": round(spot, 2),
                "open": ohlc.open,
                "high": ohlc.high,
                "low": ohlc.low,
                "vwap_proxy": state,
                "expiry_date": expiry_date,
                "ce_expiry_date": snapshot.call.expiry.isoformat() if snapshot.call.expiry else None,
                "pe_expiry_date": snapshot.put.expiry.isoformat() if snapshot.put.expiry else None,
                "ce_symbol": snapshot.call.symbol,
                "pe_symbol": snapshot.put.symbol,
                "ce_ltp": round(ce_ltp, 2),
                "pe_ltp": round(pe_ltp, 2),
                "trap_analysis": asdict(trap_analysis),
            },
        )

        log_trap_decision("scalp", action_before, trap_analysis, signal.action, signal.confidence)
        return signal
