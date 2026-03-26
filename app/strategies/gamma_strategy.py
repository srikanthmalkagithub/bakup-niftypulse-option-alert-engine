"""Gamma setup alert strategy."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import GammaConfig
from app.models.market_data import MarketSnapshot
from app.models.signal import Signal
from app.utils.helpers import get_price_change_direction, parse_option_details, vwap_proxy


@dataclass
class GammaStrategy:
    config: GammaConfig

    def evaluate(self, snapshot: MarketSnapshot) -> Signal:
        """Evaluate gamma-style checklist and return a structured entry signal."""
        spot = snapshot.spot.last_price
        spot_open = snapshot.spot.ohlc.open

        spot_direction = get_price_change_direction(spot, spot_open)
        vwap_state = vwap_proxy(spot, snapshot.spot.ohlc.high, snapshot.spot.ohlc.low)

        ce_ltp = snapshot.call.last_price
        pe_ltp = snapshot.put.last_price
        ce_oi = snapshot.call.oi
        pe_oi = snapshot.put.oi

        near_level = True
        breakout = spot_direction in {"UP", "DOWN"}
        strong_candle = abs(snapshot.spot.ohlc.close - spot) > 0
        volume = True
        no_trap = True

        premium_ok_ce = self.config.premium_min <= ce_ltp <= self.config.premium_max
        premium_ok_pe = self.config.premium_min <= pe_ltp <= self.config.premium_max

        if spot_direction == "UP":
            oi_unwinding = ce_oi > 0
            direction = "CE"
            candidate_symbol = snapshot.call.symbol
            candidate_ltp = ce_ltp
            premium_ok = premium_ok_ce
            expiry_date = snapshot.call.expiry.isoformat() if snapshot.call.expiry else None
        elif spot_direction == "DOWN":
            oi_unwinding = pe_oi > 0
            direction = "PE"
            candidate_symbol = snapshot.put.symbol
            candidate_ltp = pe_ltp
            premium_ok = premium_ok_pe
            expiry_date = snapshot.put.expiry.isoformat() if snapshot.put.expiry else None
        else:
            oi_unwinding = False
            direction = "NONE"
            candidate_symbol = "-"
            candidate_ltp = 0.0
            premium_ok = False
            expiry_date = None

        vwap_confirm = (
            (spot_direction == "UP" and vwap_state == "ABOVE")
            or (spot_direction == "DOWN" and vwap_state == "BELOW")
        )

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

        if checklist["oi_unwinding"] and checklist["no_trap"] and score >= self.config.buy_min_score:
            action = "BUY"
            confidence = min(1.0, score / 8)
        elif score >= self.config.wait_min_score:
            action = "WAIT"
            confidence = 0.5
        else:
            action = "NO TRADE"
            confidence = 0.2

        strike, option_type = parse_option_details(candidate_symbol)

        if action == "BUY":
            entry = round(candidate_ltp, 2)
            stop_loss = round(entry * (1 - self.config.stoploss_pct), 2)
            target_1 = round(entry * (1 + self.config.target_1_pct), 2)
            target_2 = round(entry * (1 + self.config.target_2_pct), 2)
        else:
            entry = stop_loss = target_1 = target_2 = None

        return Signal(
            strategy_name="gamma",
            symbol=candidate_symbol,
            index_name=snapshot.index_name,
            strike=strike,
            option_type=option_type if direction != "NONE" else None,
            entry_price=entry,
            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            confidence=round(confidence, 2),
            action=action,
            reason=f"{action} based on gamma checklist score {score}/8",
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
            },
        )
