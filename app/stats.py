"""Portfolio numbers from this app's DB and eval/results (check sessions and silent sessions left out).

Used by the live page (GET /portfolio/data.json on the deployed app) and by tools/build_portfolio_data.py.
Tester names never leave the DB: the result holds counts only.
"""
import json
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.chat import KST
from app.config import ROOT_DIR
from app.db import FLAG_KINDS, ChatSession, Flag, Turn, is_check_tester, normalize_db_url

RESULTS_DIR = ROOT_DIR / "eval" / "results"
OUT_PATH = ROOT_DIR / "portfolio" / "data.json"
AI_TESTER_PATH = ROOT_DIR / "eval" / "ai-tester.json"  # written by `python -m tools.sim_chat stats`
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
        if not CHARACTER_VERSION.match(r.get("version") or ""):  # other JSON files are not runs
            continue
        out.append({
            "version": r["version"], "passed": r["passed"], "total": r["total"], "judged": r.get("judged"),
            "run_at": r.get("run_at"), "runs": runs.get(r["version"], 1), "by_category": r.get("by_category", {}),
        })
    return out


def _rating(results_dir: Path) -> list[dict]:
    """Latest run per recorded rating version (eval/results/rating/), with how many runs exist."""
    rd = results_dir / "rating"
    if not rd.is_dir():
        return []
    runs: dict[str, int] = {}
    if (rd / "runs.jsonl").exists():
        for line in (rd / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                v = json.loads(line)["version"]
                runs[v] = runs.get(v, 0) + 1
    out = []
    for p in sorted(rd.glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        if "level" in r:
            out.append({"version": r["version"], "level": r["level"], "passed": r["passed"], "total": r["total"],
                        "by_category": r.get("by_category", {}), "run_at": r.get("run_at"),
                        "runs": runs.get(r["version"], 1)})
    return out


def _rating_sets(results_dir: Path) -> dict:
    """Every run's total per version, per question set (eval/results/rating/set<N>/runs.jsonl)."""
    out: dict[str, dict] = {}
    for sd in sorted((results_dir / "rating").glob("set*")):
        f = sd / "runs.jsonl"
        if not f.exists():
            continue
        versions: dict[str, dict] = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("api_errors"):
                    continue  # a run where questions never reached the model measures nothing
                v = versions.setdefault(r["version"], {"level": r.get("level"), "total": r["total"], "passed_runs": []})
                v["passed_runs"].append(r["passed"])
        out[sd.name] = versions
    return out


def build_data(db: Session, results_dir: Path = RESULTS_DIR, owners: tuple[str, ...] = (),
               ai_tester_path: Path = AI_TESTER_PATH) -> dict:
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
        "built_at": datetime.now(KST).isoformat(timespec="minutes"),  # KST on Render too (server clock is UTC)
        "note": f"{BUILD_NOTE}. 점검용 세션(claude-check-*)과 발화가 없는 세션 제외. turns는 사용자 발화 수.",
        "testers": len({s.tester for s in sessions if s.tester and s.tester not in owner_names}),
        "owner_excluded": bool(owner_names),
        "sessions": len(sessions),
        "turns": sum(1 for t in turns if t.role == "user"),
        # Which prompt each person talked to: a deploy check on the placeholder prompt is not a chat with the character.
        "turns_by_version": {v: n for v in sorted({x.prompt_version for x in sessions})
                             if (n := sum(1 for t in turns if t.role == "user"
                                          and t.session_id in {x.id for x in sessions if x.prompt_version == v}))},
        "owner_turns": sum(1 for t in turns if t.role == "user" and t.session_id in owner_ids),
        "replies": len(replies),
        "error_replies": sum(1 for t in replies if t.error),
        "flags_by_kind": {k: n for k in FLAG_KINDS if (n := sum(1 for f in flags if f.kind == k))},
        "flags_by_version": {v: n for v in sorted(set(version_of.values()))
                             if (n := sum(1 for f in flags if version_of.get(f.turn_id) == v))},
        "versions": _versions(results_dir),
        "rating_sets": _rating_sets(results_dir),  # repeated runs on the newer, larger question sets
        "rating": _rating(results_dir),  # rating-level runs (eval/rating_run.py), apart from the 30-question table
        # Simulated chats (not people): kept apart so the page can never add them to usage.
        "ai_tester": json.loads(ai_tester_path.read_text(encoding="utf-8")) if ai_tester_path.exists() else None,
    }
