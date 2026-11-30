"""Numbers for the portfolio page, only from this repo's DB and eval/results (check sessions left out).

    python -m tools.build_portfolio_data --owner <내 테스터 이름>     # DATABASE_URL in .env decides which DB

Writes portfolio/data.json. Tester names never leave the DB: the file holds counts only.
Refuses a SQLite DATABASE_URL (a local dev DB is not usage) unless --allow-sqlite is given.
"""
import argparse
import json
import sys

from app.config import ROOT_DIR, get_settings
from app.db import build_engine, build_session_factory
from app.stats import BUILD_NOTE, OUT_PATH, RESULTS_DIR, build_data, check_source  # noqa: F401 - re-exported for tests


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
