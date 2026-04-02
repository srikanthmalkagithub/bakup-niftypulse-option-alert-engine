from __future__ import annotations

from app.services.trade_reconstruction_service import TradeReconstructionService


def _events() -> list[dict]:
    return [
        {
            "timestamp": "2026-04-01T09:20:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "BUY",
            "entry_price": 250.0,
            "confidence": 0.81,
            "metadata": {
                "execution_state": "ENTERED",
                "execution_type": "MARKET",
                "trigger_type": "BREAKOUT_EXPANSION_DOWN",
                "market_regime": "EXPANSION_DOWN",
                "breakout_state": "BREAKOUT_DOWN_CONFIRMED",
                "time_window_state": "LATE_DAY_GAMMA",
                "quantity_total": 50,
            },
        },
        {
            "timestamp": "2026-04-01T09:32:00+05:30",
            "strategy_name": "gamma",
            "symbol": "NIFTY07APR22650PE",
            "strike": 22650,
            "option_type": "PE",
            "action": "SELL",
            "current_price": 265.0,
            "partial_exit_percent": 40.0,
            "exit_reason": "Target 1 hit - partial booked",
            "metadata": {
                "execution_state": "RUNNER_ACTIVE",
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
            "metadata": {
                "execution_state": "CLOSED",
                "quantity_total": 50,
            },
        },
    ]


def test_reconstructs_partial_exit_trade_with_weighted_pnl():
    service = TradeReconstructionService(default_quantity=50)
    normalized, warnings = service.normalize_events(_events())
    trades, reconstruction_warnings = service.reconstruct("2026-04-01", normalized)

    assert not warnings
    assert not reconstruction_warnings
    assert len(trades) == 1
    trade = trades[0]
    assert trade.quantity_total == 50
    assert trade.quantity_closed == 50
    assert len(trade.child_exits) == 2
    assert trade.exit_price_weighted == 271.0
    assert trade.realized_pnl == 1050.0
    assert trade.pnl_pct == 8.4
    assert trade.status == "WIN"


def test_duplicate_alert_suppression_does_not_duplicate_trade():
    service = TradeReconstructionService(default_quantity=50)
    raw_events = _events() + [_events()[0]]
    normalized, _ = service.normalize_events(raw_events)
    trades, _ = service.reconstruct("2026-04-01", normalized)
    assert len(trades) == 1


def test_unmatched_buy_is_flagged_and_missing_quantity_uses_default():
    service = TradeReconstructionService(default_quantity=75)
    normalized, warnings = service.normalize_events(
        [
            {
                "timestamp": "2026-04-01T10:00:00+05:30",
                "strategy_name": "scalp",
                "symbol": "NIFTY07APR22600CE",
                "strike": 22600,
                "option_type": "CE",
                "action": "BUY",
                "entry_price": 120.0,
                "confidence": 0.66,
                "metadata": {"execution_state": "ENTERED"},
            }
        ]
    )
    trades, _ = service.reconstruct("2026-04-01", normalized)

    assert warnings
    assert len(trades) == 1
    assert trades[0].status == "UNMATCHED"
    assert trades[0].quantity_total == 75
    assert "default_quantity_used" in trades[0].notes


def test_forced_close_is_marked_correctly():
    service = TradeReconstructionService(default_quantity=50)
    normalized, _ = service.normalize_events(
        [
            {
                "timestamp": "2026-04-01T15:00:00+05:30",
                "strategy_name": "scalp",
                "symbol": "NIFTY07APR22600CE",
                "strike": 22600,
                "option_type": "CE",
                "action": "BUY",
                "entry_price": 100.0,
                "metadata": {"execution_state": "ENTERED", "quantity_total": 50},
            },
            {
                "timestamp": "2026-04-01T15:21:00+05:30",
                "strategy_name": "scalp",
                "symbol": "NIFTY07APR22600CE",
                "strike": 22600,
                "option_type": "CE",
                "action": "SELL",
                "current_price": 95.0,
                "exit_reason": "End-of-session forced exit",
                "metadata": {"execution_state": "CLOSED", "quantity_total": 50},
            },
        ]
    )
    trades, _ = service.reconstruct("2026-04-01", normalized)
    assert trades[0].status == "FORCE_CLOSED"
