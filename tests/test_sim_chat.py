from app.db import Turn, build_engine, build_session_factory
from tools.sim_chat import context_before, render_dump, run_scenario, sim_messages


def test_simulator_sees_the_character_as_user_and_gets_the_turn_goal():
    msgs = sim_messages("어, 신입.", [("me", "안녕하세요."), ("char", "왔어?")], "커피를 사겠다고 한다")
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[0]["content"] == "어, 신입."
    assert msgs[-1]["content"].startswith("왔어?") and "[이번 턴 목표] 커피를 사겠다고 한다" in msgs[-1]["content"]


def test_scenario_talks_through_the_api_and_logs_every_turn(make_client, fake_client, tmp_path):
    http = make_client(claude=fake_client)
    said = iter(["첫 마디요.", "두 번째요."])
    out = run_scenario(http, lambda msgs: next(said), "t", ["a", "b"], "claude-check-sim-v0-t")
    assert out["turns"] == 2

    engine = build_engine(f"sqlite:///{(tmp_path / 'chat.db').as_posix()}")
    with build_session_factory(engine)() as db:
        turns = db.query(Turn).filter(Turn.session_id == out["session_id"]).order_by(Turn.idx).all()
        assert [(t.role, t.content) for t in turns] == [
            ("user", "첫 마디요."), ("assistant", "왔어?"), ("user", "두 번째요."), ("assistant", "왔어?")]
        text = render_dump(db)
        assert "claude-check-sim-v0-t" in text and "사람의 실사용이 아니다" in text

        message, past = context_before(db, turns[3], limit=20)
        assert message == "두 번째요."
        assert past == [{"role": "user", "content": "첫 마디요."}, {"role": "assistant", "content": "왔어?"}]
    engine.dispose()
