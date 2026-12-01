from functools import lru_cache
from typing import Literal
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    anthropic_api_key: SecretStr | None = None
    chat_model: str = "claude-sonnet-5-5"
    # Must differ from chat_model (eval refuses to run otherwise).
    judge_model: str = "claude-haiku-5-5"
    prompt_version: str = "v1"
    # None: the plain character prompt (what the deployed app runs). all|romance adds that level's addendum.
    rating_level: Literal["all", "romance", "adult"] | None = None
    database_url: str = "sqlite:///./charchat.db"
    # None: POST /api/session does not check the code.
    access_code: str | None = None
    portfolio_owner: str | None = None  # your own tester name(s), comma separated: counted apart on /portfolio
    # Process-wide Claude calls per KST day; beyond it chat answers with BUDGET_TEXT.
    daily_call_limit: int = 400
    max_tokens: int = 2000  # room for a thinking block; reply length is set by the prompt, not by this cap
    history_limit: int = 40  # turns (user + reply); 20 lost a self-introduction 14 turns into a chat
    max_input_chars: int = 1000
    anthropic_timeout_seconds: float = 30.0

    @property
    def effective_prompt_version(self) -> str:
        """What a new session records: the character prompt plus the level addendum, if a level is set."""
        if self.rating_level is None:
            return self.prompt_version
        from app.prompts import RATING_ADDENDA  # local import: prompts imports config
        return f"{self.prompt_version}.{RATING_ADDENDA[self.rating_level]}"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("anthropic_api_key", mode="before")
    @classmethod
    def _blank_secret_is_unset(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        if isinstance(v, SecretStr) and not v.get_secret_value().strip():
            return None
        return v

    @field_validator("access_code", mode="before")
    @classmethod
    def _blank_code_is_unset(cls, v):
        if isinstance(v, str):
            return v.strip() or None  # a pasted dashboard value with a trailing space must still match
        return v


@lru_cache()
def get_settings() -> Settings:
    return Settings()
