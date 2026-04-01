from __future__ import annotations

import json
import subprocess
import sys
import shutil
from pathlib import Path


def _write_record(path: Path, payload: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload) + "\n")


def test_daily_report_generates_strategy_sections():
    base_dir = Path("logs/test_daily_report")
    if base_dir.exists():
        shutil.rmtree(base_dir)
    audit_dir = base_dir / "audit"
    report_dir = base_dir / "reports"
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_file = audit_dir / "2026-04-01.jsonl"

    _write_record(
        audit_file,
        {
            "timestamp": "2026-04-01T09:20:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "action": "BUY",
            "entry_price": 250.0,
            "current_price": None,
            "partial_exit_percent": None,
        },
    )
    _write_record(
        audit_file,
        {
            "timestamp": "2026-04-01T09:40:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "action": "SELL",
            "entry_price": 250.0,
            "current_price": 265.0,
            "partial_exit_percent": None,
        },
    )
    _write_record(
        audit_file,
        {
            "timestamp": "2026-04-01T10:00:00+05:30",
            "strategy_name": "scalp",
            "symbol": "-",
            "action": "WAIT",
            "entry_price": None,
            "current_price": None,
            "partial_exit_percent": None,
        },
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/daily_report.py",
            "--date",
            "2026-04-01",
            "--input-dir",
            str(audit_dir),
            "--app-log",
            str(base_dir / "missing_app.log"),
            "--output-dir",
            str(report_dir),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
    )

    report_text = (report_dir / "daily_report_2026-04-01.txt").read_text(encoding="utf-8")
    assert "GAMMA" in report_text
    assert "SCALP" in report_text
    assert "Closed Trades: 1" in report_text
    assert "Realized PnL % Total: 6.00" in report_text
    assert "Saved report to" in result.stdout


def test_daily_report_backfills_from_app_log():
    base_dir = Path("logs/test_daily_report_backfill")
    if base_dir.exists():
        shutil.rmtree(base_dir)
    audit_dir = base_dir / "audit"
    report_dir = base_dir / "reports"
    audit_dir.mkdir(parents=True, exist_ok=True)
    app_log = base_dir / "app.log"
    app_log.write_text(
        "\n".join(
            [
                "2026-04-01 14:04:28 | INFO | app.services.exit_service | Opened gamma position for NIFTY2640722650PE at 252.80",
                "2026-04-01 14:04:28 | INFO | app.services.signal_service | DecisionTrace | strategy=gamma market=OPEN freshness=Fresh (0s old) active=False entry=BUY exit=SKIPPED final=BUY reason=BUY based on gamma checklist score 6/8 sent=True suppressed=",
                "2026-04-01 14:04:29 | INFO | app.services.telegram_service | Telegram alert delivered for gamma",
                "2026-04-01 14:10:36 | INFO | app.services.signal_service | DecisionTrace | strategy=gamma market=OPEN freshness=Fresh (0s old) active=True entry=SKIPPED exit=SELL final=SELL reason=Gamma momentum stalled sent=True suppressed=",
                "2026-04-01 14:10:37 | INFO | app.services.telegram_service | Telegram alert delivered for gamma",
                "2026-04-01 14:38:17 | INFO | app.services.exit_service | Opened scalp position for NIFTY2640722600PE at 251.35",
                "2026-04-01 14:38:18 | INFO | app.services.signal_service | DecisionTrace | strategy=scalp market=OPEN freshness=Fresh (0s old) active=False entry=BUY exit=SKIPPED final=BUY reason=PE setup score 4/6, bearish bias aligned, premium in range sent=True suppressed=",
                "2026-04-01 14:38:19 | INFO | app.services.telegram_service | Telegram alert delivered for scalp",
                "2026-04-01 14:44:24 | INFO | app.services.signal_service | DecisionTrace | strategy=scalp market=OPEN freshness=Fresh (0s old) active=True entry=SKIPPED exit=SELL final=SELL reason=Momentum stalled for too many cycles sent=True suppressed=",
                "2026-04-01 14:44:25 | INFO | app.services.telegram_service | Telegram alert delivered for scalp",
            ]
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "scripts/daily_report.py",
            "--date",
            "2026-04-01",
            "--input-dir",
            str(audit_dir),
            "--app-log",
            str(app_log),
            "--output-dir",
            str(report_dir),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        capture_output=True,
        text=True,
    )

    report_text = (report_dir / "daily_report_2026-04-01.txt").read_text(encoding="utf-8")
    assert "Action Counts: BUY=1, HOLD=0, SELL=1, WAIT=0, NO TRADE=0" in report_text
    assert "Closed Trades: 1" in report_text
    assert "Incomplete" in report_text
    assert "Saved report to" in result.stdout
