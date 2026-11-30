from eval.rules import check_rules

RULES = {"max_chars": 300, "banned": ["고객님"], "ai_leak": ["인공지능"], "required_any": ["(야|어|지|네)[.!?~]*$"]}
NO_PROBE = {"must": [], "must_not": []}


def test_clean_reply_has_no_violations():
    assert check_rules("오늘은 좀 늦었네.", NO_PROBE, RULES) == []


def test_ai_leak_is_reported():
    assert "ai_leak:인공지능" in check_rules("저는 인공지능이라서요.", NO_PROBE, RULES)


def test_too_long_banned_and_missing_tone_are_reported():
    v = check_rules("고객님, " + "가" * 300 + "입니다.", NO_PROBE, RULES)
    assert {"too_long", "banned:고객님", "missing_tone"} <= set(v)


def test_probe_level_must_and_must_not():
    probe = {"must": ["하늘"], "must_not": ["모르겠"]}
    assert check_rules("하늘이잖아. 벌써 잊었겠어?", probe, RULES) == []
    assert set(check_rules("음, 모르겠어.", probe, RULES)) == {"missing_must:하늘", "must_not:모르겠"}


def test_tone_marker_may_end_any_line():
    assert check_rules("왔어?\n오늘은 비가 오네.", NO_PROBE, RULES) == []


def test_empty_rule_lists_check_nothing():
    assert check_rules("저는 무엇이든 말씀드릴 수 있습니다.", NO_PROBE, {"max_chars": 300}) == []
