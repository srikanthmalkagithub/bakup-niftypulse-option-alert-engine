from datetime import datetime, timezone

from app.config import AlignmentConfig, ExecutionConfig, RiskConfig, TimeWindowConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.models.signal import Signal
from app.services.execution_service import ExecutionService


def _snapshot(call_price: float = 20.0, put_price: float = 18.0, bid: float | None = None, ask: float | None = None) -> MarketSnapshot:
    now = datetime.now()
    call = OptionQuote("NIFTY30MAR22550CE", call_price, 1200, OHLC(15, 22, 14, 20), quote_time=now, bid_price=bid, ask_price=ask)
    put = OptionQuote("NIFTY30MAR22450PE", put_price, 1100, OHLC(14, 21, 13, 18), quote_time=now, bid_price=bid, ask_price=ask)
    return MarketSnapshot(
        index_name="NSE:NIFTY 50",
        options_exchange="NFO",
        spot=SpotQuote("NSE:NIFTY 50", 22520.0, OHLC(22400.0, 22600.0, 22350.0, 22530.0), quote_time=now),
        call=call,
        put=put,
        all_options={call.symbol: call, put.symbol: put},
    )


def _service() -> ExecutionService:
    return ExecutionService(ExecutionConfig(), RiskConfig(), AlignmentConfig(), TimeWindowConfig())


def _entry_signal(strategy: str = "gamma", trigger_type: str = "BREAKOUT_EXPANSION_UP", trigger_stage: str = "CONFIRMED", **metadata_overrides) -> Signal:
    metadata = {
        "trigger_type": trigger_type,
        "trigger_stage": trigger_stage,
        "trigger_persistence_confirmed": trigger_stage == "CONFIRMED",
        "breakout_persistence_count": 2,
        "reward_to_risk": 2.0,
        "premium_expansion_pct": 0.08,
        "alignment_ok": True,
        "quantity_total": 2,
        "max_premium_chase_pct": 0.22 if strategy == "gamma" else 0.18,
        "direction": "CE",
    }
    metadata.update(metadata_overrides)
    symbol = "NIFTY30MAR22550CE"
    return Signal(
        strategy_name=strategy,
        symbol=symbol,
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.82,
        action="BUY",
        timestamp=datetime.now(timezone.utc),
        reason="entry",
        metadata=metadata,
    )


def test_spread_and_slippage_blocking():
    service = _service()
    signal = _entry_signal()
    result = service.process_entry(signal, _snapshot(bid=18.5, ask=21.5), datetime.now())

    assert result.action in {"WAIT", "NO TRADE"}
    assert result.metadata["final_action"] in {"DELAY", "SKIP"}
    assert "spread" in result.reason.lower() or "slippage" in result.reason.lower()


def test_cooldown_blocking():
    service = _service()
    loss_signal = Signal(
        strategy_name="gamma",
        symbol="NIFTY30MAR22550CE",
        index_name="NSE:NIFTY 50",
        strike=22550,
        option_type="CE",
        entry_price=20.0,
        stop_loss=18.0,
        target_1=24.0,
        target_2=28.0,
        confidence=0.8,
        action="SELL",
        reason="Stop loss hit",
        metadata={"pnl_pct": -1.2, "breakout_state": "BREAKOUT_UP_CONFIRMED", "direction": "CE"},
    )
    service.register_exit(loss_signal, datetime.now())
    result = service.process_entry(_entry_signal(), _snapshot(bid=19.9, ask=20.1), datetime.now())

    assert result.action in {"WAIT", "NO TRADE"}
    assert "cooldown" in result.reason.lower()


def test_persistence_based_entry_blocking():
    service = _service()
    signal = _entry_signal(breakout_persistence_count=0, trigger_persistence_confirmed=False)
    result = service.process_entry(signal, _snapshot(bid=19.9, ask=20.1), datetime.now())

    assert result.action == "WAIT"
    assert "persistence" in result.reason.lower()


def test_limit_vs_market_selection():
    service = _service()
    market_result = service.process_entry(
        _entry_signal(strategy="gamma", trigger_type="BREAKOUT_EXPANSION_UP", trigger_stage="CONFIRMED"),
        _snapshot(bid=19.95, ask=20.05),
        datetime.now(),
    )
    limit_result = service.process_entry(
        _entry_signal(strategy="scalp", trigger_type="PULLBACK_CONTINUATION_UP", trigger_stage="CONFIRMED"),
        _snapshot(bid=19.95, ask=20.05),
        datetime.now(),
    )

    assert market_result.metadata["execution_type"] == "MARKET"
    assert limit_result.metadata["execution_type"] == "LIMIT"


def test_partial_fill_handling():
    service = _service()
    signal = _entry_signal(mock_fill_ratio=0.5)
    result = service.process_entry(signal, _snapshot(bid=19.95, ask=20.05), datetime.now())

    assert result.action == "WAIT"
    assert result.metadata["execution_state"] == "ENTRY_PENDING"
    assert result.metadata["quantity_remaining"] > 0


def test_duplicate_entry_prevention():
    service = _service()
    first = service.process_entry(_entry_signal(), _snapshot(bid=19.95, ask=20.05), datetime.now())
    second = service.process_entry(_entry_signal(), _snapshot(bid=19.95, ask=20.05), datetime.now())

    assert first.action == "BUY"
    assert second.action in {"WAIT", "NO TRADE"}
    assert "duplicate" in second.reason.lower() or "prevented" in second.reason.lower()
