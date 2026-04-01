"""Telegram service with formatting, dedupe, and resilient sending."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Tuple

import requests

from app.config import TelegramConfig
from app.models.signal import Signal

logger = logging.getLogger(__name__)


@dataclass
class TelegramService:
    config: TelegramConfig
    _last_sent: Dict[Tuple[str, str, str], float] = field(default_factory=dict)

    def _send_text(self, strategy_name: str, text: str, success_label: str) -> bool:
        if not self.config.enabled:
            logger.info("Telegram disabled; skipping %s for %s", success_label.lower(), strategy_name)
            return False

        bot_token, chat_id = self._route_for_strategy(strategy_name)
        if not bot_token or not chat_id:
            logger.error("No Telegram route configured for strategy=%s", strategy_name)
            return False

        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": text,
        }

        try:
            response = requests.post(url, data=payload, timeout=10)
            response.raise_for_status()
            logger.info("%s delivered for %s", success_label, strategy_name)
            return True
        except requests.RequestException as exc:
            logger.error("%s failed for %s: %s", success_label, strategy_name, exc)
            return False

    def _signature(self, signal: Signal) -> Tuple[str, str, str]:
        return (
            signal.strategy_name,
            signal.action,
            signal.symbol,
        )

    def should_send(self, signal: Signal) -> bool:
        signature = self._signature(signal)
        now_ts = time.time()

        previous = self._last_sent.get(signature)
        if previous and now_ts - previous < self.config.dedupe_window_seconds:
            return False

        self._last_sent[signature] = now_ts
        return True

    def _route_for_strategy(self, strategy_name: str) -> tuple[str, str]:
        normalized = (strategy_name or "").strip().lower()

        if normalized == "gamma" and self.config.gamma_bot_token and self.config.gamma_chat_id:
            return self.config.gamma_bot_token, self.config.gamma_chat_id

        if normalized in {"scalp", "scalping"} and self.config.scalp_bot_token and self.config.scalp_chat_id:
            return self.config.scalp_bot_token, self.config.scalp_chat_id

        return self.config.bot_token, self.config.chat_id

    @staticmethod
    def _label_for_strategy(strategy_name: str, action: str) -> str:
        normalized = (strategy_name or "").strip().lower()
        base = "GAMMA" if normalized == "gamma" else "SCALP" if normalized in {"scalp", "scalping"} else (
            (strategy_name or "ALERT").strip().upper()
        )

        if action == "SELL":
            return f"[{base} EXIT]"
        if action == "HOLD":
            return f"[{base} HOLD]"
        return f"[{base}]"

    def format_signal(self, signal: Signal) -> str:
        label = self._label_for_strategy(signal.strategy_name, signal.action)
        time_str = signal.timestamp.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        confidence_pct = max(0.0, min(100.0, signal.confidence * 100))

        lines = [
            f"{label} Nifty Alert",
            "",
            f"Time: {time_str}",
            f"Action: {signal.action}",
            f"Index: {signal.index_name}",
            f"Option: {signal.symbol}",
            f"Confidence: {confidence_pct:.0f}%",
        ]

        if signal.entry_price is not None:
            lines.append(f"Entry: {signal.entry_price:.2f}")

        if signal.current_price is not None:
            lines.append(f"Current: {signal.current_price:.2f}")

        if signal.unrealized_pnl is not None:
            lines.append(f"PnL: {signal.unrealized_pnl:+.2f}%")

        expiry_date = signal.metadata.get("expiry_date")
        if expiry_date:
            lines.append(f"Actual Expiry: {expiry_date}")

        if signal.stop_loss is not None:
            lines.append(f"Stop Loss: {signal.stop_loss:.2f}")
        if signal.trailing_stop is not None:
            lines.append(f"Trailing Stop: {signal.trailing_stop:.2f}")
        if signal.target_1 is not None:
            lines.append(f"Target 1: {signal.target_1:.2f}")
        if signal.target_2 is not None:
            lines.append(f"Target 2: {signal.target_2:.2f}")

        if signal.partial_exit_percent is not None:
            lines.append(f"Partial Exit: {signal.partial_exit_percent:.0f}%")

        lines.extend(["", f"Reason: {signal.exit_reason or signal.reason}"])

        score = signal.metadata.get("score")
        if score is not None:
            lines.append(f"Score: {score}/8")

        if not expiry_date:
            ce_exp = signal.metadata.get("ce_expiry_date")
            pe_exp = signal.metadata.get("pe_expiry_date")
            if ce_exp or pe_exp:
                lines.append("Expiry Map:")
                if ce_exp:
                    lines.append(f"CE: {ce_exp}")
                if pe_exp:
                    lines.append(f"PE: {pe_exp}")

        return "\n".join(lines)

    def format_startup_message(self, strategy_name: str, mode: str) -> str:
        label = self._label_for_strategy(strategy_name, "START")
        time_str = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        normalized_strategy = (strategy_name or "").strip().lower()

        lines = [
            f"{label} Monitoring Started",
            "",
            f"Time: {time_str}",
            f"Run Mode: {mode}",
            f"Strategy: {normalized_strategy}",
            "Status: Live monitoring is now active.",
        ]
        return "\n".join(lines)

    def send_startup_alert(self, strategy_name: str, mode: str) -> bool:
        return self._send_text(
            strategy_name,
            self.format_startup_message(strategy_name, mode),
            "Telegram startup alert",
        )

    def send(self, signal: Signal) -> bool:
        if not self.config.enabled:
            logger.info("Telegram disabled; skipping alert for %s", signal.strategy_name)
            return False

        if not self.should_send(signal):
            logger.info("Duplicate alert skipped for %s", signal.strategy_name)
            return False

        return self._send_text(signal.strategy_name, self.format_signal(signal), "Telegram alert")
