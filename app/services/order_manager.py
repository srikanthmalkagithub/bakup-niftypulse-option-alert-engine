"""Deterministic order preparation and simulated fill handling."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.config import ExecutionConfig
from app.models.market_data import MarketSnapshot, OptionQuote
from app.models.signal import Signal


@dataclass(frozen=True)
class OrderResult:
    execution_type: str
    status: str
    fill_price: float
    requested_quantity: int
    filled_quantity: int
    spread_pct: float
    slippage_estimate: float
    retries_used: int
    reason: str


@dataclass
class OrderManager:
    config: ExecutionConfig

    def quote_for_signal(self, snapshot: MarketSnapshot, signal: Signal) -> tuple[float, float, float]:
        option = self._resolve_option(snapshot, signal)
        ltp = float(signal.entry_price or (option.last_price if option else 0.0))
        bid = option.bid_price if option and option.bid_price is not None else None
        ask = option.ask_price if option and option.ask_price is not None else None

        if bid is None or ask is None:
            fallback_spread = ltp * self.config.fallback_spread_pct
            bid = ltp - (fallback_spread / 2)
            ask = ltp + (fallback_spread / 2)
        return round(ltp, 4), round(max(bid, 0.01), 4), round(max(ask, 0.01), 4)

    def decide_execution_type(self, signal: Signal) -> str:
        trigger_type = str(signal.metadata.get("trigger_type") or "")
        trigger_stage = str(signal.metadata.get("trigger_stage") or "EARLY")
        if trigger_type in {"BREAKOUT_EXPANSION_UP", "BREAKOUT_EXPANSION_DOWN", "LATE_DAY_ACCELERATION_UP", "LATE_DAY_ACCELERATION_DOWN"}:
            return "MARKET" if trigger_stage == "CONFIRMED" else "LIMIT"
        return "LIMIT"

    def place_entry(self, signal: Signal, snapshot: MarketSnapshot) -> OrderResult:
        execution_type = self.decide_execution_type(signal)
        ltp, bid, ask = self.quote_for_signal(snapshot, signal)
        spread_pct = (ask - bid) / max(ltp, 1e-6)
        slippage_estimate = ((ask - ltp) / max(ltp, 1e-6)) if execution_type == "MARKET" else ((ltp - bid) / max(ltp, 1e-6))
        quantity = max(1, int(signal.metadata.get("quantity_total") or 1))

        mock_fill_ratio = float(signal.metadata.get("mock_fill_ratio") or 1.0)
        filled_quantity = max(0, min(quantity, int(round(quantity * mock_fill_ratio))))
        if 0 < mock_fill_ratio < 1 and filled_quantity == quantity:
            filled_quantity = max(1, quantity - 1)

        if execution_type == "MARKET":
            fill_price = ask
            status = "FILLED" if filled_quantity >= quantity else "PARTIAL_FILL"
            return OrderResult(execution_type, status, round(fill_price, 2), quantity, filled_quantity, spread_pct, slippage_estimate, 0, "Market execution")

        retries = int(signal.metadata.get("mock_limit_retries") or 0)
        retries_used = min(self.config.limit_retry_count, max(0, retries))
        limit_price = bid + ((ask - bid) * (0.35 + (retries_used * self.config.limit_price_improve_pct * 10)))
        move_away = float(signal.metadata.get("mock_move_away_pct") or 0.0)
        if move_away > self.config.cancel_move_away_pct:
            return OrderResult("LIMIT", "CANCELLED", round(limit_price, 2), quantity, 0, spread_pct, slippage_estimate, retries_used, "Limit order cancelled as price moved away")

        status = "FILLED" if filled_quantity >= quantity else ("PARTIAL_FILL" if filled_quantity > 0 else "PENDING")
        return OrderResult("LIMIT", status, round(limit_price, 2), quantity, filled_quantity, spread_pct, slippage_estimate, retries_used, "Limit execution")

    @staticmethod
    def _resolve_option(snapshot: MarketSnapshot, signal: Signal) -> Optional[OptionQuote]:
        if signal.symbol in snapshot.all_options:
            return snapshot.all_options[signal.symbol]
        if snapshot.call.symbol == signal.symbol:
            return snapshot.call
        if snapshot.put.symbol == signal.symbol:
            return snapshot.put
        return None
