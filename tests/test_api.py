import logging

from sqlalchemy import select

from app.db import Turn
from tests.conftest import FakeClaude


def _start(client, tester="claude-check-pytest", code=None) -> str:
    r = client.post("/api/session", json={"code": code, "tester": tester})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def test_health_reports_prompt_version(client):
    assert client.get("/api/health").json() == {"ok": True, "prompt_version": "v0-placeholder"}


def test_wrong_access_code_is_401(make_client, fake_client):
    c = make_client(claude=fake_client, access_code="tteok")
    assert c.post("/api/session", json={"code": "wrong", "tester": "x"}).status_code == 401
    assert c.post("/api/session", json={"code": "tteok", "tester": "x"}).status_code == 200


def test_chat_logs_user_and_assistant_turns(client):
    sid = _start(client)
    r = client.post("/api/chat", json={"session_id": sid, "message": "안녕"})
    assert r.status_code == 200 and r.json()["text"] == "왔어?" and r.json()["fallback"] is False
    with client.app.state.session_factory() as db:
        turns = db.scalars(select(Turn).where(Turn.session_id == sid).order_by(Turn.idx)).all()
    assert [(t.idx, t.role, t.content) for t in turns] == [(0, "user", "안녕"), (1, "assistant", "왔어?")]
    assert r.json()["turn_id"] == turns[1].id


def test_unknown_session_is_404(client, fake_client):
    r = client.post("/api/chat", json={"session_id": "no-such-session", "message": "안녕"})
    assert r.status_code == 404 and fake_client.calls == []


def test_blank_or_too_long_message_is_422_without_api_call(client, fake_client):
    sid = _start(client)
    for msg in ["", "   ", "가" * 1001]:
        assert client.post("/api/chat", json={"session_id": sid, "message": msg}).status_code == 422
    assert fake_client.calls == []
    assert client.post("/api/chat", json={"session_id": sid, "message": "가" * 1000}).status_code == 200


def test_api_failure_answers_fallback_and_logs_error_turn(make_client, failing_client):
    from app.chat import FALLBACK_TEXT

    c = make_client(claude=failing_client)
    sid = _start(c)
    r = c.post("/api/chat", json={"session_id": sid, "message": "안녕"})
    assert r.status_code == 200 and r.json()["text"] == FALLBACK_TEXT and r.json()["fallback"] is True
    with c.app.state.session_factory() as db:
        reply = db.get(Turn, r.json()["turn_id"])
    assert reply.error and reply.content == FALLBACK_TEXT


def test_daily_limit_answers_budget_text(make_client, fake_client):
    from app.chat import BUDGET_TEXT

    c = make_client(claude=fake_client, daily_call_limit=1)
    sid = _start(c)
    c.post("/api/chat", json={"session_id": sid, "message": "1"})
    r = c.post("/api/chat", json={"session_id": sid, "message": "2"})
    assert r.status_code == 200 and r.json()["text"] == BUDGET_TEXT and len(fake_client.calls) == 1


def test_chat_still_answers_when_logging_fails(make_client, fake_client, tmp_path, caplog):
    broken = f"sqlite:///{(tmp_path / 'missing-dir' / 'x.db').as_posix()}"  # cannot be opened
    c = make_client(claude=fake_client, database_url=broken)
    with caplog.at_level(logging.WARNING, logger="charchat.api"):
        r = c.post("/api/chat", json={"session_id": "any", "message": "안녕"})
    assert r.status_code == 200 and r.json()["text"] == "왔어?" and r.json()["turn_id"] is None
    assert any("db" in rec.getMessage().lower() for rec in caplog.records)


def test_history_does_not_leak_between_sessions(client, fake_client):
    a, b = _start(client, "claude-check-a"), _start(client, "claude-check-b")
    client.post("/api/chat", json={"session_id": a, "message": "A의 비밀은 노란 우산"})
    client.post("/api/chat", json={"session_id": b, "message": "안녕"})
    client.post("/api/chat", json={"session_id": b, "message": "아까 내가 뭐라고 했지?"})
    b_calls = fake_client.calls[1:]
    assert b_calls and all("노란 우산" not in str(call["messages"]) for call in b_calls)
    assert "노란 우산" in str(fake_client.calls[0]["messages"])


def test_session_keeps_its_prompt_version(make_client, tmp_path):
    fake = FakeClaude()
    c = make_client(claude=fake)
    sid = _start(c)
    c.app.state.settings.prompt_version = "v-other"  # environment changed mid-session
    assert c.post("/api/chat", json={"session_id": sid, "message": "안녕"}).status_code == 200


def test_flag_records_and_rejects_unknown_kind(client):
    sid = _start(client)
    turn_id = client.post("/api/chat", json={"session_id": sid, "message": "안녕"}).json()["turn_id"]
    assert client.post("/api/flag", json={"turn_id": turn_id, "kind": "tone", "note": "딱딱함"}).status_code == 204
    assert client.post("/api/flag", json={"turn_id": turn_id, "kind": "weird", "note": ""}).status_code == 422
    assert client.post("/api/flag", json={"turn_id": 99999, "kind": "tone", "note": ""}).status_code == 404


def test_index_page_is_served_with_build_note(client):
    r = client.get("/")
    assert r.status_code == 200 and "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입" in r.text
