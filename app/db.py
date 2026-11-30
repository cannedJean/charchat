"""Conversation log: sessions, turns and "어색해요" flags, plus the functions that write and read them."""
import uuid
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import (
    Column, DateTime, Engine, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, func, select,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

Base = declarative_base()

FLAG_KINDS = ("tone", "lore", "ai_leak", "repeat", "refusal", "other")
# Sessions the tool opens for smoke checks use tester names with this prefix; reports leave them out.
CHECK_TESTER_PREFIX = "claude-check"


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id = Column(String(36), primary_key=True)
    tester = Column(String(100), nullable=True)
    prompt_version = Column(String(50), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Turn(Base):
    __tablename__ = "turns"
    __table_args__ = (UniqueConstraint("session_id", "idx"),)

    id = Column(Integer, primary_key=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id"), nullable=False, index=True)
    idx = Column(Integer, nullable=False)
    role = Column(String(20), nullable=False)  # "user" | "assistant"
    content = Column(Text, nullable=False)
    prompt_version = Column(String(50), nullable=False)
    model = Column(String(100), nullable=False)
    error = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Flag(Base):
    __tablename__ = "flags"

    id = Column(Integer, primary_key=True)
    # One flag per reply: pressing again (e.g. a retry on a slow network) updates it instead of adding a row.
    turn_id = Column(Integer, ForeignKey("turns.id"), nullable=False, unique=True)
    kind = Column(String(20), nullable=False)
    note = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


def normalize_db_url(url: str) -> str:
    """postgres:// and postgresql:// -> postgresql+psycopg:// (psycopg v3 driver)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def engine_kwargs(url: str) -> dict:
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if make_url(url).database in (None, "", ":memory:"):
            kwargs["poolclass"] = StaticPool  # one shared connection so in-memory data is visible
        return kwargs
    # Neon sleeps when idle: pre_ping replaces dead connections. The timeouts keep an unreachable DB from
    # holding a chat request longer than the reply itself (the reply goes out unlogged instead).
    return {"pool_pre_ping": True, "pool_timeout": 5, "connect_args": {"connect_timeout": 5}}


def build_engine(database_url: str) -> Engine:
    """Create an engine lazily (no connection is opened here)."""
    url = normalize_db_url(database_url)
    return create_engine(url, **engine_kwargs(url))


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db(request: Request) -> Iterator[Session]:
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def is_check_tester(tester: str | None) -> bool:
    return bool(tester) and tester.startswith(CHECK_TESTER_PREFIX)


def create_session(db: Session, tester: str | None, prompt_version: str) -> ChatSession:
    s = ChatSession(id=str(uuid.uuid4()), tester=tester, prompt_version=prompt_version)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def get_session(db: Session, session_id: str) -> ChatSession | None:
    return db.get(ChatSession, session_id)


def get_turn(db: Session, turn_id: int) -> Turn | None:
    return db.get(Turn, turn_id)


def log_turn(
    db: Session, session_id: str, role: str, content: str, *, prompt_version: str, model: str,
    error: str | None = None,
) -> Turn:
    last = db.scalar(select(func.max(Turn.idx)).where(Turn.session_id == session_id))
    t = Turn(
        session_id=session_id, idx=0 if last is None else last + 1, role=role, content=content,
        prompt_version=prompt_version, model=model, error=error,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def history(db: Session, session_id: str, limit: int) -> list[dict]:
    """Last `limit` non-error turns of one session, oldest first."""
    rows = db.scalars(
        select(Turn)
        .where(Turn.session_id == session_id, Turn.error.is_(None))
        .order_by(Turn.idx.desc())
        .limit(limit)
    ).all()
    return [{"role": t.role, "content": t.content} for t in reversed(rows)]


def add_flag(db: Session, turn_id: int, kind: str, note: str) -> Flag:
    if kind not in FLAG_KINDS:
        raise ValueError(f"unknown flag kind: {kind}")
    f = db.scalar(select(Flag).where(Flag.turn_id == turn_id))
    if f is None:
        f = Flag(turn_id=turn_id)
        db.add(f)
    f.kind, f.note = kind, note or ""
    db.commit()
    db.refresh(f)
    return f


def export_flagged(db: Session, *, include_checks: bool = False) -> list[dict]:
    """Each flag with the flagged reply and the user input right before it (check sessions left out)."""
    rows = db.execute(
        select(Flag, Turn, ChatSession)
        .join(Turn, Flag.turn_id == Turn.id)
        .join(ChatSession, Turn.session_id == ChatSession.id)
        .order_by(Flag.id)
    ).all()
    out: list[dict] = []
    for flag, turn, session in rows:
        if not include_checks and is_check_tester(session.tester):
            continue
        before = db.scalar(
            select(Turn).where(Turn.session_id == turn.session_id, Turn.idx == turn.idx - 1, Turn.role == "user")
        )
        out.append({
            "flag_id": flag.id,
            "session_id": session.id,
            "tester": session.tester,
            "turn_idx": turn.idx,
            "user_input": before.content if before else "",
            "reply": turn.content,
            "kind": flag.kind,
            "note": flag.note,
            "prompt_version": turn.prompt_version,
            "created_at": flag.created_at.isoformat() if flag.created_at else None,
        })
    return out
