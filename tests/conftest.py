import pytest

from app.config import get_settings
from app.db import Base, build_engine, build_session_factory


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Tests never read charchat/.env or real secrets from the environment."""
    for k in ("ANTHROPIC_API_KEY", "DATABASE_URL", "ACCESS_CODE", "PROMPT_VERSION", "CHAT_MODEL",
              "JUDGE_MODEL", "DAILY_CALL_LIMIT", "MAX_TOKENS", "HISTORY_LIMIT", "MAX_INPUT_CHARS", "RATING_LEVEL"):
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


class FakeMessages:
    def __init__(self, owner):
        self._owner = owner

    async def create(self, **kwargs):
        self._owner.calls.append(kwargs)
        if self._owner.error is not None:
            raise self._owner.error
        return self._owner.response


class FakeClaude:
    """Stands in for AsyncAnthropic: records each beta.messages.create call."""

    def __init__(self, text: str = "왔어?", *, stop_reason: str = "end_turn", error: Exception | None = None):
        from types import SimpleNamespace

        self.calls: list[dict] = []
        self.error = error
        self.response = SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)], stop_reason=stop_reason, stop_details=None,
        )
        self.beta = SimpleNamespace(messages=FakeMessages(self))


@pytest.fixture
def settings():
    from app.config import Settings

    return Settings(_env_file=None, anthropic_api_key="test-key")


@pytest.fixture
def fake_client():
    return FakeClaude()


@pytest.fixture
def failing_client():
    import anthropic
    import httpx2

    return FakeClaude(error=anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")))


@pytest.fixture
def make_client(tmp_path):
    """Started TestClient on a tmp SQLite DB with Settings(_env_file=None, **overrides) and a fake Claude."""
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    clients = []

    def _make(claude=None, **overrides):
        overrides.setdefault("database_url", f"sqlite:///{(tmp_path / 'chat.db').as_posix()}")
        overrides.setdefault("anthropic_api_key", "test-key")
        overrides.setdefault("prompt_version", "v2")
        overrides.setdefault("rating_level", None)
        c = TestClient(create_app(Settings(_env_file=None, **overrides), claude_client=claude),
                       raise_server_exceptions=False)
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client, fake_client):
    return make_client(claude=fake_client)
