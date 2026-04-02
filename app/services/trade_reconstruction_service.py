"""Reconstruct completed trades from signal and execution events."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from app.models.trade_report import ReconstructedTrade, TradeEvent, TradeExitLeg


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None


@dataclass
class TradeReconstructionService:
    default_quantity: int = 50

    def normalize_events(self, raw_events: Iterable[dict]) -> tuple[list[TradeEvent], list[str]]:
        events: list[TradeEvent] = []
        warnings: list[str] = []
        seen: set[tuple[str, str, str, str, str]] = set()

        for raw in raw_events:
            metadata = dict(raw.get("metadata") or {})
            action = str(raw.get("action") or "").upper()
            timestamp = str(raw.get("timestamp") or "")
            strategy = str(raw.get("strategy_name") or "")
            symbol = str(raw.get("symbol") or "-")
            reason = str(raw.get("reason") or "")
            dedupe_key = (timestamp, strategy, action, symbol, reason)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            quantity = raw.get("quantity")
            if quantity is None:
                quantity = metadata.get("quantity_total") or metadata.get("quantity") or metadata.get("quantity_remaining")
            if quantity is None and action in {"BUY", "SELL"} and symbol != "-":
                quantity = self.default_quantity
                metadata["default_quantity_used"] = True
                warnings.append(f"Missing quantity for {strategy}:{symbol} at {timestamp}; used default {self.default_quantity}")

            execution_state = str(metadata.get("execution_state") or "")
            if action == "BUY" and execution_state and execution_state not in {"ENTERED", "ENTRY_PENDING", "VALIDATION_PENDING"}:
                continue
            if action == "SELL" and execution_state == "IDLE":
                continue

            events.append(
                TradeEvent(
                    timestamp=timestamp,
                    action=action,
                    strategy_name=strategy,
                    symbol=symbol,
                    option_symbol=symbol,
                    strike_price=raw.get("strike"),
                    option_type=raw.get("option_type"),
                    price=raw.get("current_price") if action == "SELL" else raw.get("entry_price"),
                    quantity=int(quantity) if quantity is not None else None,
                    execution_state=metadata.get("execution_state"),
                    trigger_type=metadata.get("trigger_type"),
                    market_regime=metadata.get("market_regime"),
                    breakout_state=metadata.get("breakout_state"),
                    execution_type=metadata.get("execution_type"),
                    confidence=raw.get("confidence"),
                    reason=reason,
                    metadata=metadata,
                    partial_exit_percent=raw.get("partial_exit_percent"),
                    exit_reason=raw.get("exit_reason"),
                    time_window_state=metadata.get("time_window_state"),
                    entry_block_reason=metadata.get("entry_block_reason"),
                )
            )

        events.sort(key=lambda item: item.timestamp)
        return events, warnings

    def reconstruct(self, trade_date: str, events: Iterable[TradeEvent]) -> tuple[list[ReconstructedTrade], list[str]]:
        open_trades: dict[tuple[str, str], ReconstructedTrade] = {}
        trade_sequence: defaultdict[str, int] = defaultdict(int)
        warnings: list[str] = []
        completed: list[ReconstructedTrade] = []

        for event in events:
            if event.action not in {"BUY", "SELL"} or event.symbol == "-":
                continue

            key = (event.strategy_name, event.option_symbol)
            if event.action == "BUY":
                trade_sequence[event.strategy_name] += 1
                trade_id = f"{trade_date}-{event.strategy_name}-{trade_sequence[event.strategy_name]:03d}"
                qty = int(event.quantity or self.default_quantity)
                trade = ReconstructedTrade(
                    trade_id=trade_id,
                    date=trade_date,
                    strategy_name=event.strategy_name,
                    option_symbol=event.option_symbol,
                    strike_price=event.strike_price,
                    option_type=event.option_type,
                    entry_time=event.timestamp,
                    exit_time=None,
                    entry_price=event.price,
                    exit_price_weighted=None,
                    quantity_total=qty,
                    quantity_closed=0,
                    realized_pnl=None,
                    pnl_pct=None,
                    status="OPEN",
                    exit_reason=None,
                    trigger_type=event.trigger_type,
                    market_regime=event.market_regime,
                    breakout_state=event.breakout_state,
                    execution_type=event.execution_type,
                    confidence_at_entry=event.confidence,
                    holding_minutes=None,
                    time_window_state=event.time_window_state,
                    notes=[],
                )
                if bool(event.metadata.get("default_quantity_used")):
                    trade.notes.append("default_quantity_used")
                if key in open_trades:
                    completed.append(self._finalize_unmatched(open_trades.pop(key), "UNMATCHED", "Re-entry arrived before prior trade was closed"))
                open_trades[key] = trade
                continue

            trade = open_trades.get(key)
            if trade is None:
                warnings.append(f"Unmatched SELL ignored for {event.strategy_name}:{event.option_symbol} at {event.timestamp}")
                continue

            exit_qty = self._exit_quantity(trade, event)
            pnl = None
            pnl_pct = None
            if trade.entry_price is not None and event.price is not None:
                pnl = (event.price - trade.entry_price) * exit_qty
                pnl_pct = ((event.price - trade.entry_price) / trade.entry_price) * 100
            trade.quantity_closed += exit_qty
            trade.child_exits.append(
                TradeExitLeg(
                    timestamp=event.timestamp,
                    price=event.price,
                    quantity=exit_qty,
                    pnl=pnl,
                    pnl_pct=pnl_pct,
                    exit_reason=event.exit_reason or event.reason,
                    partial=trade.quantity_closed < trade.quantity_total,
                )
            )

            if trade.quantity_closed >= trade.quantity_total or not trade.quantity_total:
                trade.exit_time = event.timestamp
                trade.exit_reason = event.exit_reason or event.reason
                trade.status = self._status_from_reason(event.exit_reason or event.reason, trade.child_exits)
                self._finalize_trade(trade)
                completed.append(trade)
                open_trades.pop(key, None)
            else:
                trade.status = "PARTIAL"

        for trade in open_trades.values():
            completed.append(self._finalize_unmatched(trade, "UNMATCHED", "No closing SELL found for this entry"))

        completed.sort(key=lambda item: item.entry_time or "")
        cumulative = 0.0
        for trade in completed:
            realized = trade.realized_pnl or 0.0
            cumulative += realized
            trade.cumulative_pnl = round(cumulative, 2)
        return completed, warnings

    def _finalize_trade(self, trade: ReconstructedTrade) -> None:
        realized = sum(leg.pnl for leg in trade.child_exits if leg.pnl is not None)
        total_exit_value = sum((leg.price or 0.0) * leg.quantity for leg in trade.child_exits)
        total_qty = sum(leg.quantity for leg in trade.child_exits) or 0
        trade.realized_pnl = round(realized, 2)
        trade.exit_price_weighted = round(total_exit_value / total_qty, 2) if total_qty else None
        if trade.entry_price and trade.quantity_total:
            entry_value = trade.entry_price * trade.quantity_total
            trade.pnl_pct = round((realized / entry_value) * 100, 2)
        if trade.entry_time and trade.exit_time:
            entry_ts = _parse_iso(trade.entry_time)
            exit_ts = _parse_iso(trade.exit_time)
            if entry_ts and exit_ts:
                trade.holding_minutes = round((exit_ts - entry_ts).total_seconds() / 60, 2)

        if trade.status not in {"FORCE_CLOSED", "UNMATCHED"}:
            if (trade.realized_pnl or 0.0) > 0:
                trade.status = "WIN"
            elif (trade.realized_pnl or 0.0) < 0:
                trade.status = "LOSS"
            else:
                trade.status = "FLAT"

    def _finalize_unmatched(self, trade: ReconstructedTrade, status: str, note: str) -> ReconstructedTrade:
        trade.status = status
        trade.notes.append(note)
        trade.realized_pnl = round(sum(leg.pnl for leg in trade.child_exits if leg.pnl is not None), 2)
        if trade.entry_time and trade.exit_time:
            self._finalize_trade(trade)
        return trade

    @staticmethod
    def _exit_quantity(trade: ReconstructedTrade, event: TradeEvent) -> int:
        if event.quantity:
            if event.partial_exit_percent:
                pct_qty = int(round(trade.quantity_total * (event.partial_exit_percent / 100.0)))
                return max(1, min(trade.quantity_total - trade.quantity_closed, pct_qty))
            return max(1, min(trade.quantity_total - trade.quantity_closed, int(event.quantity)))
        if event.partial_exit_percent:
            return max(1, int(round(trade.quantity_total * (event.partial_exit_percent / 100.0))))
        return max(1, trade.quantity_total - trade.quantity_closed)

    @staticmethod
    def _status_from_reason(reason: str | None, exits: list[TradeExitLeg]) -> str:
        text = (reason or "").lower()
        if "forced exit" in text or "end-of-session" in text:
            return "FORCE_CLOSED"
        if "failed_breakout" in text or "failed breakout" in text:
            return "FORCE_CLOSED"
        if exits and exits[-1].partial and sum(leg.quantity for leg in exits) == 0:
            return "OPEN"
        return "CLOSED"
