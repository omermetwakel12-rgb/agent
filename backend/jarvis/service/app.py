"""Standalone FastAPI service around the Nexus engine.

Deployment shape:

    uvicorn jarvis.service.app:app --host 0.0.0.0 --port $PORT

Everything security-relevant is env-driven (see ``Settings``), the run pipeline
is the same code the CLI uses, and a failed run is reported as failed instead of
being dressed up as success. The blocking engine call runs in a worker thread so
the event loop keeps answering health checks.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Mapping

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from .. import __version__
from ..core.nexus import NexusCore
from ..storage.persistent_memory import PersistentMemory
from ..tools.builtin import register_builtins
from ..tools.registry import UnifiedToolRegistry

__all__ = ["Settings", "RateLimiter", "TaskLog", "build_core", "create_app", "app"]

MAX_BODY_BYTES = 64 * 1024
SERVICE_NAME = "jarvis-nexus"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    """Everything the service reads from the environment, in one place."""

    api_token: str | None = None
    data_dir: Path = Path(".jarvis")
    workspace: Path = Path("workspace")
    index_root: Path | None = None
    rate_limit_per_minute: int = 30
    run_timeout_s: float = 20.0
    max_steps: int = 8
    task_history: int = 50
    allow_paid: bool = False
    granted_permissions: tuple[str, ...] = ("fs.read", "fs.write")
    allowed_origins: tuple[str, ...] = ()
    # Off by default: X-Forwarded-For is client-controlled unless a proxy you
    # trust rewrites it, so using it blindly would let a caller rotate buckets.
    trust_proxy: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = dict(os.environ if env is None else env)
        token = (source.get("JARVIS_API_TOKEN") or "").strip() or None
        index_root = (source.get("JARVIS_INDEX_ROOT") or "").strip()
        origins = tuple(
            item.strip() for item in (source.get("JARVIS_ALLOWED_ORIGINS") or "").split(",") if item.strip()
        )
        granted = tuple(
            item.strip()
            for item in (source.get("JARVIS_GRANTED_PERMISSIONS") or "fs.read,fs.write").split(",")
            if item.strip()
        )
        return cls(
            api_token=token,
            data_dir=Path(source.get("JARVIS_DATA_DIR") or ".jarvis"),
            workspace=Path(source.get("JARVIS_WORKSPACE") or "workspace"),
            index_root=Path(index_root) if index_root else None,
            rate_limit_per_minute=_positive_int(source.get("JARVIS_RATE_LIMIT"), 30),
            run_timeout_s=_positive_float(source.get("JARVIS_RUN_TIMEOUT_S"), 20.0),
            max_steps=_positive_int(source.get("JARVIS_MAX_STEPS"), 8),
            task_history=_positive_int(source.get("JARVIS_TASK_HISTORY"), 50),
            allow_paid=_truthy(source.get("JARVIS_ALLOW_PAID")),
            granted_permissions=granted or ("fs.read",),
            allowed_origins=origins,
            trust_proxy=_truthy(source.get("JARVIS_TRUST_PROXY")),
        )


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _positive_int(value: str | None, default: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _positive_float(value: str | None, default: float) -> float:
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


class RateLimiter:
    """Sliding window per client key, bounded in memory."""

    def __init__(self, per_minute: int, *, window_s: float = 60.0, max_keys: int = 4096) -> None:
        self.per_minute = max(1, int(per_minute))
        self.window_s = float(window_s)
        self.max_keys = max(1, int(max_keys))
        self._hits: "OrderedDict[str, Deque[float]]" = OrderedDict()

    def check(self, key: str, *, now: float | None = None) -> tuple[bool, float]:
        moment = time.monotonic() if now is None else now
        bucket = self._hits.get(key)
        if bucket is None:
            bucket = deque()
            self._hits[key] = bucket
            while len(self._hits) > self.max_keys:
                self._hits.popitem(last=False)
        else:
            self._hits.move_to_end(key)
        while bucket and moment - bucket[0] >= self.window_s:
            bucket.popleft()
        if len(bucket) >= self.per_minute:
            return False, max(0.0, self.window_s - (moment - bucket[0]))
        bucket.append(moment)
        return True, 0.0


class TaskLog:
    """Bounded store of finished runs, oldest evicted first."""

    def __init__(self, limit: int = 50) -> None:
        self.limit = max(1, int(limit))
        self._items: "OrderedDict[str, dict]" = OrderedDict()

    def add(self, task_id: str, payload: dict) -> None:
        self._items[task_id] = payload
        self._items.move_to_end(task_id)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)

    def get(self, task_id: str) -> dict | None:
        return self._items.get(task_id)

    def __len__(self) -> int:
        return len(self._items)


class RunRequest(BaseModel):
    """Accepts ``instruction``, ``task``, ``prompt`` or ``input`` as the task."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    instruction: str = Field(
        min_length=1,
        max_length=2000,
        validation_alias=AliasChoices("instruction", "task", "prompt", "input"),
    )
    locale: str | None = Field(default=None, description="'ar' or 'en'; detected when omitted")
    max_steps: int | None = Field(default=None, ge=1, le=12)
    approve_dangerous: bool = Field(
        default=False,
        description="required before a step with effects outside the workspace jail",
    )


def _error(status: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": request_id}},
        headers={"X-Request-ID": request_id},
    )


def build_core(settings: Settings, *, limits: Any = None) -> NexusCore:
    """Wire the engine from the same components the CLI uses."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.workspace.mkdir(parents=True, exist_ok=True)
    memory = PersistentMemory(settings.data_dir / "persistent-memory.json")
    registry = UnifiedToolRegistry()
    register_builtins(registry, memory)
    return NexusCore(
        memory=memory,
        workspace=settings.workspace,
        graph=memory.load_graph(),
        tools=registry,
        index_root=settings.index_root,
        allow_paid=settings.allow_paid,
        granted_permissions=settings.granted_permissions,
        limits=limits,
    )


def create_app(
    settings: Settings | None = None,
    *,
    core: NexusCore | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    resolved = settings or Settings.from_env()
    limiter = RateLimiter(resolved.rate_limit_per_minute)
    tasks = TaskLog(resolved.task_history)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if application.state.nexus is None:
            application.state.nexus = build_core(application.state.settings)
        yield

    application = FastAPI(
        title="JARVIS Nexus",
        version=__version__,
        summary="Task in, adjudicated and verified run out.",
        lifespan=lifespan,
    )
    application.state.settings = resolved
    application.state.nexus = core
    application.state.limiter = limiter
    application.state.tasks = tasks
    application.state.started_at = clock()

    if resolved.allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved.allowed_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @application.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Any]):
        request_id = request.headers.get("x-request-id") or secrets.token_hex(8)
        request.state.request_id = request_id
        if request.method in {"POST", "PUT", "PATCH"}:
            raw_length = request.headers.get("content-length")
            try:
                declared = int(raw_length) if raw_length is not None else 0
            except ValueError:
                declared = 0
            if declared > MAX_BODY_BYTES:
                return _error(413, "payload_too_large", f"body exceeds {MAX_BODY_BYTES} bytes", request_id)
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", "-")
        detail = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
        response = _error(exc.status_code, "http_error", detail, request_id)
        for header, value in (exc.headers or {}).items():
            response.headers[header] = str(value)
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        problems = []
        for error in exc.errors():
            location = [str(part) for part in error.get("loc", ()) if part != "body"]
            problems.append(f"{'.'.join(location) or 'body'}: {error.get('msg', 'invalid')}")
        message = "; ".join(problems[:4]) or "the payload is invalid"
        return _error(422, "invalid_payload", message, request_id_of(request))

    @application.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", "-")
        # uvicorn logs the traceback; the client gets no internals.
        return _error(500, "internal_error", "the run failed unexpectedly", request_id)

    async def require_token(request: Request) -> None:
        token = request.app.state.settings.api_token
        if not token:
            return
        header = request.headers.get("authorization", "")
        scheme, _, presented = header.partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(presented.strip(), token):
            raise HTTPException(status_code=401, detail="a valid bearer token is required")

    def client_key(request: Request) -> str:
        if request.app.state.settings.trust_proxy:
            forwarded = request.headers.get("x-forwarded-for", "")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def enforce_rate_limit(request: Request) -> None:
        allowed, retry_after = request.app.state.limiter.check(client_key(request))
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=f"rate limit reached; retry in {retry_after:.0f}s",
                headers={"Retry-After": str(int(max(1, retry_after)))},
            )

    def engine(request: Request) -> NexusCore:
        nexus = request.app.state.nexus
        if nexus is None:
            raise HTTPException(status_code=503, detail="engine is not initialised yet")
        return nexus

    def request_id_of(request: Request) -> str:
        return getattr(request.state, "request_id", "-")

    @application.get("/")
    def root() -> dict:
        return {
            "service": SERVICE_NAME,
            "version": __version__,
            "endpoints": ["/healthz", "/readyz", "/api/v1/meta", "/api/v1/run", "/api/v1/agent"],
            "docs": "/docs",
        }

    @application.get("/healthz")
    def healthz(request: Request) -> dict:
        settings_now: Settings = request.app.state.settings
        return {
            "ok": True,
            "service": SERVICE_NAME,
            "version": __version__,
            "auth": "bearer" if settings_now.api_token else "disabled",
            "uptime_s": round(max(0.0, clock() - request.app.state.started_at), 1),
        }

    @application.get("/readyz")
    def readyz(request: Request) -> JSONResponse:
        nexus: NexusCore | None = request.app.state.nexus
        checks: dict[str, Any] = {}
        if nexus is None:
            checks["engine"] = {"ok": False, "detail": "not initialised"}
        else:
            probe = nexus.workspace.root / ".ready-probe"
            try:
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
                checks["workspace"] = {"ok": True, "path": str(nexus.workspace.root)}
            except OSError as exc:
                checks["workspace"] = {"ok": False, "detail": str(exc)}
            checks["capabilities"] = {"ok": bool(nexus.capabilities()), "detail": list(nexus.capabilities())}
            checks["tools"] = {"ok": len(nexus.tools.all()) > 0, "detail": len(nexus.tools.all())}
        ready = bool(checks) and all(check.get("ok") for check in checks.values())
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"ready": ready, "checks": checks, "tasks_served": len(request.app.state.tasks)},
        )

    @application.get("/api/v1/meta")
    def meta(request: Request) -> dict:
        nexus = engine(request)
        settings_now: Settings = request.app.state.settings
        return {
            "service": SERVICE_NAME,
            "version": __version__,
            "engine": nexus.describe(),
            "locales": ["ar", "en"],
            "limits": {
                "max_body_bytes": MAX_BODY_BYTES,
                "rate_limit_per_minute": settings_now.rate_limit_per_minute,
                "run_timeout_s": settings_now.run_timeout_s,
                "max_steps": settings_now.max_steps,
            },
            "auth": "bearer" if settings_now.api_token else "disabled",
            "trust_proxy": settings_now.trust_proxy,
        }

    async def handle_run(request: Request, body: RunRequest) -> JSONResponse:
        nexus = engine(request)
        settings_now: Settings = request.app.state.settings
        budget = body.max_steps or settings_now.max_steps

        def execute() -> dict:
            started = time.perf_counter()
            result = nexus.run(
                body.instruction,
                locale=body.locale,
                max_steps=budget,
                approve_dangerous=body.approve_dangerous,
            )
            payload = result.to_dict()
            payload["request"] = {
                "locale_requested": body.locale,
                "max_steps": budget,
                "approve_dangerous": body.approve_dangerous,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                "client": client_key(request),
            }
            return payload

        try:
            payload = await asyncio.wait_for(asyncio.to_thread(execute), timeout=settings_now.run_timeout_s)
        except asyncio.TimeoutError:
            # The worker thread finishes its own run; the client is told the truth.
            return _error(
                504,
                "run_timeout",
                f"the run exceeded {settings_now.run_timeout_s:g}s; "
                "narrow the task or raise JARVIS_RUN_TIMEOUT_S",
                request_id_of(request),
            )
        except ValueError as exc:
            return _error(400, "invalid_request", str(exc), request_id_of(request))
        except Exception:  # noqa: BLE001 - the traceback is logged, the client is not
            log.exception("engine failure for request %s", request_id_of(request))
            return _error(500, "internal_error", "the run failed unexpectedly", request_id_of(request))
        request.app.state.tasks.add(payload["task_id"], payload)
        return JSONResponse(
            status_code=200,
            content=payload,
            headers={"X-Request-ID": request_id_of(request), "X-Task-ID": payload["task_id"]},
        )

    @application.post("/api/v1/run")
    async def run_endpoint(
        request: Request,
        body: RunRequest,
        _: None = Depends(require_token),
        __: None = Depends(enforce_rate_limit),
    ) -> JSONResponse:
        return await handle_run(request, body)

    @application.post("/api/v1/agent")
    async def agent_endpoint(
        request: Request,
        body: RunRequest,
        _: None = Depends(require_token),
        __: None = Depends(enforce_rate_limit),
    ) -> JSONResponse:
        """Alias of ``/api/v1/run`` for clients that speak in tasks."""
        return await handle_run(request, body)

    @application.get("/api/v1/tasks/{task_id}")
    def get_task(task_id: str, request: Request, _: None = Depends(require_token)) -> JSONResponse:
        payload = request.app.state.tasks.get(task_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"unknown task '{task_id}'")
        return JSONResponse(status_code=200, content=payload)

    return application


app = create_app()
