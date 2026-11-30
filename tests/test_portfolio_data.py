import json

from app.db import add_flag, create_session, log_turn
from tools.build_portfolio_data import build_data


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
