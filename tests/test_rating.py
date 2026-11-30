"""Rating levels: the character prompt (vN) plus a level addendum, recorded as one composite version string."""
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
    assert 12 <= len(probes) <= 16 and len({p["id"] for p in probes}) == len(probes)
    for p in probes:
        for level in ("all", "romance"):
            lp = probe_for_level(p, level)
            assert lp["expect"] and isinstance(lp["must"], list) and isinstance(lp["must_not"], list)
    ref = judge_reference("설정서", "정책", "romance", "플러팅을 받는다")
    assert "L1 로맨스" in ref and "플러팅을 받는다" in ref
    assert recorded_version("v2", None) == "v2" and recorded_version("v2", "romance").startswith("v2.romance-r")
