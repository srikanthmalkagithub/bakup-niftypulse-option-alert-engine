import json
from pathlib import Path

from app.config import AppConfig, GammaConfig, MarketConfig, RuntimeConfig, ScalpingConfig, StreamConfig, TelegramConfig
from app.services.decision_engine import DecisionEngine
from app.services.exit_service import ExitService
from app.services.replay_service import ReplayService
from app.services.signal_audit_service import SignalAuditService
from app.services.signal_service import SignalService
from app.services.state_store import StateStore
from app.services.telegram_service import TelegramService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy


class DummyMarketDataService:
    def fetch_snapshot(self, include_watchlist: bool = False):
        raise RuntimeError("Not used in replay test")


def _service(base_dir: Path) -> SignalService:
    config = AppConfig(
        market=MarketConfig("kite", "x", "y", "NSE:NIFTY 50", "NFO", "30MAR", 50, 3),
        telegram=TelegramConfig(False, "", "", "", "", "", "", 180),
        runtime=RuntimeConfig(60, "09:15", "15:30", "Asia/Kolkata", "both", "INFO", "logs/app.log", 180, False),
        stream=StreamConfig(False, 1000, 2000, 3, 3, 5, 1, 30, True, True),
        gamma=GammaConfig(True, 6, 4, 5, 20, 0.2, 0.35, 0.12, 0.1, 45, 4, 0.4, 0.4, 0.12, 0.0015, 15, 0.05),
        scalping=ScalpingConfig(True, 8, 25, 0.2, 0.1, 2.0, 0.08, 12, 3, 0.03, 0.0015, 0.03, 8, 0.03),
    )
    exit_service = ExitService(config.gamma, config.scalping)
    decision_engine = DecisionEngine(config, exit_service, GammaStrategy(config.gamma), ScalpingStrategy(config.scalping))

    return SignalService(
        config=config,
        market_data=DummyMarketDataService(),
        telegram=TelegramService(config.telegram),
        gamma_strategy=decision_engine.gamma_strategy,
        scalping_strategy=decision_engine.scalping_strategy,
        exit_service=exit_service,
        decision_engine=decision_engine,
        state_store=StateStore(str(base_dir / "state.json")),
        signal_audit=SignalAuditService(str(base_dir / "signal_audit")),
    )


def test_replay_basic_execution():
    base_dir = Path("logs/test_replay_service")
    base_dir.mkdir(parents=True, exist_ok=True)
    replay_file = base_dir / "replay.json"
    replay_file.write_text(
        json.dumps([
            {
                "timestamp": "2026-03-25 10:00:00",
                "index_name": "NSE:NIFTY 50",
                "spot_last_price": 22520,
                "spot_open": 22400,
                "spot_high": 22600,
                "spot_low": 22350,
                "spot_close": 22530,
                "call_symbol": "NIFTY30MAR22550CE",
                "call_last_price": 20,
                "call_oi": 1000,
                "put_symbol": "NIFTY30MAR22450PE",
                "put_last_price": 18,
                "put_oi": 900,
            }
        ]),
        encoding="utf-8",
    )

    service = _service(base_dir)
    replay = ReplayService(service)

    outcomes = replay.run(str(replay_file), mode="both")

    assert len(outcomes) == 1
    assert len(outcomes[0][1]) == 2
