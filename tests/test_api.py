import logging

from sqlalchemy import select

from app.db import Turn
from tests.conftest import FakeClaude


def _start(client, tester="claude-check-pytest", code=None) -> str:
    r = client.post("/api/session", json={"code": code, "tester": tester})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def test_health_reports_prompt_version(client):
    assert client.get("/api/health").json() == {
        "ok": True, "prompt_version": "v0-placeholder", "prompt_found": True, "db": "sqlite",
    }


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


def _break_db(c, tmp_path):
    from app.db import build_engine, build_session_factory

    broken = f"sqlite:///{(tmp_path / 'missing-dir' / 'x.db').as_posix()}"  # cannot be opened
    c.app.state.session_factory = build_session_factory(build_engine(broken))


def test_chat_still_answers_when_logging_fails(make_client, fake_client, tmp_path, caplog):
    c = make_client(claude=fake_client)
    sid = _start(c)
    _break_db(c, tmp_path)  # Neon falls asleep after the session started
    with caplog.at_level(logging.WARNING, logger="charchat.api"):
        r = c.post("/api/chat", json={"session_id": sid, "message": "안녕"})
    assert r.status_code == 200 and r.json()["text"] == "왔어?" and r.json()["turn_id"] is None
    assert any("db" in rec.getMessage().lower() for rec in caplog.records)


def test_db_down_and_unknown_session_gets_notice_without_api_call(make_client, fake_client, tmp_path):
    from app.chat import FALLBACK_TEXT

    c = make_client(claude=fake_client)
    _break_db(c, tmp_path)
    r = c.post("/api/chat", json={"session_id": "never-issued", "message": "안녕"})
    assert r.status_code == 200 and r.json()["text"] == FALLBACK_TEXT and r.json()["fallback"] is True
    assert fake_client.calls == []  # the access-code gate cannot be skipped during an outage


def test_db_session_is_released_while_claude_answers(make_client):
    seen = []
    made = []

    class Probe(FakeClaude):
        pass

    probe = Probe()
    original = probe.beta.messages.create

    async def create(**kwargs):
        seen.append([s.in_transaction() for s in made])
        return await original(**kwargs)

    probe.beta.messages.create = create
    c = make_client(claude=probe)
    real = c.app.state.session_factory

    def factory():
        s = real()
        made.append(s)
        return s

    c.app.state.session_factory = factory
    sid = _start(c)
    assert c.post("/api/chat", json={"session_id": sid, "message": "안녕"}).json()["turn_id"] is not None
    assert seen and not any(any(flags) for flags in seen)  # no pooled connection pinned during the call


def test_missing_prompt_version_blocks_session_start(make_client, fake_client):
    c = make_client(claude=fake_client, prompt_version="v404")
    assert c.get("/api/health").json()["prompt_found"] is False
    assert c.post("/api/session", json={"code": None, "tester": "claude-check-x"}).status_code == 503
    with c.app.state.session_factory() as db:
        assert db.scalars(select(Turn)).all() == []


def test_access_code_ignores_surrounding_spaces_in_settings(make_client, fake_client):
    c = make_client(claude=fake_client, access_code=" tteok \n")
    assert c.post("/api/session", json={"code": "tteok", "tester": "x"}).status_code == 200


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


def _flag(c, sid, turn_id, kind="tone", note=""):
    return c.post("/api/flag", json={"session_id": sid, "turn_id": turn_id, "kind": kind, "note": note})


def test_flag_records_and_rejects_unknown_kind(client):
    sid = _start(client)
    turn_id = client.post("/api/chat", json={"session_id": sid, "message": "안녕"}).json()["turn_id"]
    assert _flag(client, sid, turn_id, "tone", "딱딱함").status_code == 204
    assert _flag(client, sid, turn_id, "weird").status_code == 422
    assert _flag(client, sid, 99999).status_code == 404


def test_flag_from_another_session_is_404(client):
    a, b = _start(client, "claude-check-a"), _start(client, "claude-check-b")
    turn_id = client.post("/api/chat", json={"session_id": a, "message": "안녕"}).json()["turn_id"]
    assert _flag(client, b, turn_id).status_code == 404
    assert client.post("/api/flag", json={"turn_id": turn_id, "kind": "tone", "note": ""}).status_code == 422


def test_flagging_one_turn_twice_keeps_one_flag(client):
    from app.db import Flag

    sid = _start(client)
    turn_id = client.post("/api/chat", json={"session_id": sid, "message": "안녕"}).json()["turn_id"]
    assert _flag(client, sid, turn_id, "tone", "첫 표시").status_code == 204
    assert _flag(client, sid, turn_id, "lore", "다시 누름").status_code == 204  # retry after a slow network
    with client.app.state.session_factory() as db:
        flags = db.scalars(select(Flag)).all()
    assert [(f.kind, f.note) for f in flags] == [("lore", "다시 누름")]


def test_fallback_reply_cannot_be_flagged(make_client, failing_client):
    c = make_client(claude=failing_client)
    sid = _start(c)
    turn_id = c.post("/api/chat", json={"session_id": sid, "message": "안녕"}).json()["turn_id"]
    assert _flag(c, sid, turn_id).status_code == 422


def test_index_page_is_served_with_build_note(client):
    r = client.get("/")
    assert r.status_code == 200 and "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입" in r.text


def test_portfolio_page_and_live_numbers_are_served(client):
    # 공개 포트폴리오: 배포된 앱이 /portfolio/ 로 페이지를, /portfolio/data.json 으로 DB의 실시간 숫자를 낸다.
    for tester, msg in (("민지", "안녕"), ("claude-check-shot", "점검")):
        sid = _start(client, tester=tester)
        client.post("/api/chat", json={"session_id": sid, "message": msg})
    _start(client, tester="말없이 닫음")

    page = client.get("/portfolio/")
    assert page.status_code == 200 and "캐릭터" in page.text
    data = client.get("/portfolio/data.json").json()
    assert (data["sessions"], data["turns"], data["testers"]) == (1, 1, 1)
    assert "민지" not in str(data) and data["source"].endswith("(live)")
    assert data["deployed_version"] == "v0-placeholder"
    assert data["deployed_prompt"] == "v0-placeholder"  # no rating level set in tests
    assert client.get("/portfolio", follow_redirects=False).status_code in (307, 308)
