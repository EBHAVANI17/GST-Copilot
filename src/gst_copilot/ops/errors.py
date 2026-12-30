"""Error events (ADR 0053): unhandled server errors, kept 30 days for the console.

Only the route template (never the raw URL, which can carry IDs and queries), the
error type, the first line of its message, the request ID and who was signed in.
No request body. Recording never raises.
"""

import logging

from starlette.requests import Request

from gst_copilot.db.models import ErrorEvent
from gst_copilot.db.session import SessionSource, side_session
from gst_copilot.workspace.deps import SESSION_COOKIE
from gst_copilot.workspace.security import decode_token

log = logging.getLogger("gst_copilot.errors")


async def record_error(
    request: Request, exc: BaseException, request_id: str | None, source: SessionSource | None
) -> None:
    try:
        route = request.scope.get("route")
        auth = request.headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
        claims = decode_token(token or request.cookies.get(SESSION_COOKIE) or "")
        first = (str(exc).strip().splitlines() or [""])[0]
        async with side_session(source) as s:
            s.add(
                ErrorEvent(
                    request_id=(request_id or "")[:64] or None,
                    method=request.method[:10],
                    route=(getattr(route, "path", None) or "unmatched")[:200],
                    error_type=type(exc).__name__[:120],
                    message=first[:300],
                    user_id=claims.user_id if claims else None,
                    org_id=claims.org_id if claims else None,
                )
            )
            await s.commit()
    except Exception:
        log.warning("could not record error event", exc_info=True)
