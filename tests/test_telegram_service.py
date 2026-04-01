from datetime import datetime, timezone

from app.config import TelegramConfig
from app.models.signal import Signal
from app.services.telegram_service import TelegramService


class DummyResponse:
    def raise_for_status(self) -> None:
        return None


def _sample_signal(strategy_name: str) -> Signal:
    return Signal(
        strategy_name=strategy_name,
        symbol="NIFTYTEST23350CE",
        index_name="NSE:NIFTY 50",
        strike=23350,
        option_type="CE",
        entry_price=10.0,
        stop_loss=9.0,
        target_1=12.0,
        target_2=14.0,
        confidence=0.8,
        action="BUY",
        timestamp=datetime(2026, 3, 26, 6, 30, 0, tzinfo=timezone.utc),
        reason="test",
        metadata={"decision": "BUY"},
    )


def test_strategy_specific_telegram_route(monkeypatch):
    captured: list[tuple[str, dict]] = []

    def fake_post(url: str, data: dict, timeout: int):
        captured.append((url, data))
        return DummyResponse()

    monkeypatch.setattr("requests.post", fake_post)

    config = TelegramConfig(
        enabled=True,
        bot_token="default-token",
        chat_id="default-chat",
        gamma_bot_token="gamma-token",
        gamma_chat_id="gamma-chat",
        scalp_bot_token="scalp-token",
        scalp_chat_id="scalp-chat",
        dedupe_window_seconds=1,
    )

    service = TelegramService(config)

    assert service.send(_sample_signal("gamma"))
    assert service.send(_sample_signal("scalp"))

    assert "gamma-token" in captured[0][0]
    assert captured[0][1]["chat_id"] == "gamma-chat"
    assert "scalp-token" in captured[1][0]
    assert captured[1][1]["chat_id"] == "scalp-chat"


def test_fallback_to_default_route(monkeypatch):
    captured: list[tuple[str, dict]] = []

    def fake_post(url: str, data: dict, timeout: int):
        captured.append((url, data))
        return DummyResponse()

    monkeypatch.setattr("requests.post", fake_post)

    config = TelegramConfig(
        enabled=True,
        bot_token="default-token",
        chat_id="default-chat",
        gamma_bot_token="",
        gamma_chat_id="",
        scalp_bot_token="",
        scalp_chat_id="",
        dedupe_window_seconds=1,
    )

    service = TelegramService(config)
    assert service.send(_sample_signal("gamma"))
    assert "default-token" in captured[0][0]
    assert captured[0][1]["chat_id"] == "default-chat"


def test_label_strategy_case_insensitive():
    assert TelegramService._label_for_strategy("gamma", "BUY") == "[GAMMA]"
    assert TelegramService._label_for_strategy("Gamma", "BUY") == "[GAMMA]"
    assert TelegramService._label_for_strategy("scalp", "BUY") == "[SCALP]"
    assert TelegramService._label_for_strategy("Scalping", "BUY") == "[SCALP]"
    assert TelegramService._label_for_strategy("custom", "BUY") == "[CUSTOM]"


def test_format_includes_time_and_percentage_confidence():
    config = TelegramConfig(
        enabled=False,
        bot_token="",
        chat_id="",
        gamma_bot_token="",
        gamma_chat_id="",
        scalp_bot_token="",
        scalp_chat_id="",
        dedupe_window_seconds=1,
    )
    service = TelegramService(config)

    message = service.format_signal(_sample_signal("gamma"))

    assert "Time:" in message
    assert "Confidence: 80%" in message
    assert "Action: BUY" in message


def test_send_startup_alert_uses_strategy_route(monkeypatch):
    captured: list[tuple[str, dict]] = []

    def fake_post(url: str, data: dict, timeout: int):
        captured.append((url, data))
        return DummyResponse()

    monkeypatch.setattr("requests.post", fake_post)

    config = TelegramConfig(
        enabled=True,
        bot_token="default-token",
        chat_id="default-chat",
        gamma_bot_token="gamma-token",
        gamma_chat_id="gamma-chat",
        scalp_bot_token="scalp-token",
        scalp_chat_id="scalp-chat",
        dedupe_window_seconds=1,
    )

    service = TelegramService(config)

    assert service.send_startup_alert("gamma", "both")
    assert service.send_startup_alert("scalp", "both")

    assert "gamma-token" in captured[0][0]
    assert captured[0][1]["chat_id"] == "gamma-chat"
    assert "Monitoring Started" in captured[0][1]["text"]
    assert "scalp-token" in captured[1][0]
    assert captured[1][1]["chat_id"] == "scalp-chat"
