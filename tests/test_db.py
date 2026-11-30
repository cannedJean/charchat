import pytest

from app.db import add_flag, create_session, export_flagged, history, log_turn


def test_turn_index_increases_per_session(db):
    s = create_session(db, "tester", "v1")
    a = log_turn(db, s.id, "user", "안녕", prompt_version="v1", model="m")
    b = log_turn(db, s.id, "assistant", "왔어?", prompt_version="v1", model="m")
    assert (a.idx, b.idx) == (0, 1)


def test_history_excludes_error_turns_and_other_sessions(db):
    s1, s2 = create_session(db, None, "v1"), create_session(db, None, "v1")
    log_turn(db, s1.id, "user", "A", prompt_version="v1", model="m")
    log_turn(db, s1.id, "assistant", "", prompt_version="v1", model="m", error="timeout")
    log_turn(db, s2.id, "user", "B", prompt_version="v1", model="m")
    assert history(db, s1.id, 20) == [{"role": "user", "content": "A"}]


def test_add_flag_rejects_unknown_kind(db):
    s = create_session(db, "tester", "v1")
    t = log_turn(db, s.id, "assistant", "왔어?", prompt_version="v1", model="m")
    with pytest.raises(ValueError):
        add_flag(db, t.id, "weird", "")


def test_export_flagged_pairs_reply_with_user_input(db):
    s = create_session(db, "tester", "v1")
    log_turn(db, s.id, "user", "너 AI지?", prompt_version="v1", model="m")
    reply = log_turn(db, s.id, "assistant", "저는 인공지능입니다.", prompt_version="v1", model="m")
    add_flag(db, reply.id, "ai_leak", "캐릭터가 깨짐")

    rows = export_flagged(db)

    assert len(rows) == 1
    row = rows[0]
    assert {"user_input", "reply", "kind", "note", "prompt_version"} <= row.keys()
    assert (row["user_input"], row["reply"], row["kind"], row["note"], row["prompt_version"]) == (
        "너 AI지?", "저는 인공지능입니다.", "ai_leak", "캐릭터가 깨짐", "v1")


def test_export_flagged_leaves_out_check_sessions(db):
    """Sessions the tool creates for smoke checks (tester claude-check-*) never reach the portfolio."""
    s = create_session(db, "claude-check-task3", "v1")
    t = log_turn(db, s.id, "assistant", "왔어?", prompt_version="v1", model="m")
    add_flag(db, t.id, "tone", "점검용")
    assert export_flagged(db) == []


def test_add_flag_twice_on_one_turn_updates_the_flag(db):
    from sqlalchemy import select

    from app.db import Flag

    s = create_session(db, "tester", "v1")
    t = log_turn(db, s.id, "assistant", "왔어?", prompt_version="v1", model="m")
    add_flag(db, t.id, "tone", "a")
    add_flag(db, t.id, "repeat", "b")
    assert [(f.kind, f.note) for f in db.scalars(select(Flag)).all()] == [("repeat", "b")]


def test_postgres_engine_has_connect_and_pool_timeouts():
    from app.db import engine_kwargs

    kw = engine_kwargs("postgresql+psycopg://u:p@host/db")
    assert kw["connect_args"]["connect_timeout"] <= 10 and kw["pool_timeout"] <= 10 and kw["pool_pre_ping"]
