import asyncio

import pytest

from app.config import Settings, settings
from app import main


@pytest.mark.parametrize("secret", ["", "   ", "change-me-in-production", "short", "a" * 31])
def test_rejects_missing_placeholder_or_short_secret(secret):
    config = Settings()
    config.jwt_secret_key = secret
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY") as error:
        config.validate_security()
    if secret and secret.strip():
        assert secret not in str(error.value)


def test_accepts_configured_secret():
    config = Settings()
    config.jwt_secret_key = "test-secret-with-at-least-32-bytes-long"
    config.validate_security()


def test_startup_checks_security_before_database_migrations(monkeypatch):
    monkeypatch.setattr(settings, "jwt_secret_key", "change-me-in-production")
    migrated = []
    monkeypatch.setattr(main, "run_migrations", lambda: migrated.append(True))

    async def start():
        async with main.lifespan(main.app):
            pytest.fail("insecure application started")

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        asyncio.run(start())
    assert not migrated
