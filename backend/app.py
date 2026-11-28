import hashlib
import os
import re
import secrets
from contextlib import asynccontextmanager
from threading import Lock
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import false, literal, select, union_all
from sqlalchemy.exc import SQLAlchemyError

from .exports import export_run
from .matching import MAX_CSV_CHARACTERS, compare_statements, parse_settlements, parse_statement, statement_key
from .store import ROOT, history, initialize, metadata, open_engine, read_run, save_import, save_review


SESSION_COOKIE = "settlement_workspace"
SESSION_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
MAX_REQUEST_BYTES = 2 * 1024 * 1024
STORAGE_READINESS_QUERY = union_all(*(
    select(literal(1)).select_from(table).where(false()) for table in metadata.sorted_tables
))
Disposition = Literal["processor_followup", "accepted_difference", "ledger_correction", "other"]


class ImportRequest(BaseModel):
    ledger_csv: str = Field(max_length=MAX_CSV_CHARACTERS)
    settlements_csv: str = Field(max_length=MAX_CSV_CHARACTERS)
    label: str | None = Field(default=None, max_length=160)

    @field_validator("label")
    @classmethod
    def validate_label(cls, value):
        if value is None:
            return None
        value = value.strip(" ")
        if not value or not value.isprintable():
            raise ValueError("Enter a single-line comparison name.")
        return value


class ReviewRequest(BaseModel):
    reference: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
    note: str = Field(min_length=1, max_length=500)
    reviewer: str | None = Field(default=None, max_length=80)
    disposition: Disposition = "other"

    @field_validator("note", "reviewer")
    @classmethod
    def normalize_text(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value or any((ord(char) < 32 and char not in "\t\r\n") or 0xd800 <= ord(char) <= 0xdfff
                            for char in value):
            raise ValueError("Enter readable text.")
        return value


class ItemResponse(BaseModel):
    reference: str
    expected_paise: int | None
    received_paise: int | None
    fee_paise: int
    expected_net_paise: int | None
    difference_paise: int
    original_status: str
    status: str
    note: str | None
    reviewer: str | None
    disposition: Disposition | None
    reviewed_at: str | None


class RunResponse(BaseModel):
    id: str
    created_at: str | None
    label: str | None
    items: list[ItemResponse]


class LimitRequestBody:
    """Enforce the import limit before the JSON parser allocates a full request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        limit = MAX_REQUEST_BYTES if scope["path"] == "/api/runs" else 8192
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                await JSONResponse({"detail": "The request is too large."}, status_code=413)(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body"):
                break
        buffered = bytes(body)

        async def replay():
            nonlocal buffered
            if buffered is not None:
                result, buffered = buffered, None
                return {"type": "http.request", "body": result, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def create_app(database_url: str | None = None, mode: str | None = None) -> FastAPI:
    hosted = os.environ.get("VERCEL") == "1"
    mode = "demo" if hosted else mode or os.environ.get("APP_MODE", "local")
    if mode not in {"local", "demo"}:
        raise ValueError("APP_MODE must be local or demo.")
    engine = open_engine(database_url)

    initialized = False
    initialization_lock = Lock()

    def initialize_once():
        nonlocal initialized
        with initialization_lock:
            if not initialized:
                if hosted and engine.dialect.name != "postgresql":
                    raise RuntimeError("Hosted operation requires a PostgreSQL DATABASE_URL.")
                initialize(engine)
                initialized = True

    async def ensure_database():
        if not initialized:
            await run_in_threadpool(initialize_once)

    @asynccontextmanager
    async def lifespan(_):
        nonlocal initialized
        await ensure_database()
        try:
            yield
        finally:
            engine.dispose()
            initialized = False

    api = FastAPI(title="Settlement Workbench", version="1.0.0", lifespan=lifespan)

    @api.middleware("http")
    async def apply_workspace(request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        # Some serverless ASGI adapters do not send lifespan events.
        if hosted:
            try:
                await ensure_database()
            except SQLAlchemyError:
                return JSONResponse({"detail": "Workspace storage is unavailable."}, status_code=503,
                                    headers={"Cache-Control": "private, no-store"})
        token = request.cookies.get(SESSION_COOKIE, "")
        needs_cookie = mode == "demo" and not SESSION_TOKEN.fullmatch(token)
        if needs_cookie:
            token = secrets.token_urlsafe(32)
        request.state.workspace = digest(token) if mode == "demo" else None
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        # Read-only startup calls can overlap. Only a session handshake or an
        # import establishes a new cookie, so a history request cannot replace it.
        if needs_cookie and response.status_code < 400 and (
            request.url.path == "/api/session" or (request.method, request.url.path) == ("POST", "/api/runs")
        ):
            local_host = request.url.hostname in {"localhost", "127.0.0.1", "::1", "testserver"}
            response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict",
                                secure=request.url.scheme == "https" or not local_host, path="/api",
                                max_age=30 * 24 * 60 * 60)
        return response

    api.add_middleware(LimitRequestBody)

    @api.get("/api/health")
    def health():
        # Verify every application table without reading transaction data.
        try:
            with engine.connect() as connection:
                connection.execute(STORAGE_READINESS_QUERY)
        except SQLAlchemyError as exc:
            raise HTTPException(503, "Workspace storage is unavailable.") from exc
        return {"status": "ok"}

    @api.get("/api/session")
    def session():
        return {"mode": mode}

    @api.get("/api/sample")
    def sample():
        directory = ROOT / "samples"
        return {
            "ledger_csv": (directory / "merchant-ledger.csv").read_text(encoding="utf-8"),
            "settlements_csv": (directory / "processor-settlements.csv").read_text(encoding="utf-8"),
        }

    @api.get("/api/runs")
    def list_runs(request: Request):
        with engine.connect() as connection:
            return history(connection, request.state.workspace)

    @api.post("/api/runs", response_model=RunResponse)
    def import_run(request: Request, files: ImportRequest):
        try:
            ledger = parse_statement(files.ledger_csv, "Merchant ledger")
            settlements, fees = parse_settlements(files.settlements_csv)
            records = compare_statements(ledger, settlements, fees)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        run_id = statement_key(ledger, settlements, fees)
        workspace = request.state.workspace
        if workspace is not None:
            run_id = digest(f"{workspace}:{run_id}")
        return save_import(engine, run_id, workspace, records, files.label)

    @api.get("/api/runs/{run_id}", response_model=RunResponse)
    def get_run(run_id: str, request: Request):
        with engine.connect() as connection:
            return read_run(connection, run_id, request.state.workspace)

    @api.get("/api/runs/{run_id}/export.csv")
    def download(run_id: str, request: Request):
        with engine.connect() as connection:
            run = read_run(connection, run_id, request.state.workspace)
        return export_run(run)

    @api.get("/api/runs/{run_id}/export.xlsx")
    def download_workbook(run_id: str, request: Request):
        from .workbook import export_workbook

        with engine.connect() as connection:
            run = read_run(connection, run_id, request.state.workspace)
        return export_workbook(run)

    @api.post("/api/runs/{run_id}/review", response_model=RunResponse)
    def review(run_id: str, request: Request, decision: ReviewRequest):
        with engine.begin() as connection:
            return save_review(connection, run_id, request.state.workspace, decision)

    return api


app = create_app()
