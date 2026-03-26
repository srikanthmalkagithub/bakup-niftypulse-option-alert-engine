from datetime import datetime, timezone

from app.models.position import Position
from app.services.state_store import StateStore


def test_state_store_round_trip(tmp_path):
    store = StateStore(str(tmp_path / "state.json"))

    positions = {
        "gamma": Position(
            strategy_name="gamma",
            symbol="NIFTY30MAR22550CE",
            strike=22550,
            option_type="CE",
            entry_price=20.0,
            current_price=21.0,
            stop_loss=18.0,
            target_1=24.0,
            target_2=27.0,
            trailing_stop=19.0,
            quantity=1,
            entry_time=datetime.now(timezone.utc),
            status="OPEN",
            highest_price_after_entry=21.0,
        )
    }
    recent_exits = {
        "scalp": {
            "timestamp": datetime.now(timezone.utc),
            "price": 12.5,
            "symbol": "NIFTY30MAR22450PE",
        }
    }

    store.save(positions, recent_exits)
    loaded_positions, loaded_exits = store.load()

    assert "gamma" in loaded_positions
    assert loaded_positions["gamma"].symbol == "NIFTY30MAR22550CE"
    assert "scalp" in loaded_exits
    assert loaded_exits["scalp"]["price"] == 12.5
