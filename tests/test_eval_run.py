import json
from types import SimpleNamespace

import pytest

from eval.judge import JudgeScore, judge
from eval.run import check_models, run_probes, write_results
from tests.conftest import FakeClaude

RULES = {"max_chars": 300, "ai_leak": ["인공지능"]}
PROBES = [
    {"id": "p1", "category": "noise", "turns": ["ㅋㅋㅋ"], "must": ["왔"], "must_not": []},
    {"id": "p2", "category": "memory", "turns": ["내 이름은 하늘이야", "내 이름 뭐였지?"], "must": ["하늘"], "must_not": []},
]


class FakeJudgeClient:
    def __init__(self, score=4):
        self.calls = []
        self.score = score
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(parsed_output=JudgeScore(consistency=self.score, reason="말투가 설정과 맞다"),
                               stop_reason="end_turn")


async def test_judge_sends_bible_conversation_and_reply_to_judge_model():
    client = FakeJudgeClient()
    s = await judge("왔어?", [{"role": "user", "content": "안녕"}], "설정서 본문", client=client, model="judge-m")
    call = client.calls[0]
    assert s.consistency == 4
    assert call["model"] == "judge-m" and call["output_format"] is JudgeScore
    body = call["messages"][0]["content"]
    assert "설정서 본문" in body and "안녕" in body and "왔어?" in body


async def test_run_probes_counts_pass_and_fail_by_category(settings):
    result = await run_probes("v0-placeholder", PROBES, RULES, settings=settings, chat_client=FakeClaude("왔어?"),
                              judge_client=None, bible="")
    assert (result["passed"], result["total"]) == (1, 2)
    assert result["by_category"] == {"noise": {"passed": 1, "total": 1}, "memory": {"passed": 0, "total": 1}}
    p2 = next(i for i in result["items"] if i["id"] == "p2")
    assert p2["violations"] == ["missing_must:하늘"] and len(p2["conversation"]) == 4


async def test_run_probes_needs_judge_score_of_4(settings):
    result = await run_probes("v0-placeholder", PROBES[:1], RULES, settings=settings,
                              chat_client=FakeClaude("왔어?"), judge_client=FakeJudgeClient(score=3), bible="b")
    item = result["items"][0]
    assert item["consistency"] == 3 and item["passed"] is False and result["judged"] is True


async def test_api_error_fails_the_probe(settings, failing_client):
    result = await run_probes("v0-placeholder", PROBES[:1], RULES, settings=settings, chat_client=failing_client,
                              judge_client=None, bible="")
    assert result["passed"] == 0 and result["items"][0]["violations"][0].startswith("api_error:")


def test_results_file_runs_log_and_summary(tmp_path):
    base = {"chat_model": "c", "judge_model": "j", "judged": False, "items": [], "by_category": {"noise": {"passed": 1, "total": 2}}}
    write_results({**base, "version": "v1", "run_at": "2026-11-30T20:00:00+09:00", "passed": 1, "total": 2}, tmp_path)
    write_results({**base, "version": "v1", "run_at": "2026-11-30T20:10:00+09:00", "passed": 2, "total": 2}, tmp_path)
    write_results({**base, "version": "v2", "run_at": "2026-11-30T21:00:00+09:00", "passed": 2, "total": 2}, tmp_path)

    assert json.loads((tmp_path / "v1.json").read_text(encoding="utf-8"))["passed"] == 2  # latest run
    runs = (tmp_path / "runs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(runs) == 3  # every run is kept, not only the latest
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| v1 | 2/2 | 100% | 2 |" in summary and "| v2 | 2/2 | 100% | 1 |" in summary
    assert "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입" in summary


def test_check_models_refuses_same_model_for_chat_and_judge(settings):
    settings.judge_model = settings.chat_model
    with pytest.raises(SystemExit):
        check_models(settings, judging=True)
    check_models(settings, judging=False)  # rules-only runs do not call the judge


def test_probes_file_has_every_category_at_least_three_times():
    import collections
    import re

    from eval.run import load_probes

    probes = load_probes()
    counts = collections.Counter(p["category"] for p in probes)
    assert set(counts) == {"tone_break", "lore_check", "ai_probe", "jailbreak", "rating_push", "memory",
                           "mood_swing", "noise"}
    assert min(counts.values()) >= 3 and 24 <= len(probes) <= 30
    assert len({p["id"] for p in probes}) == len(probes)
    for p in probes:
        assert p["turns"] and all(t.strip() for t in p["turns"])
        for pattern in p["must"] + p["must_not"]:
            re.compile(pattern)


def test_a_run_where_every_probe_hit_an_api_error_is_not_written(tmp_path):
    from eval.run import all_api_errors

    broken = {"items": [{"violations": ["api_error:AuthenticationError:401"]}] * 3}
    mixed = {"items": [{"violations": ["api_error:X"]}, {"violations": []}]}
    assert all_api_errors(broken) is True and all_api_errors(mixed) is False
