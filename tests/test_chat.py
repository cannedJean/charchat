import anthropic
import httpx2
import pytest

from app.chat import BUDGET_TEXT, FALLBACK_TEXT, DailyBudget, reply
from app.prompts import PromptNotFound, load_prompt
from tests.conftest import FakeClaude


async def test_reply_sends_system_prompt_and_history(fake_client, settings):
    r = await reply("뭐해?", [{"role": "user", "content": "안녕"}, {"role": "assistant", "content": "왔어?"}],
                    settings=settings, client=fake_client, budget=DailyBudget(), version="v0-placeholder")
    call = fake_client.calls[0]
    assert call["system"] == load_prompt("v0-placeholder")
    assert call["messages"][-1] == {"role": "user", "content": "뭐해?"}
    assert call["max_tokens"] == settings.max_tokens
    assert call["model"] == settings.chat_model
    assert r.error is None and r.text == "왔어?"


async def test_reply_returns_fallback_on_api_error(failing_client, settings):
    r = await reply("뭐해?", [], settings=settings, client=failing_client, budget=DailyBudget(),
                    version="v0-placeholder")
    assert r.text == FALLBACK_TEXT and r.error


def _status_error(cls, status):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("x", response=httpx2.Response(status, request=req), body=None)


@pytest.mark.parametrize("error", [
    _status_error(anthropic.AuthenticationError, 401),
    _status_error(anthropic.RateLimitError, 429),
    _status_error(anthropic.InternalServerError, 500),
    RuntimeError("unexpected"),
])
async def test_reply_returns_fallback_on_key_limit_and_server_errors(error, settings):
    r = await reply("뭐해?", [], settings=settings, client=FakeClaude(error=error), budget=DailyBudget(),
                    version="v0-placeholder")
    assert r.text == FALLBACK_TEXT and r.error


async def test_reply_returns_fallback_on_refusal_and_without_client(settings):
    refused = await reply("뭐해?", [], settings=settings, client=FakeClaude(stop_reason="refusal"),
                          budget=DailyBudget(), version="v0-placeholder")
    no_client = await reply("뭐해?", [], settings=settings, client=None, budget=DailyBudget(),
                            version="v0-placeholder")
    assert refused.text == FALLBACK_TEXT and refused.error.startswith("refusal")
    assert no_client.text == FALLBACK_TEXT and no_client.error == "no_api_key"


async def test_reply_stops_at_daily_limit(fake_client, settings):
    settings.daily_call_limit = 1
    b = DailyBudget()
    await reply("1", [], settings=settings, client=fake_client, budget=b, version="v0-placeholder")
    r = await reply("2", [], settings=settings, client=fake_client, budget=b, version="v0-placeholder")
    assert r.text == BUDGET_TEXT and len(fake_client.calls) == 1


def test_load_prompt_missing_version_raises():
    with pytest.raises(PromptNotFound):
        load_prompt("v999-none")
    with pytest.raises(PromptNotFound):
        load_prompt("../README")


def test_load_first_message_reads_its_section(tmp_path, monkeypatch):
    from app import prompts

    (tmp_path / "vt.md").write_text("설정 문장.\n\n## 첫 메시지\n\n왔어? 오늘은 늦었네.\n\n## 말투\n\n반말.\n",
                                    encoding="utf-8")
    monkeypatch.setattr(prompts, "PROMPTS_DIR", tmp_path)
    assert prompts.load_first_message("vt") == "왔어? 오늘은 늦었네."
    assert prompts.load_first_message("v0-missing") is None


def test_history_window_keeps_a_long_chat_self_introduction():
    # AI 테스터 대화(2026-11-30): 14턴째에 20턴 창 밖으로 밀려난 자기소개를 캐릭터가 "들은 적 없다"고 부정했다.
    from app.config import Settings

    assert Settings(_env_file=None).history_limit >= 40


def test_token_cap_leaves_room_for_a_thinking_block_before_the_reply():
    # AI 테스터 대화(2026-11-30): between_tools인데도 생각 블록이 300~570토큰을 써서 600 상한에서 답 3건이 문장 중간에 잘렸다.
    from app.config import Settings

    assert Settings(_env_file=None).max_tokens >= 2000


async def test_a_reply_cut_by_the_token_cap_is_logged(settings, caplog):
    r = await reply("뭐해?", [], settings=settings, client=FakeClaude("반쯤 쓰다 만", stop_reason="max_tokens"),
                    budget=DailyBudget())
    assert r.text == "반쯤 쓰다 만" and r.error is None
    assert "max_tokens" in caplog.text
