"""Format trade reports for console, CSV, JSON, and markdown."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

from app.models.trade_report import DailyTradeReport, ReconstructedTrade


TABLE_HEADERS = [
    "Trade ID",
    "Strategy",
    "Symbol",
    "Strike",
    "Type",
    "Entry Time",
    "Exit Time",
    "Entry",
    "Exit",
    "Qty",
    "PnL",
    "PnL %",
    "Status",
    "Exit Reason",
    "Trigger",
    "Regime",
]


def console_table(report: DailyTradeReport) -> str:
    rows = [TABLE_HEADERS]
    for trade in report.trades:
        rows.append(
            [
                trade.trade_id,
                trade.strategy_name,
                trade.option_symbol,
                "" if trade.strike_price is None else str(trade.strike_price),
                trade.option_type or "",
                trade.entry_time or "",
                trade.exit_time or "",
                _fmt_num(trade.entry_price),
                _fmt_num(trade.exit_price_weighted),
                str(trade.quantity_total),
                _fmt_signed_num(trade.realized_pnl),
                _fmt_signed_num(trade.pnl_pct),
                trade.status,
                trade.exit_reason or "",
                trade.trigger_type or "",
                trade.market_regime or "",
            ]
        )
    widths = [max(len(row[idx]) for row in rows) for idx in range(len(TABLE_HEADERS))]
    return "\n".join(" | ".join(value.ljust(widths[idx]) for idx, value in enumerate(row)) for row in rows)


def markdown_summary(report: DailyTradeReport) -> str:
    summary = report.summary
    if summary is None:
        return f"Daily Trade Report - {report.trade_date}\nNo completed trades."
    return (
        f"Daily Trade Report - {report.trade_date}\n"
        f"Total Trades: {summary.total_trades}\n"
        f"Wins: {summary.winning_trades}\n"
        f"Losses: {summary.losing_trades}\n"
        f"Win Rate: {summary.win_rate:.2f}%\n"
        f"Gross PnL: {summary.gross_pnl:+.2f}\n"
        f"Scalp PnL: {summary.total_scalp_pnl:+.2f}\n"
        f"Gamma PnL: {summary.total_gamma_pnl:+.2f}"
    )


def render_text_report(report: DailyTradeReport) -> str:
    summary = report.summary
    lines = [f"Daily Trade Report - {report.trade_date}", ""]
    if report.trades:
        lines.append("Detailed Trades")
        lines.append(console_table(report))
        lines.append("")
    else:
        lines.append("Detailed Trades")
        lines.append("No reconstructed trades found.")
        lines.append("")

    lines.append("Summary Metrics")
    if summary is None:
        lines.append("No summary metrics available.")
    else:
        lines.extend(
            [
                f"Total Trades: {summary.total_trades}",
                f"Wins: {summary.winning_trades}",
                f"Losses: {summary.losing_trades}",
                f"Flat Trades: {summary.flat_trades}",
                f"Open Trades: {summary.open_trades}",
                f"Unmatched Trades: {summary.unmatched_trades}",
                f"Win Rate: {summary.win_rate:.2f}%",
                f"Gross PnL: {summary.gross_pnl:+.2f}",
                f"Average PnL/Trade: {summary.average_pnl_per_trade:+.2f}",
                f"Average Win: {summary.average_win:+.2f}",
                f"Average Loss: {summary.average_loss:+.2f}",
                f"Best Trade: {summary.best_trade:+.2f}",
                f"Worst Trade: {summary.worst_trade:+.2f}",
                f"Scalp PnL: {summary.total_scalp_pnl:+.2f}",
                f"Gamma PnL: {summary.total_gamma_pnl:+.2f}",
                f"Forced Exits: {summary.forced_exits_count}",
                f"Failed Breakout Exits: {summary.failed_breakout_exits_count}",
                f"Average Holding Time: {summary.average_holding_minutes:.2f} minutes",
            ]
        )
    lines.append("")

    lines.append("Diagnostics")
    for item in report.diagnostics or ["No diagnostics generated."]:
        lines.append(f"- {item}")
    if report.warnings:
        lines.append("")
        lines.append("Warnings")
        for item in report.warnings:
            lines.append(f"- {item}")

    return "\n".join(lines).rstrip() + "\n"


def write_csv(report: DailyTradeReport, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_trade_row_fields())
        writer.writeheader()
        for trade in report.trades:
            writer.writerow(_trade_row(trade))


def write_json(report: DailyTradeReport, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "trade_date": report.trade_date,
        "summary": asdict(report.summary) if report.summary else None,
        "diagnostics": report.diagnostics,
        "warnings": report.warnings,
        "metadata": report.metadata,
        "trades": [_trade_row(trade) for trade in report.trades],
    }
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _trade_row(trade: ReconstructedTrade) -> dict[str, object]:
    return {
        "date": trade.date,
        "strategy_name": trade.strategy_name,
        "trade_id": trade.trade_id,
        "option_symbol": trade.option_symbol,
        "strike_price": trade.strike_price,
        "option_type": trade.option_type,
        "entry_time": trade.entry_time,
        "exit_time": trade.exit_time,
        "entry_price": trade.entry_price,
        "exit_price": trade.exit_price_weighted,
        "quantity": trade.quantity_total,
        "quantity_closed": trade.quantity_closed,
        "gross_pnl": trade.realized_pnl,
        "pnl_pct": trade.pnl_pct,
        "status": trade.status,
        "exit_reason": trade.exit_reason,
        "trigger_type": trade.trigger_type,
        "market_regime": trade.market_regime,
        "breakout_state": trade.breakout_state,
        "execution_type": trade.execution_type,
        "confidence_at_entry": trade.confidence_at_entry,
        "holding_minutes": trade.holding_minutes,
        "time_window_state": trade.time_window_state,
        "cumulative_pnl": trade.cumulative_pnl,
        "notes": ";".join(trade.notes),
        "child_exits": json.dumps([asdict(leg) for leg in trade.child_exits]),
    }


def _trade_row_fields() -> list[str]:
    return list(
        _trade_row(
            ReconstructedTrade(
                trade_id="",
                date="",
                strategy_name="",
                option_symbol="",
                strike_price=None,
                option_type=None,
                entry_time=None,
                exit_time=None,
                entry_price=None,
                exit_price_weighted=None,
                quantity_total=0,
                quantity_closed=0,
                realized_pnl=None,
                pnl_pct=None,
                status="",
                exit_reason=None,
                trigger_type=None,
                market_regime=None,
                breakout_state=None,
                execution_type=None,
                confidence_at_entry=None,
                holding_minutes=None,
            )
        ).keys()
    )


def _fmt_num(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.2f}"


def _fmt_signed_num(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:+.2f}"
