"""HTTP API and the single-page chat screen, served by one FastAPI app."""
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app import db as store
from app.chat import FALLBACK_TEXT, DailyBudget, get_anthropic_client, reply
from app.config import ROOT_DIR, Settings, get_settings
from app.db import Base, build_engine, build_session_factory, get_db
from app.prompts import PromptNotFound, load_first_message, prompt_exists
from app.stats import build_data

logger = logging.getLogger("charchat.api")
STATIC_DIR = ROOT_DIR / "app" / "static"
PORTFOLIO_DIR = ROOT_DIR / "portfolio"

FlagKind = Literal["tone", "lore", "ai_leak", "repeat", "refusal", "other"]  # same as db.FLAG_KINDS


class SessionCreate(BaseModel):
    code: str | None = None
    tester: str | None = Field(None, max_length=50)


class SessionCreated(BaseModel):
    session_id: str
    prompt_version: str
    first_message: str | None


class ChatRequest(BaseModel):
    session_id: str = Field(..., max_length=36)
    message: str


class ChatReply(BaseModel):
    turn_id: int | None
    text: str
    fallback: bool = False  # prepared notice (API failure / daily limit), not the character's words


class FlagCreate(BaseModel):
    session_id: str = Field(..., max_length=36)
    turn_id: int
    kind: FlagKind
    note: str = Field("", max_length=200)


def _ensure_schema(app: FastAPI) -> None:
    """Create tables if missing. A sleeping/unreachable DB must not stop the app from starting."""
    if app.state.schema_ready:
        return
    try:
        Base.metadata.create_all(app.state.db_engine)
        app.state.schema_ready = True
    except SQLAlchemyError as exc:
        logger.warning("db schema check failed: %s", type(exc).__name__)


def create_app(settings: Settings | None = None, claude_client=None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await run_in_threadpool(_ensure_schema, app)
        try:
            yield
        finally:
            app.state.db_engine.dispose()

    app = FastAPI(title="charchat", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.claude = claude_client if claude_client is not None else get_anthropic_client(settings)
    app.state.budget = DailyBudget()
    app.state.schema_ready = False
    # Session ids this process issued or found in the DB: during a DB outage only these may reach Claude.
    app.state.known_sessions = set()
    # Engine is built from this app's settings (lazy: no connection until first query).
    app.state.db_engine = build_engine(settings.database_url)
    app.state.session_factory = build_session_factory(app.state.db_engine)

    @app.get("/api/health")
    def health(request: Request):
        version = request.app.state.settings.effective_prompt_version
        # prompt_found / db make a missing PROMPT_VERSION or DATABASE_URL visible to tools/wake.py.
        return {"ok": True, "prompt_version": version, "prompt_found": prompt_exists(version),
                "db": request.app.state.db_engine.dialect.name}

    @app.post("/api/session", response_model=SessionCreated)
    def start_session(request: Request, body: SessionCreate, db: Session = Depends(get_db)):
        s: Settings = request.app.state.settings
        if s.access_code is not None and not secrets.compare_digest(
            (body.code or "").strip().encode(), s.access_code.encode()
        ):
            raise HTTPException(status_code=401, detail="접속 코드가 맞지 않아요.")
        if not prompt_exists(s.effective_prompt_version):
            logger.error("prompt version not found: %s", s.effective_prompt_version)
            raise HTTPException(status_code=503, detail="캐릭터 설정을 불러오지 못했어요.")
        _ensure_schema(request.app)
        tester = (body.tester or "").strip() or None
        try:
            session = store.create_session(db, tester, s.effective_prompt_version)
        except SQLAlchemyError as exc:
            logger.warning("db create_session failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="잠시 뒤에 다시 시작해 주세요.")
        request.app.state.known_sessions.add(session.id)
        return SessionCreated(
            session_id=session.id, prompt_version=session.prompt_version,
            first_message=load_first_message(session.prompt_version),
        )

    @app.post("/api/chat", response_model=ChatReply)
    async def chat(request: Request, body: ChatRequest, db: Session = Depends(get_db)):
        s: Settings = request.app.state.settings
        message = body.message.strip()
        if not message:
            raise HTTPException(status_code=422, detail="메시지가 비어 있어요.")
        if len(message) > s.max_input_chars:
            raise HTTPException(status_code=422, detail=f"메시지는 {s.max_input_chars}자까지 보낼 수 있어요.")

        known = request.app.state.known_sessions
        db_ok = True
        version = s.effective_prompt_version
        past: list[dict] = []
        try:
            session = await run_in_threadpool(store.get_session, db, body.session_id)
            if session is None:
                raise HTTPException(status_code=404, detail="대화를 찾을 수 없어요. 새로 시작해 주세요.")
            known.add(session.id)
            version = session.prompt_version  # a session keeps the version it started with
            if not prompt_exists(version):  # checked before logging so a bad version leaves no orphan turn
                logger.error("prompt version not found: %s", version)
                raise HTTPException(status_code=503, detail="캐릭터 설정을 불러오지 못했어요.")
            past = await run_in_threadpool(store.history, db, body.session_id, s.history_limit)
            await run_in_threadpool(
                lambda: store.log_turn(db, body.session_id, "user", message,
                                       prompt_version=version, model=s.chat_model)
            )
        except SQLAlchemyError as exc:
            # Logging is best effort: the character still answers (without history) and the failure is logged.
            db_ok = False
            await run_in_threadpool(db.rollback)
            logger.warning("db read/log failed before reply (session=%s): %s", body.session_id, type(exc).__name__)
            if body.session_id not in known:
                # Cannot tell whether this session was ever issued: no Claude call past the access-code gate.
                return ChatReply(turn_id=None, text=FALLBACK_TEXT, fallback=True)
        # Release the pooled connection while Claude answers (up to the API timeout).
        await run_in_threadpool(db.close)

        try:
            result = await reply(message, past, settings=s, client=request.app.state.claude,
                                 budget=request.app.state.budget, version=version)
        except PromptNotFound:
            logger.error("prompt version not found: %s", version)
            raise HTTPException(status_code=503, detail="캐릭터 설정을 불러오지 못했어요.")

        turn_id = None
        if db_ok:
            try:
                turn = await run_in_threadpool(
                    lambda: store.log_turn(db, body.session_id, "assistant", result.text,
                                           prompt_version=version, model=s.chat_model, error=result.error)
                )
                turn_id = turn.id
            except SQLAlchemyError as exc:
                await run_in_threadpool(db.rollback)
                logger.warning("db log of reply failed (session=%s): %s", body.session_id, type(exc).__name__)
        return ChatReply(turn_id=turn_id, text=result.text, fallback=result.error is not None)

    @app.post("/api/flag", status_code=204)
    def flag(body: FlagCreate, db: Session = Depends(get_db)):
        turn = store.get_turn(db, body.turn_id)
        if turn is None or turn.session_id != body.session_id:  # only the session's own replies
            raise HTTPException(status_code=404, detail="응답을 찾을 수 없어요.")
        if turn.role != "assistant" or turn.error is not None:
            raise HTTPException(status_code=422, detail="캐릭터 응답에만 표시할 수 있어요.")
        store.add_flag(db, body.turn_id, body.kind, body.note.strip())
        return Response(status_code=204)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/portfolio/data.json", include_in_schema=False)
    def portfolio_data(request: Request, db: Session = Depends(get_db)):
        # The public portfolio reads its numbers live from this DB (counts only, no tester names).
        s: Settings = request.app.state.settings
        _ensure_schema(request.app)
        owners = tuple(o for o in (s.portfolio_owner or "").split(",") if o.strip())
        try:
            data = build_data(db, owners=owners)
        except SQLAlchemyError as exc:
            logger.warning("portfolio numbers failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="잠시 뒤에 다시 열어 주세요.")
        data["source"] = f"{request.app.state.db_engine.dialect.name} (live)"
        data["deployed_version"] = s.prompt_version
        data["deployed_rating"] = s.rating_level
        data["deployed_prompt"] = s.effective_prompt_version  # what new chats are recorded as, e.g. "v2.adult-r2"
        return JSONResponse(data, headers={"Cache-Control": "no-store"})

    @app.get("/portfolio", include_in_schema=False)
    def portfolio_root():
        return RedirectResponse("/portfolio/", status_code=308)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.mount("/portfolio", StaticFiles(directory=PORTFOLIO_DIR, html=True), name="portfolio")
    return app


def __getattr__(name: str):
    # Lazy `app` so importing app.main (tests) never loads Settings/.env; `uvicorn app.main:app` still works.
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
