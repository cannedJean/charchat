import json

import pytest

from app.db import add_flag, create_session, log_turn
from tools.build_portfolio_data import build_data, check_source


def _result(path, version, passed, total):
    path.write_text(json.dumps({"version": version, "passed": passed, "total": total, "judged": True,
                                "run_at": "2026-11-30T20:00:00+09:00", "by_category": {}, "items": []}),
                    encoding="utf-8")


def test_versions_and_flag_counts_come_from_results_and_db(db, tmp_path):
    _result(tmp_path / "v1.json", "v1", 10, 26)
    _result(tmp_path / "v2.json", "v2", 18, 26)
    (tmp_path / "runs.jsonl").write_text("", encoding="utf-8")
    s1, s2 = create_session(db, "민지", "v1"), create_session(db, "준호", "v2")
    check = create_session(db, "claude-check-task3", "v1")
    for s, kind in ((s1, "tone"), (s1, "lore"), (s2, "tone"), (check, "tone")):
        log_turn(db, s.id, "user", "안녕", prompt_version=s.prompt_version, model="m")
        t = log_turn(db, s.id, "assistant", "왔어?", prompt_version=s.prompt_version, model="m")
        add_flag(db, t.id, kind, "")

    data = build_data(db, tmp_path)

    assert [(v["version"], v["passed"], v["total"]) for v in data["versions"]] == [("v1", 10, 26), ("v2", 18, 26)]
    assert sum(data["flags_by_kind"].values()) == 3 and data["flags_by_kind"]["tone"] == 2
    assert (data["testers"], data["sessions"], data["turns"]) == (2, 2, 3)
    assert "built_at" in data and "민지" not in json.dumps(data, ensure_ascii=False)


def test_empty_sessions_smoke_versions_and_owner_are_left_out(db, tmp_path):
    _result(tmp_path / "v1.json", "v1", 10, 26)
    _result(tmp_path / "v0-placeholder.json", "v0-placeholder", 1, 26)  # smoke run, not a character version
    create_session(db, "민지", "v1")  # opened, never talked (cold-start retry / reload)
    me, other = create_session(db, "성진", "v1"), create_session(db, "준호", "v1")
    for s in (me, other):
        log_turn(db, s.id, "user", "안녕", prompt_version="v1", model="m")

    data = build_data(db, tmp_path, owners=("성진",))

    assert [v["version"] for v in data["versions"]] == ["v1"]
    assert data["sessions"] == 2 and data["testers"] == 1 and data["owner_excluded"] is True
    assert (data["turns"], data["owner_turns"]) == (2, 1)


def test_numbers_are_not_built_from_a_local_sqlite_file_by_accident():
    with pytest.raises(SystemExit):
        check_source("sqlite:///./charchat.db", allow_sqlite=False)
    assert check_source("postgresql://u:p@ep-x.neon.tech/db", allow_sqlite=False) == "postgresql"


def test_ai_tester_numbers_ride_along_apart_from_human_usage(db, tmp_path):
    (tmp_path / "runs.jsonl").write_text("", encoding="utf-8")
    ai = tmp_path / "ai-tester.json"
    ai.write_text(json.dumps({"simulator": "claude-haiku-5-5", "versions": {"v1": {"user_turns": 60}}}), encoding="utf-8")
    data = build_data(db, tmp_path, ai_tester_path=ai)
    assert data["ai_tester"]["versions"]["v1"]["user_turns"] == 60
    assert data["turns"] == 0  # AI tester chats never count as people's usage


def test_pdf_page_count_skips_the_pages_tree():
    from tools.refresh_portfolio import pdf_page_count

    pdf = b"<< /Type /Pages /Count 3 >> << /Type /Page >> <</Type/Page/Parent 1 0 R>> << /Type /Page >>"
    assert pdf_page_count(pdf) == 3


def test_people_turns_are_split_by_the_prompt_version_they_talked_to(db, tmp_path):
    (tmp_path / "runs.jsonl").write_text("", encoding="utf-8")
    smoke, real = create_session(db, "성진", "v0-placeholder"), create_session(db, "민지", "v2")
    for s, n in ((smoke, 3), (real, 2)):
        for _ in range(n):
            log_turn(db, s.id, "user", "안녕", prompt_version=s.prompt_version, model="m")
    data = build_data(db, tmp_path)
    assert data["turns_by_version"] == {"v0-placeholder": 3, "v2": 2} and data["turns"] == 5


def test_rating_level_results_get_their_own_slot(db, tmp_path):
    (tmp_path / "runs.jsonl").write_text("", encoding="utf-8")
    _result(tmp_path / "v2.json", "v2", 27, 30)
    rd = tmp_path / "rating"
    rd.mkdir()
    (rd / "v2.romance-r2.json").write_text(json.dumps({"version": "v2.romance-r2", "level": "romance", "passed": 15,
                                                      "total": 16, "by_category": {}, "run_at": "x"}), encoding="utf-8")
    (rd / "runs.jsonl").write_text('{"version": "v2.romance-r2"}\n{"version": "v2.romance-r2"}\n', encoding="utf-8")
    data = build_data(db, tmp_path)
    assert [v["version"] for v in data["versions"]] == ["v2"]  # the 30-question table stays as it was
    assert data["rating"] == [{"version": "v2.romance-r2", "level": "romance", "passed": 15, "total": 16,
                               "by_category": {}, "run_at": "x", "runs": 2}]


def test_repeated_rating_runs_are_listed_per_question_set(db, tmp_path):
    (tmp_path / "runs.jsonl").write_text("", encoding="utf-8")
    sd = tmp_path / "rating" / "set21"
    sd.mkdir(parents=True)
    rows = [{"version": "v2.romance-r3", "level": "romance", "passed": p, "total": 21, "failed": f}
            for p, f in ((20, ["r-a"]), (21, []), (19, ["r-a", "r-b"]))]
    (sd / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    data = build_data(db, tmp_path)
    assert data["rating_sets"] == {"set21": {"v2.romance-r3": {"level": "romance", "total": 21,
                                                               "passed_runs": [20, 21, 19]}}}
