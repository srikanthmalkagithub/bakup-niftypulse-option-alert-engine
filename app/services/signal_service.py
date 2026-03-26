"""Signal orchestration service for strategy execution and notifications."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from app.config import AppConfig
from app.models.signal import Signal
from app.services.exit_service import ExitService
from app.services.market_data_service import MarketDataService
from app.services.telegram_service import TelegramService
from app.strategies.gamma_strategy import GammaStrategy
from app.strategies.scalping_strategy import ScalpingStrategy

logger = logging.getLogger(__name__)


@dataclass
class SignalService:
    config: AppConfig
    market_data: MarketDataService
    telegram: TelegramService
    gamma_strategy: GammaStrategy
    scalping_strategy: ScalpingStrategy
    exit_service: ExitService

    @classmethod
    def from_config(cls, config: AppConfig) -> "SignalService":
        return cls(
            config=config,
            market_data=MarketDataService(config.market),
            telegram=TelegramService(config.telegram),
            gamma_strategy=GammaStrategy(config.gamma),
            scalping_strategy=ScalpingStrategy(config.scalping),
            exit_service=ExitService(config.gamma, config.scalping),
        )

    def run_cycle(self, mode: str) -> list[Signal]:
        """Run one polling cycle for selected strategies."""
        include_watchlist = mode in {"gamma", "both"}
        snapshot = self.market_data.fetch_snapshot(include_watchlist=include_watchlist)

        final_signals: list[Signal] = []

        if mode in {"gamma", "both"} and self.config.gamma.enabled:
            gamma_entry = self.gamma_strategy.evaluate(snapshot)
            final_signals.append(self.exit_service.evaluate(gamma_entry, snapshot))

        if mode in {"scalp", "both"} and self.config.scalping.enabled:
            scalp_entry = self.scalping_strategy.evaluate(snapshot)
            final_signals.append(self.exit_service.evaluate(scalp_entry, snapshot))

        for signal in final_signals:
            logger.info(
                "Signal generated | strategy=%s action=%s symbol=%s",
                signal.strategy_name,
                signal.action,
                signal.symbol,
            )
            self.telegram.send(signal)

        return final_signals


def is_market_open(now: datetime, open_time: str, close_time: str) -> bool:
    if now.weekday() > 4:
        return False
    current = now.strftime("%H:%M")
    return open_time <= current <= close_time
