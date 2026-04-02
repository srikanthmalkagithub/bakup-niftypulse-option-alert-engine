"""Generate a daily trade analysis report from audit and execution events."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import ReportConfig
from app.services.trade_report_service import (
    TradeReportService,
    default_report_paths,
    default_trade_date,
    report_text_path,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate daily trade analysis report")
    parser.add_argument("--date", default=default_trade_date(), help="Report date in YYYY-MM-DD format")
    parser.add_argument("--input-dir", default="logs/signal_audit", help="Directory containing alert audit JSONL files")
    parser.add_argument("--app-log", default="logs/app.log", help="Application log used for structured backfill")
    parser.add_argument("--output-dir", default="logs/reports", help="Directory to write report outputs")
    parser.add_argument("--stdout-only", action="store_true", help="Print report without writing files")
    parser.add_argument("--export-csv", default=None, help="Optional explicit CSV output path")
    parser.add_argument("--export-json", default=None, help="Optional explicit JSON output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report_config = ReportConfig(
        audit_dir=args.input_dir,
        report_dir=args.output_dir,
        app_log_path=args.app_log,
    )
    service = TradeReportService(report_config=report_config)

    default_csv, default_json = default_report_paths(args.date, args.output_dir)
    csv_path = args.export_csv or str(default_csv)
    json_path = args.export_json or str(default_json)
    report = service.generate_daily_trade_report(
        trade_date=args.date,
        export_csv_path=None if args.stdout_only else csv_path,
        export_json_path=None if args.stdout_only else json_path,
        app_log_path=args.app_log,
    )
    report_text = service.build_text_report(report)
    print(report_text, end="")

    if args.stdout_only:
        return

    output_path = report_text_path(args.date, args.output_dir)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report_text, encoding="utf-8")
    print(f"Saved report to {output_path}")
    print(f"Saved CSV export to {Path(csv_path)}")
    print(f"Saved JSON export to {Path(json_path)}")


if __name__ == "__main__":
    main()
