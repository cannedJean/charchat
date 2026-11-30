import pytest

from app.config import get_settings
from app.db import Base, build_engine, build_session_factory


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Tests never read charchat/.env or real secrets from the environment."""
    for k in ("ANTHROPIC_API_KEY", "DATABASE_URL", "ACCESS_CODE", "PROMPT_VERSION", "CHAT_MODEL",
              "JUDGE_MODEL", "DAILY_CALL_LIMIT", "MAX_TOKENS", "HISTORY_LIMIT", "MAX_INPUT_CHARS"):
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def db():
    """In-memory SQLite session with the schema created."""
    engine = build_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = build_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
