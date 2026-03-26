from app.config import load_config


def test_load_config_success(monkeypatch):
    monkeypatch.setenv("KITE_API_KEY", "demo_key")
    monkeypatch.setenv("KITE_ACCESS_TOKEN", "demo_token")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "telegram_token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    monkeypatch.setenv("RUN_MODE", "both")

    config = load_config()

    assert config.market.api_key == "demo_key"
    assert config.market.access_token == "demo_token"
    assert config.telegram.chat_id == "12345"
    assert config.runtime.mode == "both"


def test_load_config_missing_required(monkeypatch):
    monkeypatch.setenv("KITE_API_KEY", "")
    monkeypatch.setenv("KITE_ACCESS_TOKEN", "")
    monkeypatch.setenv("TELEGRAM_ENABLED", "false")

    try:
        load_config()
    except ValueError as exc:
        assert "KITE_API_KEY" in str(exc)
    else:
        raise AssertionError("Expected ValueError for missing required env")
