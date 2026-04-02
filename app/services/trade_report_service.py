"""Daily trade reconstruction and reporting service."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from app.config import ReportConfig
from app.models.trade_report import DailyTradeReport, ReconstructedTrade, TradeSummaryMetrics
from app.services.trade_reconstruction_service import TradeReconstructionService
from app.utils.report_formatters import render_text_report, write_csv, write_json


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


def generate_daily_trade_report(
    trade_date: str,
    events: Iterable[dict[str, Any]] | None = None,
    export_csv_path: str | None = None,
    export_json_path: str | None = None,
    report_config: ReportConfig | None = None,
    app_log_path: str | None = None,
) -> DailyTradeReport:
    service = TradeReportService(report_config=report_config or ReportConfig())
    report = service.generate_daily_trade_report(
        trade_date=trade_date,
        events=events,
        export_csv_path=export_csv_path,
        export_json_path=export_json_path,
        app_log_path=app_log_path,
    )
    return report


@dataclass
class TradeReportService:
    report_config: ReportConfig = field(default_factory=ReportConfig)
    reconstruction_service: TradeReconstructionService | None = None

    def __post_init__(self) -> None:
        if self.reconstruction_service is None:
            self.reconstruction_service = TradeReconstructionService(default_quantity=self.report_config.default_quantity)

    def generate_daily_trade_report(
        self,
        trade_date: str,
        events: Iterable[dict[str, Any]] | None = None,
        export_csv_path: str | None = None,
        export_json_path: str | None = None,
        app_log_path: str | None = None,
    ) -> DailyTradeReport:
        datetime.strptime(trade_date, "%Y-%m-%d")
        raw_events = list(events) if events is not None else self.load_events_for_date(trade_date, app_log_path=app_log_path)
        normalized_events, warnings = self.reconstruction_service.normalize_events(raw_events)
        trades, reconstruction_warnings = self.reconstruction_service.reconstruct(trade_date, normalized_events)
        summary = self._build_summary(trades)
        diagnostics = self._build_diagnostics(trades)

        metadata = {
            "event_count": len(raw_events),
            "normalized_event_count": len(normalized_events),
            "generated_at": datetime.now().astimezone().isoformat(),
            "default_quantity": self.report_config.default_quantity,
        }
        report = DailyTradeReport(
            trade_date=trade_date,
            trades=trades,
            summary=summary,
            diagnostics=diagnostics,
            warnings=[*warnings, *reconstruction_warnings],
            metadata=metadata,
        )

        if export_csv_path:
            write_csv(report, export_csv_path)
        if export_json_path:
            write_json(report, export_json_path)
        return report

    def load_events_for_date(self, trade_date: str, app_log_path: str | None = None) -> list[dict[str, Any]]:
        audit_path = Path(self.report_config.audit_dir) / f"{trade_date}.jsonl"
        audit_records = self._load_audit_records(audit_path)
        log_records = self._load_log_backfill(Path(app_log_path or self.report_config.app_log_path), trade_date)
        merged: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
        for record in [*log_records, *audit_records]:
            metadata = dict(record.get("metadata") or {})
            key = (
                str(record.get("timestamp", "")),
                str(record.get("strategy_name", "")),
                str(record.get("action", "")),
                str(record.get("symbol", "")),
                str(metadata.get("execution_state") or record.get("reason", "")),
            )
            merged[key] = record
        return sorted(merged.values(), key=lambda item: str(item.get("timestamp", "")))

    def build_text_report(self, report: DailyTradeReport) -> str:
        return render_text_report(report)

    @staticmethod
    def _load_audit_records(path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        records: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped:
                records.append(json.loads(stripped))
        return records

    def _load_log_backfill(self, log_path: Path, trade_date: str) -> list[dict[str, Any]]:
        if not log_path.exists():
            return []

        pending_by_strategy: dict[str, dict[str, Any]] = {}
        last_opened_by_strategy: dict[str, dict[str, Any]] = {}
        records: list[dict[str, Any]] = []

        for raw_line in log_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line.startswith(trade_date):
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
                    "symbol": opened.get("symbol", "-"),
                    "action": action,
                    "entry_price": opened.get("entry_price") if action == "BUY" else None,
                    "current_price": None,
                    "reason": trace_match["reason"],
                    "metadata": {
                        "source": "app_log_backfill",
                        "execution_state": "ENTERED" if action == "BUY" else "CLOSED",
                    },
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

    @staticmethod
    def _build_summary(trades: list[ReconstructedTrade]) -> TradeSummaryMetrics:
        closed = [trade for trade in trades if trade.realized_pnl is not None]
        wins = [trade for trade in closed if (trade.realized_pnl or 0.0) > 0]
        losses = [trade for trade in closed if (trade.realized_pnl or 0.0) < 0]
        flats = [trade for trade in closed if (trade.realized_pnl or 0.0) == 0]
        gross_pnl = round(sum(trade.realized_pnl or 0.0 for trade in closed), 2)
        scalp_pnl = round(sum(trade.realized_pnl or 0.0 for trade in closed if trade.strategy_name == "scalp"), 2)
        gamma_pnl = round(sum(trade.realized_pnl or 0.0 for trade in closed if trade.strategy_name == "gamma"), 2)
        holding_samples = [trade.holding_minutes for trade in trades if trade.holding_minutes is not None]
        forced_exits_count = sum(1 for trade in trades if trade.status == "FORCE_CLOSED")
        failed_breakout_exits_count = sum(
            1
            for trade in trades
            if "failed_breakout" in (trade.exit_reason or "").lower() or "failed breakout" in (trade.exit_reason or "").lower()
        )
        return TradeSummaryMetrics(
            total_trades=len(trades),
            winning_trades=len(wins),
            losing_trades=len(losses),
            flat_trades=len(flats),
            win_rate=round((len(wins) / len(closed) * 100), 2) if closed else 0.0,
            gross_pnl=gross_pnl,
            average_pnl_per_trade=round(gross_pnl / len(closed), 2) if closed else 0.0,
            average_win=round(sum(trade.realized_pnl or 0.0 for trade in wins) / len(wins), 2) if wins else 0.0,
            average_loss=round(sum(trade.realized_pnl or 0.0 for trade in losses) / len(losses), 2) if losses else 0.0,
            best_trade=round(max((trade.realized_pnl or 0.0) for trade in closed), 2) if closed else 0.0,
            worst_trade=round(min((trade.realized_pnl or 0.0) for trade in closed), 2) if closed else 0.0,
            total_scalp_pnl=scalp_pnl,
            total_gamma_pnl=gamma_pnl,
            forced_exits_count=forced_exits_count,
            failed_breakout_exits_count=failed_breakout_exits_count,
            average_holding_minutes=round(sum(holding_samples) / len(holding_samples), 2) if holding_samples else 0.0,
            open_trades=sum(1 for trade in trades if trade.status == "OPEN"),
            unmatched_trades=sum(1 for trade in trades if trade.status == "UNMATCHED"),
        )

    @staticmethod
    def _build_diagnostics(trades: list[ReconstructedTrade]) -> list[str]:
        diagnostics: list[str] = []
        closed = [trade for trade in trades if trade.realized_pnl is not None]
        if not closed:
            return ["No completed trade exits were available for this report."]

        failed_breakout_losses = [
            trade
            for trade in closed
            if (trade.realized_pnl or 0.0) < 0
            and ("failed_breakout" in (trade.exit_reason or "").lower() or "failed breakout" in (trade.exit_reason or "").lower())
        ]
        if failed_breakout_losses:
            diagnostics.append("Many losses came from FAILED_BREAKOUT exits; tighten breakout confirmation or reduce chase tolerance.")

        strategy_pnl = defaultdict(float)
        for trade in closed:
            strategy_pnl[trade.strategy_name] += trade.realized_pnl or 0.0
        if strategy_pnl.get("gamma", 0.0) > strategy_pnl.get("scalp", 0.0):
            diagnostics.append("Gamma trades outperformed scalp trades today.")
        elif strategy_pnl.get("scalp", 0.0) > strategy_pnl.get("gamma", 0.0):
            diagnostics.append("Scalp trades outperformed gamma trades today.")

        weak_confidence_losses = [trade for trade in closed if (trade.confidence_at_entry or 0.0) < 0.60 and (trade.realized_pnl or 0.0) < 0]
        if len(weak_confidence_losses) >= 2:
            diagnostics.append("Too many losses came from weak-confidence entries.")

        avg_holding = sum(trade.holding_minutes or 0.0 for trade in closed) / len(closed)
        if avg_holding < 5:
            diagnostics.append("Average holding time was very short; review whether stops or chase entries were too tight.")
        elif avg_holding > 45:
            diagnostics.append("Average holding time was elevated; review whether dead trades were exited quickly enough.")

        lunch_losses = [
            trade
            for trade in closed
            if trade.time_window_state == "LUNCH_BLOCK" and (trade.realized_pnl or 0.0) < 0
        ]
        if lunch_losses:
            diagnostics.append("Most losses clustered around lunch-block override conditions.")

        trigger_counts = Counter(
            trade.trigger_type
            for trade in closed
            if trade.trigger_type and (trade.realized_pnl or 0.0) < 0
        )
        repeated_trigger, repeated_count = trigger_counts.most_common(1)[0] if trigger_counts else ("", 0)
        if repeated_trigger and repeated_count >= 2:
            diagnostics.append(f"Repeated stop-outs were concentrated in trigger type {repeated_trigger}.")

        trigger_pnl: dict[str, float] = defaultdict(float)
        trigger_counts_all: Counter[str] = Counter()
        regime_losses: Counter[str] = Counter()
        for trade in closed:
            if trade.trigger_type:
                trigger_pnl[trade.trigger_type] += trade.realized_pnl or 0.0
                trigger_counts_all[trade.trigger_type] += 1
            if trade.market_regime and (trade.realized_pnl or 0.0) < 0:
                regime_losses[trade.market_regime] += 1
        if trigger_pnl:
            best_trigger = max(trigger_pnl.items(), key=lambda item: item[1])[0]
            diagnostics.append(f"Best results came from {best_trigger}.")
        if regime_losses.get("CHOPPY_HIGH_NOISE"):
            diagnostics.append("Scalp continuation trades underperformed in choppy regimes; keep noise filters strict.")

        unmatched = [trade for trade in trades if trade.status == "UNMATCHED"]
        if unmatched:
            diagnostics.append("Some entries were unmatched by end of day; inspect audit completeness or forced-exit coverage.")

        return diagnostics or ["Trade distribution looked balanced without one dominant failure pattern."]


def default_report_paths(trade_date: str, report_dir: str) -> tuple[Path, Path]:
    target_dir = Path(report_dir)
    return (
        target_dir / f"daily_trade_report_{trade_date}.csv",
        target_dir / f"daily_trade_report_{trade_date}.json",
    )


def report_text_path(trade_date: str, report_dir: str) -> Path:
    return Path(report_dir) / f"daily_report_{trade_date}.txt"


def default_trade_date() -> str:
    return date.today().isoformat()
