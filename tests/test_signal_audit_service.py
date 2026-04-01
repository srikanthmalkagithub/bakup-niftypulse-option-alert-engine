import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.models.signal import Signal
from app.services.signal_audit_service import SignalAuditService


def test_signal_audit_service_records_jsonl():
    base_dir = Path("logs/test_signal_audit_service")
    if base_dir.exists():
        shutil.rmtree(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    audit = SignalAuditService(str(base_dir))
    signal = Signal(
        strategy_name="gamma",
        symbol="NIFTY07APR22650PE",
        index_name="NSE:NIFTY 50",
        strike=22650,
        option_type="PE",
        entry_price=252.8,
        stop_loss=222.46,
        target_1=303.36,
        target_2=341.28,
        confidence=0.75,
        action="BUY",
        timestamp=datetime(2026, 4, 1, 8, 34, 28, tzinfo=timezone.utc),
        reason="BUY based on gamma checklist score 6/8",
        metadata={"score": 6},
    )

    audit.record(signal)

    payload = json.loads((base_dir / "2026-04-01.jsonl").read_text(encoding="utf-8").strip())
    assert payload["strategy_name"] == "gamma"
    assert payload["action"] == "BUY"
    assert payload["metadata"]["score"] == 6
