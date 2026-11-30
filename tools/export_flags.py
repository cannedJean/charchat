"""Flagged replies grouped by kind, as Markdown tables (check sessions left out).

    python -m tools.export_flags > docs/flags.md      # DATABASE_URL in .env decides which DB is read
    python -m tools.export_flags --sim > docs/flags-ai.md   # AI tester sessions in aitest.db (tools.sim_chat)
"""
import sys
from datetime import datetime

from app.config import get_settings
from app.db import FLAG_KINDS, build_engine, build_session_factory, export_flagged
from tools.sim_chat import SIM_DB

BUILD_NOTE = "2026-11-30 ~ 12-01 제작, 지원 후 만든 프로토타입"
SIM_SOURCE = ("AI 테스터 대화(aitest.db, claude-check-sim-*)에서 뽑았다. 대화도 표시도 AI가 했다. "
              "사람의 실사용이 아니다.")


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>").strip()


def render_flags(rows: list[dict], *, source: str | None = None) -> str:
    testers = {r["tester"] or r["session_id"] for r in rows}
    out = [
        "# 어색해요 표시 모음",
        "",
        f"> {BUILD_NOTE}. `python -m tools.export_flags`가 DB에서 뽑은 파일이다. "
        + (source or "점검용 세션(claude-check-*)은 뺐다."),
        f"> 표시 {len(rows)}건, 테스터 {len(testers)}명. 뽑은 시각 {datetime.now().astimezone().isoformat(timespec='minutes')}.",
    ]
    kinds = [k for k in FLAG_KINDS if any(r["kind"] == k for r in rows)]
    for kind in kinds:
        group = [r for r in rows if r["kind"] == kind]
        out += ["", f"## {kind} ({len(group)}건)", "", "| 입력 | 응답 | 메모 | 버전 |", "|---|---|---|---|"]
        out += [f"| {_cell(r['user_input'])} | {_cell(r['reply'])} | {_cell(r['note'])} | {r['prompt_version']} |"
                for r in group]
    return "\n".join(out) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sim = "--sim" in sys.argv[1:]
    engine = build_engine(SIM_DB if sim else get_settings().database_url)
    with build_session_factory(engine)() as db:
        rows = export_flagged(db, include_checks=sim)
        sys.stdout.write(render_flags(rows, source=SIM_SOURCE if sim else None))
    engine.dispose()


if __name__ == "__main__":
    main()
