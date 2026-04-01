"""Generate end-of-day scalp and gamma alert reports from audit logs and app log backfill."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any


OPENED_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| INFO \| app\.services\.exit_service \| "
    r"Opened (?P<strategy>gamma|scalp) position for (?P<symbol>\S+) at (?P<price>\d+(?:\.\d+)?)$"
)

TRACE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| INFO \| app\.services\.signal_service \| "
    r"DecisionTrace \| strategy=(?P<strategy>gamma|scalp) .* final=(?P<action>BUY|HOLD|SELL|WAIT|NO TRADE) "
    r"reason=(?P<reason>.*?) sent=(?P<sent>True|False) suppressed=(?P<suppressed>.*)$"
)

DELIVERED_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| INFO \| app\.services\.telegram_service \| "
    r"Telegram alert delivered for (?P<strategy>gamma|scalp)$"
)

SKIPPED_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| INFO \| app\.services\.telegram_service \| "
    r"Duplicate alert skipped for (?P<strategy>gamma|scalp)$"
)


@dataclass
class TradeSummary:
    opened_at: str
    closed_at: str
    symbol: str
    buy_price: float | None
    sell_price: float | None
    pnl_pct: float | None


@dataclass
class StrategyReport:
    strategy: str
    action_counts: Counter[str] = field(default_factory=Counter)
    suggested_action_counts: Counter[str] = field(default_factory=Counter)
    delivered_alerts: int = 0
    suggested_alerts: int = 0
    buy_alerts: int = 0
    sell_alerts: int = 0
    hold_alerts: int = 0
    wait_alerts: int = 0
    no_trade_alerts: int = 0
    closed_trades: list[TradeSummary] = field(default_factory=list)
    partial_exit_count: int = 0
    realized_pnl_pct_total: float = 0.0
    realized_pnl_complete: bool = True
    open_position_symbol: str | None = None
    first_delivered_at: str | None = None
    last_delivered_at: str | None = None
    first_suggested_at: str | None = None
    last_suggested_at: str | None = None
    symbol_counts: Counter[str] = field(default_factory=Counter)
    symbol_action_counts: dict[str, Counter[str]] = field(default_factory=dict)


def _load_audit_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []

    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            records.append(json.loads(stripped))
    return records


def _load_log_backfill(log_path: Path, report_date: str) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []

    pending_by_strategy: dict[str, dict[str, Any]] = {}
    last_opened_by_strategy: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []

    for raw_line in log_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith(report_date):
            continue

        opened_match = OPENED_RE.match(line)
        if opened_match:
            last_opened_by_strategy[opened_match["strategy"]] = {
                "timestamp": opened_match["ts"],
                "symbol": opened_match["symbol"],
                "entry_price": float(opened_match["price"]),
            }
            continue

        trace_match = TRACE_RE.match(line)
        if trace_match:
            strategy = trace_match["strategy"]
            if trace_match["sent"] != "True":
                pending_by_strategy.pop(strategy, None)
                continue

            opened = last_opened_by_strategy.get(strategy, {})
            action = trace_match["action"]
            pending_by_strategy[strategy] = {
                "timestamp": trace_match["ts"],
                "strategy_name": strategy,
                "symbol": opened.get("symbol", "-") if action == "BUY" else opened.get("symbol", "-"),
                "action": action,
                "entry_price": opened.get("entry_price") if action == "BUY" else None,
                "current_price": None,
                "partial_exit_percent": 40.0 if "partial booked" in trace_match["reason"] else None,
                "reason": trace_match["reason"],
                "metadata": {"source": "app_log_backfill"},
            }
            continue

        delivered_match = DELIVERED_RE.match(line)
        if delivered_match:
            strategy = delivered_match["strategy"]
            pending = pending_by_strategy.pop(strategy, None)
            if pending:
                pending["delivered_at"] = delivered_match["ts"]
                records.append(pending)
            continue

        skipped_match = SKIPPED_RE.match(line)
        if skipped_match:
            pending_by_strategy.pop(skipped_match["strategy"], None)

    return records


def _merge_records(audit_records: list[dict[str, Any]], backfill_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    for record in backfill_records + audit_records:
        key = (
            str(record.get("timestamp", "")),
            str(record.get("strategy_name", "")),
            str(record.get("action", "")),
            str(record.get("reason", "")),
        )
        merged[key] = record

    return sorted(merged.values(), key=lambda item: str(item.get("timestamp", "")))


def _load_trace_summaries(log_path: Path, report_date: str) -> list[dict[str, str]]:
    if not log_path.exists():
        return []

    summaries: list[dict[str, str]] = []
    for raw_line in log_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith(report_date):
            continue
        trace_match = TRACE_RE.match(line)
        if not trace_match:
            continue
        summaries.append(
            {
                "timestamp": trace_match["ts"],
                "strategy_name": trace_match["strategy"],
                "action": trace_match["action"],
                "reason": trace_match["reason"],
                "sent": trace_match["sent"],
            }
        )

    return summaries


def _strategy_report(records: list[dict[str, Any]], trace_summaries: list[dict[str, str]], strategy: str) -> StrategyReport:
    report = StrategyReport(strategy=strategy)
    open_trade: dict[str, Any] | None = None

    for summary in trace_summaries:
        if summary.get("strategy_name") != strategy:
            continue
        action = str(summary.get("action", ""))
        report.suggested_alerts += 1
        report.suggested_action_counts[action] += 1
        ts = str(summary.get("timestamp", ""))
        if report.first_suggested_at is None:
            report.first_suggested_at = ts
        report.last_suggested_at = ts

    for record in records:
        if record.get("strategy_name") != strategy:
            continue

        action = str(record.get("action", ""))
        ts = str(record.get("timestamp", ""))
        symbol = str(record.get("symbol") or "-")
        report.delivered_alerts += 1
        report.action_counts[action] += 1
        report.symbol_counts[symbol] += 1
        report.symbol_action_counts.setdefault(symbol, Counter())[action] += 1
        if report.first_delivered_at is None:
            report.first_delivered_at = ts
        report.last_delivered_at = ts

        if action == "BUY":
            report.buy_alerts += 1
            open_trade = record
            report.open_position_symbol = symbol
        elif action == "SELL":
            report.sell_alerts += 1
            partial_pct = float(record.get("partial_exit_percent") or 0.0)
            sell_price = record.get("current_price") or record.get("entry_price")

            if open_trade:
                buy_price = open_trade.get("entry_price")
                pnl_pct = None
                if buy_price is not None and sell_price is not None:
                    pnl_pct = ((float(sell_price) - float(buy_price)) / float(buy_price)) * 100
                    weight = (partial_pct / 100.0) if partial_pct else 1.0
                    report.realized_pnl_pct_total += pnl_pct * weight
                else:
                    report.realized_pnl_complete = False

                if partial_pct and partial_pct < 100:
                    report.partial_exit_count += 1
                else:
                    report.closed_trades.append(
                        TradeSummary(
                            opened_at=str(open_trade.get("timestamp", "")),
                            closed_at=str(record.get("timestamp", "")),
                            symbol=str(open_trade.get("symbol") or record.get("symbol") or ""),
                            buy_price=round(float(buy_price), 2) if buy_price is not None else None,
                            sell_price=round(float(sell_price), 2) if sell_price is not None else None,
                            pnl_pct=round(float(pnl_pct), 2) if pnl_pct is not None else None,
                        )
                    )
                    open_trade = None
                    report.open_position_symbol = None
            else:
                report.realized_pnl_complete = False
        elif action == "HOLD":
            report.hold_alerts += 1
        elif action == "WAIT":
            report.wait_alerts += 1
        elif action == "NO TRADE":
            report.no_trade_alerts += 1

    return report


def build_report(records: list[dict[str, Any]], report_date: str, trace_summaries: list[dict[str, str]]) -> str:
    gamma = _strategy_report(records, trace_summaries, "gamma")
    scalp = _strategy_report(records, trace_summaries, "scalp")
    lines = [f"Daily Alert Report - {report_date}", ""]

    for report in (gamma, scalp):
        lines.extend(
            [
                report.strategy.upper(),
                f"Suggested Alerts: {report.suggested_alerts}",
                (
                    "Suggested Action Counts: "
                    f"BUY={report.suggested_action_counts['BUY']}, HOLD={report.suggested_action_counts['HOLD']}, "
                    f"SELL={report.suggested_action_counts['SELL']}, WAIT={report.suggested_action_counts['WAIT']}, "
                    f"NO TRADE={report.suggested_action_counts['NO TRADE']}"
                ),
                f"Delivered Alerts: {report.delivered_alerts}",
                (
                    "Action Counts: "
                    f"BUY={report.buy_alerts}, HOLD={report.hold_alerts}, SELL={report.sell_alerts}, "
                    f"WAIT={report.wait_alerts}, NO TRADE={report.no_trade_alerts}"
                ),
                f"First Suggested Alert: {report.first_suggested_at or 'None'}",
                f"Last Suggested Alert: {report.last_suggested_at or 'None'}",
                f"First Delivered Alert: {report.first_delivered_at or 'None'}",
                f"Last Delivered Alert: {report.last_delivered_at or 'None'}",
                f"Closed Trades: {len(report.closed_trades)}",
                f"Partial Exits: {report.partial_exit_count}",
                (
                    f"Realized PnL % Total: {report.realized_pnl_pct_total:.2f}"
                    if report.realized_pnl_complete
                    else "Realized PnL % Total: Incomplete (older log-backfilled alerts lack full price detail)"
                ),
                f"Open Position: {report.open_position_symbol or 'None'}",
            ]
        )

        if report.symbol_counts:
            lines.append("Symbol Summary:")
            for symbol, count in sorted(report.symbol_counts.items()):
                action_counts = report.symbol_action_counts.get(symbol, Counter())
                lines.append(
                    f"- {symbol}: alerts={count}, BUY={action_counts['BUY']}, HOLD={action_counts['HOLD']}, "
                    f"SELL={action_counts['SELL']}, WAIT={action_counts['WAIT']}, NO TRADE={action_counts['NO TRADE']}"
                )

        if report.closed_trades:
            lines.append("Closed Trade Details:")
            for trade in report.closed_trades:
                buy_text = f"{trade.buy_price:.2f}" if trade.buy_price is not None else "n/a"
                sell_text = f"{trade.sell_price:.2f}" if trade.sell_price is not None else "n/a"
                pnl_text = f"{trade.pnl_pct:+.2f}%" if trade.pnl_pct is not None else "n/a"
                lines.append(
                    f"- {trade.symbol} | buy {buy_text} -> sell {sell_text} | "
                    f"PnL {pnl_text} | {trade.opened_at} -> {trade.closed_at}"
                )

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate daily gamma/scalp alert report")
    parser.add_argument("--date", default=date.today().isoformat(), help="Report date in YYYY-MM-DD format")
    parser.add_argument("--input-dir", default="logs/signal_audit", help="Directory containing alert audit JSONL files")
    parser.add_argument("--app-log", default="logs/app.log", help="Application log used for backfill")
    parser.add_argument("--output-dir", default="logs/reports", help="Directory to write report text files")
    parser.add_argument("--stdout-only", action="store_true", help="Print report without writing a file")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    datetime.strptime(args.date, "%Y-%m-%d")

    audit_path = Path(args.input_dir) / f"{args.date}.jsonl"
    audit_records = _load_audit_records(audit_path)
    app_log_path = Path(args.app_log)
    backfill_records = _load_log_backfill(app_log_path, args.date)
    trace_summaries = _load_trace_summaries(app_log_path, args.date)
    records = _merge_records(audit_records, backfill_records)

    report_text = build_report(records, args.date, trace_summaries)
    print(report_text, end="")

    if args.stdout_only:
        return

    output_path = Path(args.output_dir) / f"daily_report_{args.date}.txt"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report_text, encoding="utf-8")
    print(f"Saved report to {output_path}")


if __name__ == "__main__":
    main()
