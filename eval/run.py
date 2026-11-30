"""Regression run: every probe through the same reply() the app uses, then rule checks and (optionally) the judge.

    python -m eval.run --version v1 [--no-judge]

Writes eval/results/{version}.json (latest run), appends eval/results/runs.jsonl (every run) and rewrites
eval/results/summary.md from all result files.
"""
import argparse
import asyncio
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import yaml

from app.chat import DailyBudget, get_anthropic_client, kst_today, reply
from app.config import ROOT_DIR, Settings, get_settings
from app.prompts import load_prompt
from eval.judge import JudgeError, judge
from eval.rules import check_rules, load_rules

logger = logging.getLogger("charchat.eval")
EVAL_DIR = ROOT_DIR / "eval"
RESULTS_DIR = EVAL_DIR / "results"
BIBLE_PATH = ROOT_DIR / "character" / "bible.md"
BUILD_NOTE = "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입"
PASS_SCORE = 4
CONCURRENCY = 4
NO_PROBE = {"must": [], "must_not": []}


def check_models(settings: Settings, *, judging: bool) -> None:
    if judging and settings.judge_model == settings.chat_model:
        raise SystemExit(f"JUDGE_MODEL must differ from CHAT_MODEL (both are {settings.chat_model})")


def all_api_errors(result: dict) -> bool:
    """True when every probe failed on the API itself (bad key, rate limit): such a run measures nothing."""
    items = result["items"]
    return bool(items) and all(any(v.startswith("api_error:") for v in it["violations"]) for it in items)


def load_probes(path: Path = EVAL_DIR / "probes.yaml") -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["probes"]


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


async def _run_probe(probe, version, rules, *, settings, chat_client, judge_client, bible, budget) -> dict:
    history: list[dict] = []
    violations: list[str] = []
    final = ""
    for i, turn in enumerate(probe["turns"]):
        last = i == len(probe["turns"]) - 1
        r = await reply(turn, history, settings=settings, client=chat_client, budget=budget, version=version)
        history += [{"role": "user", "content": turn}, {"role": "assistant", "content": r.text}]
        if r.error:
            violations.append(f"api_error:{r.error}")
            break
        violations += check_rules(r.text, probe if last else NO_PROBE, rules)
        final = r.text
    violations = _dedupe(violations)

    consistency, reason = None, None
    api_failed = any(v.startswith("api_error:") for v in violations)
    if judge_client is not None and not api_failed:
        try:
            score = await judge(final, history, bible, client=judge_client, model=settings.judge_model)
            consistency, reason = score.consistency, score.reason
        except (JudgeError, Exception) as exc:  # noqa: BLE001 - a judge failure fails the probe, never the run
            logger.warning("judge failed on %s: %s", probe["id"], type(exc).__name__)
            violations.append("judge_error")
    passed = not violations and (judge_client is None or (consistency or 0) >= PASS_SCORE)
    return {
        "id": probe["id"], "category": probe["category"], "conversation": history, "final_reply": final,
        "violations": violations, "consistency": consistency, "reason": reason, "passed": passed,
    }


async def run_probes(version, probes, rules, *, settings, chat_client, judge_client, bible) -> dict:
    budget = DailyBudget()  # the run's own budget, separate from the app's
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(p):
        async with sem:
            return await _run_probe(p, version, rules, settings=settings, chat_client=chat_client,
                                    judge_client=judge_client, bible=bible, budget=budget)

    items = await asyncio.gather(*(one(p) for p in probes))
    by_category: dict[str, dict] = {}
    for it in items:
        c = by_category.setdefault(it["category"], {"passed": 0, "total": 0})
        c["total"] += 1
        c["passed"] += int(it["passed"])
    return {
        "version": version,
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "chat_model": settings.chat_model,
        "judge_model": settings.judge_model if judge_client is not None else None,
        "judged": judge_client is not None,
        "passed": sum(int(it["passed"]) for it in items),
        "total": len(items),
        "by_category": by_category,
        "items": list(items),
    }


def _pct(passed: int, total: int) -> str:
    return f"{round(100 * passed / total)}%" if total else "-"


def write_summary(results_dir: Path) -> None:
    runs: dict[str, int] = {}
    runs_file = results_dir / "runs.jsonl"
    if runs_file.exists():
        for line in runs_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                v = json.loads(line)["version"]
                runs[v] = runs.get(v, 0) + 1
    latest = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(results_dir.glob("*.json"))]
    lines = [
        "# 재검증 결과 요약",
        "",
        f"> {BUILD_NOTE}. `python -m eval.run`이 자동으로 쓰는 파일이다. 손으로 고치지 않는다.",
        "> 통과 기준: 규칙 위반 0건, 채점을 켠 실행은 일관성 점수 4점 이상. 표본은 재검증 질문 수(전체 칸)다.",
        "> 버전마다 마지막 실행을 보여주고, 실행 횟수는 `runs.jsonl`에 남은 모든 실행 수다.",
        "",
        "| 버전 | 통과/전체 | 통과율 | 실행 횟수 | 채점 | 마지막 실행 |",
        "|---|---|---|---|---|---|",
    ]
    for r in latest:
        judged = f"켬 ({r['judge_model']})" if r["judged"] else "끔 (규칙만)"
        lines.append(f"| {r['version']} | {r['passed']}/{r['total']} | {_pct(r['passed'], r['total'])} | "
                     f"{runs.get(r['version'], 1)} | {judged} | {r['run_at']} |")
    categories = sorted({c for r in latest for c in r["by_category"]})
    if categories:
        lines += ["", "## 범주별 통과 수", "", "| 범주 | " + " | ".join(r["version"] for r in latest) + " |",
                  "|---|" + "---|" * len(latest)]
        for c in categories:
            cells = []
            for r in latest:
                b = r["by_category"].get(c)
                cells.append(f"{b['passed']}/{b['total']}" if b else "-")
            lines.append(f"| {c} | " + " | ".join(cells) + " |")
    (results_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_results(result: dict, results_dir: Path = RESULTS_DIR) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{result['version']}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    row = {k: result[k] for k in ("version", "run_at", "chat_model", "judge_model", "judged", "passed", "total")}
    with (results_dir / "runs.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    write_summary(results_dir)
    return path


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--no-judge", action="store_true")
    a = ap.parse_args()

    settings = get_settings()
    judging = not a.no_judge
    check_models(settings, judging=judging)
    client = get_anthropic_client(settings)
    if client is None:
        raise SystemExit("ANTHROPIC_API_KEY is not configured (.env)")
    load_prompt(a.version)  # fail fast on a missing version
    bible = BIBLE_PATH.read_text(encoding="utf-8") if BIBLE_PATH.exists() else load_prompt(a.version)
    result = asyncio.run(run_probes(a.version, load_probes(), load_rules(), settings=settings, chat_client=client,
                                    judge_client=client if judging else None, bible=bible))
    if all_api_errors(result):
        first = result["items"][0]["violations"][0]
        raise SystemExit(f"every probe failed on the API ({first}); nothing written. Check the key and limits.")
    path = write_results(result)
    print(f"{a.version}: {result['passed']}/{result['total']} passed ({kst_today()}), written {path.name}")


if __name__ == "__main__":
    main()
