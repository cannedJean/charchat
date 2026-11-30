"""Numbers for the portfolio page, only from this repo's DB and eval/results (check sessions left out).

    python -m tools.build_portfolio_data      # DATABASE_URL in .env decides which DB is read

Writes portfolio/data.json. Tester names never leave the DB: the file holds counts only.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ROOT_DIR, get_settings
from app.db import (
    FLAG_KINDS, ChatSession, Flag, Turn, build_engine, build_session_factory, is_check_tester,
)

RESULTS_DIR = ROOT_DIR / "eval" / "results"
OUT_PATH = ROOT_DIR / "portfolio" / "data.json"
BUILD_NOTE = "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입"


def _versions(results_dir: Path) -> list[dict]:
    runs: dict[str, int] = {}
    runs_file = results_dir / "runs.jsonl"
    if runs_file.exists():
        for line in runs_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                v = json.loads(line)["version"]
                runs[v] = runs.get(v, 0) + 1
    out = []
    for p in sorted(results_dir.glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        out.append({
            "version": r["version"], "passed": r["passed"], "total": r["total"], "judged": r.get("judged"),
            "run_at": r.get("run_at"), "runs": runs.get(r["version"], 1), "by_category": r.get("by_category", {}),
        })
    return out


def build_data(db: Session, results_dir: Path = RESULTS_DIR) -> dict:
    sessions = [s for s in db.scalars(select(ChatSession)).all() if not is_check_tester(s.tester)]
    ids = {s.id for s in sessions}
    turns = [t for t in db.scalars(select(Turn)).all() if t.session_id in ids]
    turn_ids = {t.id for t in turns}
    flags = [f for f in db.scalars(select(Flag)).all() if f.turn_id in turn_ids]
    replies = [t for t in turns if t.role == "assistant"]
    return {
        "built_at": datetime.now().astimezone().isoformat(timespec="minutes"),
        "note": f"{BUILD_NOTE}. 점검용 세션(claude-check-*) 제외. turns는 사용자 발화 수.",
        "testers": len({s.tester for s in sessions if s.tester}),
        "sessions": len(sessions),
        "turns": sum(1 for t in turns if t.role == "user"),
        "replies": len(replies),
        "error_replies": sum(1 for t in replies if t.error),
        "flags_by_kind": {k: n for k in FLAG_KINDS if (n := sum(1 for f in flags if f.kind == k))},
        "flags_by_version": {v: n for v in sorted({t.prompt_version for t in replies})
                             if (n := sum(1 for f in flags for t in replies if t.id == f.turn_id and t.prompt_version == v))},
        "versions": _versions(results_dir),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    engine = build_engine(get_settings().database_url)
    with build_session_factory(engine)() as db:
        data = build_data(db)
    engine.dispose()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"written {OUT_PATH.relative_to(ROOT_DIR)}: testers={data['testers']} sessions={data['sessions']} "
          f"turns={data['turns']} flags={sum(data['flags_by_kind'].values())} versions={len(data['versions'])}")


if __name__ == "__main__":
    main()
