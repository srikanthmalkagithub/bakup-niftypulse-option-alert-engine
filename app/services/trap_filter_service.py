"""Reusable trap filter service for pre-entry risk checks."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import TrapFilterConfig
from app.models.market_data import MarketSnapshot
from app.models.trap_analysis import TrapAnalysis
from app.utils.helpers import vwap_proxy


@dataclass
class TrapFilterService:
    """Compute trap-risk heuristics from single snapshot inputs."""

    def analyze_trap_risk(
        self,
        snapshot: MarketSnapshot,
        config: TrapFilterConfig,
        direction: str,
        candidate_premium: float,
        candidate_oi: float,
    ) -> TrapAnalysis:
        if not config.trap_enabled:
            return TrapAnalysis(trap_risk_score=0.0)

        direction = (direction or "FLAT").upper()
        if direction not in {"UP", "DOWN"}:
            return TrapAnalysis(
                trap_risk_score=0.2,
                trap_flags=["NO_DIRECTION"],
                trap_type="WEAK_FOLLOW_THROUGH",
                trap_reason="Directional breakout not established",
                downgrade_to_wait=True,
                confidence_penalty=config.confidence_penalty_medium,
                follow_through_strength=0.2,
                premium_spot_health=0.4,
            )

        ohlc = snapshot.spot.ohlc
        spot = snapshot.spot.last_price
        session_range = max(ohlc.high - ohlc.low, 1e-6)
        open_price = max(ohlc.open, 1e-6)
        spot_move_pct = (spot - ohlc.open) / open_price
        follow_through_strength = max(0.0, min(1.0, abs(spot - ohlc.open) / session_range))

        ce = snapshot.call
        pe = snapshot.put
        other_premium = pe.last_price if direction == "UP" else ce.last_price
        other_oi = pe.oi if direction == "UP" else ce.oi

        premium_spot_health = 1.0
        flags: list[str] = []
        trap_type = "NONE"
        score = 0.0

        vwap_state = vwap_proxy(spot, ohlc.high, ohlc.low)

        def add(flag: str, weight: float, label: str) -> None:
            nonlocal score, trap_type
            if flag not in flags:
                flags.append(flag)
                score = min(1.0, score + weight)
                if trap_type == "NONE":
                    trap_type = label

        direction_is_up = direction == "UP"

        if direction_is_up and vwap_state != "ABOVE":
            add("VWAP_MISMATCH", config.vwap_trap_threshold * 0.45, "VWAP_TRAP")
        if not direction_is_up and vwap_state != "BELOW":
            add("VWAP_MISMATCH", config.vwap_trap_threshold * 0.45, "VWAP_TRAP")

        if follow_through_strength < config.weak_follow_through_threshold:
            add("WEAK_FOLLOW_THROUGH", config.weak_follow_through_threshold * 0.6, "WEAK_FOLLOW_THROUGH")

        premium_ratio = candidate_premium / max(other_premium, 1e-6)
        if abs(spot_move_pct) < 0.001 and premium_ratio > (1 + config.premium_spot_div_threshold):
            add("PREMIUM_SPOT_DIVERGENCE", config.premium_spot_div_threshold * 0.7, "PREMIUM_TRAP")
            premium_spot_health = min(premium_spot_health, 0.25)

        if candidate_oi <= max(1.0, other_oi * (1 - config.oi_trap_threshold)) and premium_ratio > 1.0:
            add("LOW_OI_PREMIUM_SPIKE", config.oi_trap_threshold * 0.8, "OI_TRAP")
            premium_spot_health = min(premium_spot_health, 0.3)

        if direction_is_up and pe.oi > ce.oi * (1 + config.oi_trap_threshold):
            add("PUT_OI_DOMINANCE", config.oi_trap_threshold * 0.6, "BEAR_TRAP")
        if (not direction_is_up) and ce.oi > pe.oi * (1 + config.oi_trap_threshold):
            add("CALL_OI_DOMINANCE", config.oi_trap_threshold * 0.6, "BULL_TRAP")

        close_in_range = (ohlc.close - ohlc.low) / session_range
        reversal_risk = (1.0 - follow_through_strength)
        if direction_is_up and close_in_range < (1 - config.reversal_risk_threshold):
            reversal_risk += 0.3
        if (not direction_is_up) and close_in_range > config.reversal_risk_threshold:
            reversal_risk += 0.3
        if reversal_risk > config.reversal_risk_threshold:
            add("REVERSAL_RISK", min(0.35, reversal_risk * 0.4), "FAKE_BREAKOUT" if direction_is_up else "FAKE_BREAKDOWN")

        if direction_is_up and spot_move_pct <= 0:
            add("DIRECTION_CONFLICT", 0.25, "FAKE_BREAKOUT")
        if (not direction_is_up) and spot_move_pct >= 0:
            add("DIRECTION_CONFLICT", 0.25, "FAKE_BREAKDOWN")

        if not flags:
            return TrapAnalysis(
                trap_risk_score=0.05,
                trap_flags=[],
                trap_type="NONE",
                trap_reason="No major trap flags in snapshot",
                block_entry=False,
                downgrade_to_wait=False,
                confidence_penalty=0.0,
                follow_through_strength=round(follow_through_strength, 3),
                premium_spot_health=round(premium_spot_health, 3),
            )

        block_entry = score >= config.block_threshold or len(flags) >= 4
        downgrade_to_wait = (not block_entry) and (score >= config.wait_threshold or len(flags) >= 2)

        confidence_penalty = 0.0
        if block_entry:
            confidence_penalty = config.confidence_penalty_high
        elif downgrade_to_wait:
            confidence_penalty = config.confidence_penalty_medium

        reason = " + ".join(flags)
        return TrapAnalysis(
            trap_risk_score=round(score, 3),
            trap_flags=flags,
            trap_type=trap_type,
            trap_reason=reason,
            block_entry=block_entry,
            downgrade_to_wait=downgrade_to_wait,
            confidence_penalty=confidence_penalty,
            follow_through_strength=round(follow_through_strength, 3),
            premium_spot_health=round(premium_spot_health, 3),
        )
