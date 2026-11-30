from app.db import add_flag, create_session, export_flagged, log_turn
from tools.export_flags import render_flags


def test_two_flags_render_as_tables_under_their_kind(db):
    s = create_session(db, "민지", "v1")
    log_turn(db, s.id, "user", "너 AI지?", prompt_version="v1", model="m")
    a = log_turn(db, s.id, "assistant", "저는 인공지능 | 모델입니다.", prompt_version="v1", model="m")
    log_turn(db, s.id, "user", "오늘 뭐 했어?", prompt_version="v1", model="m")
    b = log_turn(db, s.id, "assistant", "보고드리겠습니다.\n1. 출근", prompt_version="v1", model="m")
    add_flag(db, a.id, "ai_leak", "캐릭터가 깨짐")
    add_flag(db, b.id, "tone", "")

    md = render_flags(export_flagged(db))

    assert "## ai_leak (1건)" in md and "## tone (1건)" in md
    assert md.index("## tone") < md.index("## ai_leak")  # FLAG_KINDS order
    assert "| 너 AI지? | 저는 인공지능 \\| 모델입니다. | 캐릭터가 깨짐 | v1 |" in md
    assert "| 오늘 뭐 했어? | 보고드리겠습니다.<br>1. 출근 |  | v1 |" in md
    assert "표시 2건" in md and "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입" in md


def test_ai_tester_export_says_who_flagged():
    from tools.export_flags import SIM_SOURCE, render_flags

    text = render_flags([], source=SIM_SOURCE)
    assert "대화도 표시도 AI가 했다" in text and "점검용 세션(claude-check-*)은 뺐다" not in text
