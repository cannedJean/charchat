"""Numbers for the portfolio page, only from this repo's DB and eval/results (check sessions left out).

    python -m tools.build_portfolio_data --owner <내 테스터 이름>     # DATABASE_URL in .env decides which DB

Writes portfolio/data.json. Tester names never leave the DB: the file holds counts only.
Refuses a SQLite DATABASE_URL (a local dev DB is not usage) unless --allow-sqlite is given.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.config import ROOT_DIR, get_settings
from app.db import (
    FLAG_KINDS, ChatSession, Flag, Turn, build_engine, build_session_factory, is_check_tester, normalize_db_url,
)

RESULTS_DIR = ROOT_DIR / "eval" / "results"
OUT_PATH = ROOT_DIR / "portfolio" / "data.json"
BUILD_NOTE = "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입"
CHARACTER_VERSION = re.compile(r"^v\d+$")  # v1, v2, v3 — smoke runs such as v0-placeholder are not versions


def check_source(database_url: str, *, allow_sqlite: bool) -> str:
    backend = make_url(normalize_db_url(database_url)).get_backend_name()
    if backend == "sqlite" and not allow_sqlite:
        raise SystemExit("DATABASE_URL is SQLite (a local DB). Point it at Neon, or pass --allow-sqlite on purpose.")
    return backend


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
        if not CHARACTER_VERSION.match(r["version"]):
            continue
        out.append({
            "version": r["version"], "passed": r["passed"], "total": r["total"], "judged": r.get("judged"),
            "run_at": r.get("run_at"), "runs": runs.get(r["version"], 1), "by_category": r.get("by_category", {}),
        })
    return out


def build_data(db: Session, results_dir: Path = RESULTS_DIR, owners: tuple[str, ...] = ()) -> dict:
    owner_names = {o.strip() for o in owners if o.strip()}
    turns_all = db.scalars(select(Turn)).all()
    talked = {t.session_id for t in turns_all if t.role == "user"}
    # A session counts only if someone said something in it (cold-start retries and reloads open empty ones).
    sessions = [s for s in db.scalars(select(ChatSession)).all() if not is_check_tester(s.tester) and s.id in talked]
    ids = {s.id for s in sessions}
    owner_ids = {s.id for s in sessions if s.tester in owner_names}
    turns = [t for t in turns_all if t.session_id in ids]
    turn_ids = {t.id for t in turns}
    flags = [f for f in db.scalars(select(Flag)).all() if f.turn_id in turn_ids]
    replies = [t for t in turns if t.role == "assistant"]
    version_of = {t.id: t.prompt_version for t in replies}
    return {
        "built_at": datetime.now().astimezone().isoformat(timespec="minutes"),
        "note": f"{BUILD_NOTE}. 점검용 세션(claude-check-*)과 발화가 없는 세션 제외. turns는 사용자 발화 수.",
        "testers": len({s.tester for s in sessions if s.tester and s.tester not in owner_names}),
        "owner_excluded": bool(owner_names),
        "sessions": len(sessions),
        "turns": sum(1 for t in turns if t.role == "user"),
        "owner_turns": sum(1 for t in turns if t.role == "user" and t.session_id in owner_ids),
        "replies": len(replies),
        "error_replies": sum(1 for t in replies if t.error),
        "flags_by_kind": {k: n for k in FLAG_KINDS if (n := sum(1 for f in flags if f.kind == k))},
        "flags_by_version": {v: n for v in sorted(set(version_of.values()))
                             if (n := sum(1 for f in flags if version_of.get(f.turn_id) == v))},
        "versions": _versions(results_dir),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", action="append", default=[], help="your own tester name (excluded from testers)")
    ap.add_argument("--allow-sqlite", action="store_true")
    a = ap.parse_args()
    url = get_settings().database_url
    source = check_source(url, allow_sqlite=a.allow_sqlite)
    engine = build_engine(url)
    with build_session_factory(engine)() as db:
        data = build_data(db, owners=tuple(a.owner))
    engine.dispose()
    data["source"] = source
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"written {OUT_PATH.relative_to(ROOT_DIR)} from {source}: testers={data['testers']} "
          f"(owner excluded: {data['owner_excluded']}) sessions={data['sessions']} turns={data['turns']} "
          f"flags={sum(data['flags_by_kind'].values())} versions={len(data['versions'])}")


if __name__ == "__main__":
    main()
