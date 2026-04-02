from __future__ import annotations

import json
from pathlib import Path
import shutil

from app.config import ReportConfig
from app.services.trade_report_service import TradeReportService, generate_daily_trade_report


def test_generate_daily_trade_report_summary_and_exports():
    base_dir = Path("logs/test_trade_report_service_exports")
    if base_dir.exists():
        shutil.rmtree(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    csv_path = base_dir / "report.csv"
    json_path = base_dir / "report.json"
    events = [
        {
            "timestamp": "2026-04-01T09:20:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "BUY",
            "entry_price": 250.0,
            "confidence": 0.82,
            "metadata": {
                "execution_state": "ENTERED",
                "execution_type": "MARKET",
                "trigger_type": "BREAKOUT_EXPANSION_DOWN",
                "market_regime": "EXPANSION_DOWN",
                "breakout_state": "BREAKOUT_DOWN_CONFIRMED",
                "quantity_total": 50,
            },
        },
        {
            "timestamp": "2026-04-01T09:40:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "SELL",
            "current_price": 275.0,
            "exit_reason": "Target 2 hit",
            "metadata": {"execution_state": "CLOSED", "quantity_total": 50},
        },
        {
            "timestamp": "2026-04-01T10:10:00+05:30",
            "strategy_name": "scalp",
            "symbol": "NIFTY07APR22600CE",
            "strike": 22600,
            "option_type": "CE",
            "action": "BUY",
            "entry_price": 120.0,
            "confidence": 0.55,
            "metadata": {
                "execution_state": "ENTERED",
                "trigger_type": "PULLBACK_CONTINUATION_UP",
                "market_regime": "CHOPPY_HIGH_NOISE",
                "time_window_state": "LUNCH_BLOCK",
                "quantity_total": 50,
            },
        },
        {
            "timestamp": "2026-04-01T10:18:00+05:30",
            "strategy_name": "scalp",
            "symbol": "NIFTY07APR22600CE",
            "strike": 22600,
            "option_type": "CE",
            "action": "SELL",
            "current_price": 110.0,
            "exit_reason": "FAILED_BREAKOUT_RISK fast exit",
            "metadata": {"execution_state": "CLOSED", "quantity_total": 50},
        },
    ]

    report = generate_daily_trade_report(
        trade_date="2026-04-01",
        events=events,
        export_csv_path=str(csv_path),
        export_json_path=str(json_path),
        report_config=ReportConfig(default_quantity=50),
    )

    assert report.summary is not None
    assert report.summary.total_trades == 2
    assert report.summary.winning_trades == 1
    assert report.summary.losing_trades == 1
    assert report.summary.gross_pnl == 750.0
    assert report.summary.total_gamma_pnl == 1250.0
    assert report.summary.total_scalp_pnl == -500.0
    assert report.summary.failed_breakout_exits_count == 1
    assert any("Gamma trades outperformed scalp trades today." == item for item in report.diagnostics)
    assert any("FAILED_BREAKOUT exits" in item for item in report.diagnostics)
    assert csv_path.exists()
    assert json_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["summary"]["gross_pnl"] == 750.0
    assert len(payload["trades"]) == 2


def test_service_loads_audit_file_and_produces_deterministic_diagnostics():
    base_dir = Path("logs/test_trade_report_service_load")
    if base_dir.exists():
        shutil.rmtree(base_dir)
    audit_dir = base_dir / "audit"
    report_dir = base_dir / "reports"
    audit_dir.mkdir(parents=True, exist_ok=True)
    records = [
        {
            "timestamp": "2026-04-01T09:30:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "BUY",
            "entry_price": 200.0,
            "confidence": 0.72,
            "metadata": {
                "execution_state": "ENTERED",
                "trigger_type": "BREAKOUT_EXPANSION_DOWN",
                "market_regime": "EXPANSION_DOWN",
                "quantity_total": 50,
            },
        },
        {
            "timestamp": "2026-04-01T09:42:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "SELL",
            "current_price": 190.0,
            "exit_reason": "FAILED_BREAKOUT_RISK fast exit",
            "metadata": {"execution_state": "CLOSED", "quantity_total": 50},
        },
        {
            "timestamp": "2026-04-01T10:00:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22600PE",
            "strike": 22600,
            "option_type": "PE",
            "action": "BUY",
            "entry_price": 180.0,
            "confidence": 0.58,
            "metadata": {
                "execution_state": "ENTERED",
                "trigger_type": "BREAKOUT_EXPANSION_DOWN",
                "market_regime": "CHOPPY_HIGH_NOISE",
                "quantity_total": 50,
            },
        },
        {
            "timestamp": "2026-04-01T10:14:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22600PE",
            "strike": 22600,
            "option_type": "PE",
            "action": "SELL",
            "current_price": 170.0,
            "exit_reason": "FAILED_BREAKOUT_RISK fast exit",
            "metadata": {"execution_state": "CLOSED", "quantity_total": 50},
        },
    ]
    audit_file = audit_dir / "2026-04-01.jsonl"
    audit_file.write_text("\n".join(json.dumps(item) for item in records), encoding="utf-8")

    service = TradeReportService(
        report_config=ReportConfig(default_quantity=50, audit_dir=str(audit_dir), report_dir=str(report_dir), app_log_path=str(base_dir / "missing.log"))
    )
    report = service.generate_daily_trade_report("2026-04-01")

    assert report.summary is not None
    assert report.summary.total_trades == 2
    assert report.summary.failed_breakout_exits_count == 2
    assert any("Many losses came from FAILED_BREAKOUT exits" in item for item in report.diagnostics)
    assert any("Best results came from BREAKOUT_EXPANSION_DOWN." in item for item in report.diagnostics)
