"""Character reply: one Claude call per user message, with a daily call budget and a prepared fallback."""
import logging
import threading
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import anthropic
from anthropic import AsyncAnthropic

from app.config import Settings
from app.prompts import load_prompt

logger = logging.getLogger("charchat.chat")

FALLBACK_TEXT = "지금은 대답하기가 어려워요. 잠시 뒤에 다시 말을 걸어 주세요."
BUDGET_TEXT = "오늘 준비된 대화가 모두 끝났어요. 내일 다시 만나요."
FALLBACK_BETA = "server-side-fallback-2026-07-01"
KST = ZoneInfo("Asia/Seoul")


def kst_today() -> date:
    return datetime.now(KST).date()


@dataclass
class ChatResult:
    text: str
    error: str | None = None


class DailyBudget:
    """Process-wide count of Claude calls per KST day."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._day: date | None = None
        self._used = 0

    def try_spend(self, limit: int) -> bool:
        with self._lock:
            today = kst_today()
            if self._day != today:
                self._day, self._used = today, 0
            if self._used >= limit:
                return False
            self._used += 1
            return True


@lru_cache(maxsize=4)
def _build_client(api_key: str, timeout: float) -> AsyncAnthropic:
    return AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=0)


def get_anthropic_client(settings: Settings) -> AsyncAnthropic | None:
    """Cached per (key, timeout); None when ANTHROPIC_API_KEY is not configured."""
    if settings.anthropic_api_key is None:
        return None
    return _build_client(settings.anthropic_api_key.get_secret_value(), settings.anthropic_timeout_seconds)


def _clean_history(history: list[dict]) -> list[dict]:
    """Start with a user turn and alternate roles (the API rejects a leading assistant turn)."""
    out: list[dict] = []
    for m in history:
        if not out and m["role"] != "user":
            continue
        if out and out[-1]["role"] == m["role"]:
            out[-1]["content"] += "\n" + m["content"]
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _thinking_for(model: str) -> dict:
    # Chat replies are short: no extended thinking. between_tools is Sonnet 5.5's thinking-off setting.
    if model.startswith("claude-sonnet-5-5"):
        return {"thinking": {"type": "between_tools"}}
    return {}


def _answer_text(response) -> str:
    return "".join(
        getattr(b, "text", "") or "" for b in (response.content or []) if getattr(b, "type", None) == "text"
    ).strip()


async def reply(
    message: str,
    history: list[dict],
    *,
    settings: Settings,
    client,
    budget: DailyBudget,
    version: str | None = None,
) -> ChatResult:
    system = load_prompt(version or settings.effective_prompt_version)
    if client is None:
        logger.warning("chat: ANTHROPIC_API_KEY is not configured")
        return ChatResult(FALLBACK_TEXT, "no_api_key")
    if not budget.try_spend(settings.daily_call_limit):
        logger.warning("chat daily limit reached (%s)", settings.daily_call_limit)
        return ChatResult(BUDGET_TEXT, "daily_limit")

    messages = _clean_history(history)
    if messages and messages[-1]["role"] == "user":  # keep roles alternating
        messages[-1]["content"] += "\n" + message
    else:
        messages.append({"role": "user", "content": message})
    try:
        response = await client.beta.messages.create(
            model=settings.chat_model,
            max_tokens=settings.max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": "low"},
            betas=[FALLBACK_BETA],
            fallbacks="default",
            **_thinking_for(settings.chat_model),
        )
    except anthropic.APIStatusError as exc:  # 401/400 key or credit problems, RateLimitError, 5xx
        logger.warning("chat upstream status error: %s status=%s", type(exc).__name__, exc.status_code)
        return ChatResult(FALLBACK_TEXT, f"{type(exc).__name__}:{exc.status_code}")
    except anthropic.APIError as exc:  # connection errors and timeouts included
        logger.warning("chat upstream error: %s", type(exc).__name__)
        return ChatResult(FALLBACK_TEXT, type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 - last resort: the chat answers with the fallback, never a 500
        logger.error("chat unexpected error calling Claude: %s", type(exc).__name__)  # type only, never the key
        return ChatResult(FALLBACK_TEXT, type(exc).__name__)

    if response.stop_reason == "refusal":
        category = getattr(getattr(response, "stop_details", None), "category", None)
        logger.warning("chat refusal category=%s", category)
        return ChatResult(FALLBACK_TEXT, f"refusal:{category}")
    text = _answer_text(response)
    if not text:
        logger.warning("chat empty answer stop_reason=%s", response.stop_reason)
        return ChatResult(FALLBACK_TEXT, f"empty:{response.stop_reason}")
    if response.stop_reason == "max_tokens":
        logger.warning("chat reply cut by max_tokens (%s)", settings.max_tokens)
    return ChatResult(text)
