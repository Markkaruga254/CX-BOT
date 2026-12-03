from app.config import Settings


def test_telegram_agent_is_disabled_by_default():
    settings = Settings(_env_file=None)
    assert settings.telegram_agent_enabled is False


def test_telegram_agent_can_be_explicitly_enabled():
    settings = Settings(_env_file=None, telegram_agent_enabled=True)
    assert settings.telegram_agent_enabled is True
