"""FastAPI application.

Run locally:   uvicorn gst_copilot.api.main:app --reload
In Docker:     see Dockerfile and docker-compose.yml
"""

import asyncio
import hmac
import logging
import mimetypes
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from gst_copilot import __version__, metrics
from gst_copilot.api.announcements import platform_router as announcements_platform_router
from gst_copilot.api.announcements import router as announcements_router
from gst_copilot.api.ask import router as ask_router
from gst_copilot.api.auth import router as auth_router
from gst_copilot.api.calendar_feed import router as calendar_feed_router
from gst_copilot.api.check_invoice import router as check_invoice_router
from gst_copilot.api.clients import router as clients_router
from gst_copilot.api.console import router as console_router
from gst_copilot.api.dashboard import router as dashboard_router
from gst_copilot.api.document_requests import router as document_requests_router
from gst_copilot.api.documents import router as documents_router
from gst_copilot.api.feedback import router as feedback_router
from gst_copilot.api.filings import router as filings_router
from gst_copilot.api.governance import router as governance_router
from gst_copilot.api.health import router as health_router
from gst_copilot.api.jobs import router as jobs_router
from gst_copilot.api.notices import router as notices_router
from gst_copilot.api.notifications import router as notifications_router
from gst_copilot.api.ops import router as ops_router
from gst_copilot.api.plans import platform_router as plans_platform_router
from gst_copilot.api.plans import router as plans_router
from gst_copilot.api.platform import router as platform_router
from gst_copilot.api.rates import router as rates_router
from gst_copilot.api.reconcile import router as reconcile_router
from gst_copilot.api.returns import router as returns_router
from gst_copilot.api.search import router as search_router
from gst_copilot.api.sso import router as sso_router
from gst_copilot.api.support import platform_router as support_platform_router
from gst_copilot.api.support import router as support_router
from gst_copilot.api.tasks import router as tasks_router
from gst_copilot.api.tds_rates import router as tds_rates_router
from gst_copilot.api.team import router as team_router
from gst_copilot.api.voice import router as voice_router
from gst_copilot.api.warmup import warm_up
from gst_copilot.config import get_settings
from gst_copilot.db.session import get_engine, get_session, reset_side_source, set_side_source
from gst_copilot.logging import configure_logging, request_id_var
from gst_copilot.observe.tracing import setup_tracing, shutdown_tracing
from gst_copilot.ops.errors import record_error
from gst_copilot.workspace.devices import client_hints
from gst_copilot.workspace.ratelimit import client_ip, rate_limit_middleware

log = logging.getLogger("gst_copilot.request")
UI_DIR = Path(__file__).resolve().parent.parent / "ui"
# Older Pythons and slim images may not know the web-font type; browsers want it exact.
mimetypes.add_type("font/woff2", ".woff2")


# ADR 0053. Inline styles stay allowed: the UI sets style attributes. Scripts do not.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


def create_app() -> FastAPI:
    """App factory: tests and production build the app the same way."""
    settings = get_settings()
    configure_logging(settings.log_level)
    if settings.app_env in ("staging", "production") and settings.secret_key.startswith("dev-"):
        raise RuntimeError("Set SECRET_KEY to a long random value before running in production.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Start warm-up in the background: the server accepts /health at once, and
        # /ready turns green when the models are loaded.
        task = asyncio.create_task(warm_up()) if settings.warmup_enabled else None
        setup_tracing()  # ADR 0059: off unless TRACING_ENDPOINT or Langfuse keys are set
        yield
        if task is not None and not task.done():
            task.cancel()
        shutdown_tracing()
        await get_engine().dispose()

    # ADR 0053: the interactive API docs map every endpoint; keep them off where deployed.
    docs = not settings.is_deployed or settings.api_docs_enabled
    app = FastAPI(
        title="GST Copilot",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    # CORS support for frontend clients, accounting portals and sidecars (ADR 0029)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(ask_router)
    app.include_router(feedback_router)
    app.include_router(reconcile_router)
    app.include_router(check_invoice_router)
    # M7: multi-user firm workspace (ADR 0030)
    app.include_router(auth_router)
    app.include_router(sso_router)  # sign in with Google / Microsoft (ADR 0047)
    app.include_router(team_router)
    app.include_router(clients_router)
    app.include_router(tasks_router)
    app.include_router(dashboard_router)
    app.include_router(rates_router)
    app.include_router(returns_router)  # M9 (ADR 0033)
    app.include_router(governance_router)  # M11 (ADR 0035)
    app.include_router(support_platform_router)  # before /platform/{...} routes (ADR 0049)
    app.include_router(platform_router)
    app.include_router(support_router)
    app.include_router(announcements_platform_router)  # ADR 0050
    app.include_router(announcements_router)
    app.include_router(console_router)  # quick search, firm notes (ADR 0051)
    app.include_router(plans_platform_router)  # plans and trials (ADR 0052)
    app.include_router(plans_router)
    app.include_router(ops_router)  # email log, jobs, errors (ADR 0053)
    app.include_router(notices_router)  # M13 (ADR 0037)
    app.include_router(filings_router)  # return filing (ADR 0039)
    app.include_router(tds_rates_router)  # TDS/TCS rate tables (ADR 0044)
    app.include_router(jobs_router)  # scheduled jobs without a worker (Cloud Run)
    app.include_router(notifications_router)  # the bell (ADR 0057)
    app.include_router(search_router)  # workspace quick search (ADR 0057)
    app.include_router(voice_router)  # spoken questions, answers read aloud (ADR 0060)
    app.include_router(documents_router)  # sort scanned documents with CLIP (ADR 0061)
    app.include_router(calendar_feed_router)  # private calendar links (ADR 0066)
    app.include_router(document_requests_router)  # client upload links (ADR 0067)

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint(request: Request) -> Response:
        s = get_settings()
        if not s.metrics_enabled:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if s.metrics_token:
            sent = request.headers.get("authorization", "")
            if not hmac.compare_digest(sent, f"Bearer {s.metrics_token}"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
        elif s.is_deployed:  # ADR 0053: no token where deployed means closed, not open
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return Response(metrics.render(), media_type="text/plain; version=0.0.4")

    if UI_DIR.exists():
        app.mount("/ui", StaticFiles(directory=UI_DIR, html=True), name="ui")

        @app.get("/", include_in_schema=False)
        async def landing() -> FileResponse:
            """The public landing page; its buttons lead to /ui/#signup and /ui/#login."""
            return FileResponse(UI_DIR / "landing.html", media_type="text/html")

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # The error handler runs outside request_context, where request_id_var is already
        # reset; the middleware leaves the ID on the request (ADR 0053).
        request_id = getattr(request.state, "request_id", None) or request_id_var.get()
        log.exception(
            "unhandled server exception",
            extra={"fields": {"request_id": request_id, "path": request.url.path}},
        )
        # ADR 0053: kept for the console's System status, in the request's database.
        await record_error(
            request, exc, request_id, request.app.dependency_overrides.get(get_session)
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred.", "request_id": request_id},
            headers={"x-request-id": request_id or ""},
        )

    # M10: per-client request limits (ADR 0034). Added first, so request_context wraps it
    # and 429 answers are logged with a request id too.
    app.middleware("http")(rate_limit_middleware)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Reuse the caller's request ID if it sent one (e.g. from a gateway),
        # otherwise make a new one. It goes into every log line and back to the caller.
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        request.state.request_id = request_id
        # ADR 0054: which browser signs in, for the account's list of devices.
        hints = client_hints.set((request.headers.get("user-agent", ""), client_ip(request)))
        # ADR 0053: outbox, job and error records use the request's database.
        side = set_side_source(request.app.dependency_overrides.get(get_session))
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            request_id_var.reset(token)
            reset_side_source(side)
            client_hints.reset(hints)
        route = request.scope.get("route")
        metrics.observe(
            request.method,
            getattr(route, "path", "unmatched"),
            response.status_code,
            duration_ms / 1000,
        )

        # Standard production security headers and tracing ID (ADR 0029)
        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "strict-origin-when-cross-origin"
        # ADR 0053: scripts only from this site; the interactive docs (local only) load
        # their own from a CDN, so they are left out.
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["content-security-policy"] = CSP
        # ADR 0060: the microphone, for spoken questions, on this site only (no frames).
        response.headers["permissions-policy"] = "camera=(), microphone=(self), geolocation=()"
        response.headers["cross-origin-opener-policy"] = "same-origin"
        if settings.is_deployed:
            response.headers["strict-transport-security"] = "max-age=31536000; includeSubDomains"

        log.info(
            "request",
            extra={
                "fields": {
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                }
            },
        )
        return response

    log.info("app started", extra={"fields": {"env": settings.app_env, "version": __version__}})
    return app


app = create_app()
