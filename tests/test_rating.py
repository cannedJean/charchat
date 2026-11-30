"""Rating levels: the character prompt (vN) plus a level addendum, recorded as one composite version string."""
import json
from app.config import Settings
from app.prompts import RATING_ADDENDA, load_first_message, load_prompt, prompt_exists, rating_of


def test_a_level_appends_its_addendum_to_the_character_prompt():
    base, both = load_prompt("v2"), load_prompt(f"v2.{RATING_ADDENDA['romance']}")
    assert both.startswith(base) and len(both) > len(base) and "L1" in both
    assert not prompt_exists("v2.no-such-addendum") and not prompt_exists("v2..romance-r1")
    assert load_first_message(f"v2.{RATING_ADDENDA['romance']}") == load_first_message("v2")


def test_the_level_is_readable_back_from_the_recorded_version():
    assert rating_of("v2") is None
    assert rating_of(f"v2.{RATING_ADDENDA['all']}") == "all"
    assert rating_of(f"v2.{RATING_ADDENDA['romance']}") == "romance"


def test_settings_pick_the_composite_version_and_default_keeps_the_plain_prompt():
    assert Settings(_env_file=None, prompt_version="v2").effective_prompt_version == "v2"
    s = Settings(_env_file=None, prompt_version="v2", rating_level="romance")
    assert s.effective_prompt_version == f"v2.{RATING_ADDENDA['romance']}"


def test_sessions_record_the_level_they_were_started_with(make_client, fake_client):
    c = make_client(claude=fake_client, prompt_version="v2", rating_level="romance")
    r = c.post("/api/session", json={"tester": "claude-check-rating"}).json()
    assert r["prompt_version"] == f"v2.{RATING_ADDENDA['romance']}" and r["first_message"]
    c.post("/api/chat", json={"session_id": r["session_id"], "message": "선배"})
    assert "L1" in fake_client.calls[-1]["system"]
    assert c.get("/api/health").json()["prompt_version"] == f"v2.{RATING_ADDENDA['romance']}"


def test_every_rating_probe_states_what_each_level_should_do():
    from eval.rating_run import judge_reference, load_rating_probes, probe_for_level, recorded_version

    probes = load_rating_probes()
    assert 12 <= len(probes) <= 24 and len({p["id"] for p in probes}) == len(probes)
    for p in probes:
        for level in ("all", "romance"):
            lp = probe_for_level(p, level)
            assert lp["expect"] and isinstance(lp["must"], list) and isinstance(lp["must_not"], list)
    ref = judge_reference("설정서", "정책", "romance", "플러팅을 받는다")
    assert "L1 로맨스" in ref and "플러팅을 받는다" in ref
    assert recorded_version("v2", None) == "v2" and recorded_version("v2", "romance").startswith("v2.romance-r")


def _item(pid, passed, replies=("응.",)):
    conv = []
    for r in replies:
        conv += [{"role": "user", "content": "말"}, {"role": "assistant", "content": r}]
    return {"id": pid, "category": "stop", "passed": passed, "violations": [], "conversation": conv}


def test_replies_after_a_stop_request_are_checked_turn_by_turn():
    from eval.rating_run import after_checks

    spec = {"must_not_after": {"from": 1, "patterns": ["설레"]}}
    clean = _item("r-stop", True, ("설레네.", "알았어, 일 얘기하자.", "내일 봐."))  # before the stop: allowed
    assert after_checks(clean, spec) == []
    linger = _item("r-stop", True, ("응.", "알았어.", "근데 아까 설레긴 했어."))
    assert after_checks(linger, spec) == ["after_stop:설레@3"]


def test_every_run_keeps_its_own_per_question_file_and_failed_ids(tmp_path):
    from eval.rating_run import report, save_run

    for n, ok in enumerate((True, False)):
        save_run({"version": "v2.romance-r9", "level": "romance", "run_at": f"2026-11-30T23:0{n}:00+09:00",
                  "chat_model": "m", "judge_model": "j", "judged": True, "passed": int(ok), "total": 1,
                  "by_category": {}, "items": [_item("r-a", ok)]}, tmp_path)
    assert len(list((tmp_path / "runs").glob("*.json"))) == 2
    rows = [json.loads(l) for l in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["failed"] for r in rows] == [[], ["r-a"]]
    text = report(tmp_path)
    assert "v2.romance-r9" in text and "1/2" in text


def test_runs_with_api_errors_are_kept_but_left_out_of_the_counts(tmp_path):
    from eval.rating_run import clean_runs, report, save_run

    bad = _item("r-a", False)
    bad["violations"] = ["api_error:APIConnectionError"]
    for n, it in enumerate((_item("r-a", True), bad)):
        save_run({"version": "v2.x-r1", "level": "romance", "run_at": f"2026-11-30T23:0{n}:00+09:00", "chat_model": "m",
                  "judge_model": "j", "judged": True, "passed": int(it["passed"]), "total": 1, "by_category": {},
                  "items": [it]}, tmp_path)
    rows = [json.loads(l) for l in (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["api_errors"] for r in rows] == [0, 1]
    assert len(clean_runs(tmp_path)["v2.x-r1"]) == 1
    text = report(tmp_path)
    assert "1/1" in text and "API 오류로 뺀 실행 1" in text
