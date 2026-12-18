"""Production hardening: auth, rate limiting, audit log, metrics, headers.

Bundle D (ADR-0016). Every capability sits behind its own feature toggle
(see :mod:`app.features`):

* ``FEATURE_AUTH`` (default **off**, preserving the zero-config local
  demo): when on, API routes require an ``X-API-Key`` header matching
  ``QA_AGENT_API_KEY`` (constant-time comparison). If auth is on but the
  key is unset the API fails closed with 503 naming the env var.
  Public paths: ``GET /api/health`` (probes), ``/`` and the static
  frontend shell (``/static/*``, ``/assets/*``, favicon) so the UI can
  load and prompt for a key. Everything else under ``/api/`` plus
  ``/docs``, ``/redoc`` and ``/openapi.json`` is protected.
* ``FEATURE_RATE_LIMIT`` (default off): per-client-IP fixed-window
  limit, ``QA_AGENT_RATE_LIMIT`` requests (default 300) per
  ``QA_AGENT_RATE_LIMIT_WINDOW_SECONDS`` (default 60) on ``/api/``
  routes except health. 429 carries ``Retry-After``. In-memory, so it
  is per-process/single-instance only.
* ``FEATURE_AUDIT_LOG`` (default on): mutating API actions
  (POST/PATCH/PUT/DELETE under ``/api/``) are recorded in the SQLite
  ``audit_log`` table (same DB as :mod:`app.storage`): timestamp,
  method, path, status, client IP and auth outcome. Request bodies and
  credentials are never recorded. Retention is bounded to the newest
  ``QA_AGENT_AUDIT_LOG_MAX_ENTRIES`` rows (default 1000).
* ``FEATURE_METRICS`` (default on): in-memory request counters served
  at ``GET /api/metrics``. Per-process/single-instance only.
* ``FEATURE_SECURITY_HEADERS`` (default on): ``X-Content-Type-Options``,
  ``X-Frame-Options`` and ``Referrer-Policy`` on every response.

Deployed mode: ``QA_AGENT_ENV=production`` (aliases ``prod``,
``deployed``; anything else, including unset, is ``local``) locks
runtime feature-toggle overrides so toggles are env-only
(:mod:`app.features` enforces this).
"""

from __future__ import annotations

import contextlib
import hmac
import math
import os
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import storage
from .features import deployed_mode, is_enabled

PUBLIC_PATHS = {"/", "/api/health", "/favicon.ico"}
PUBLIC_PREFIXES = ("/static/", "/assets/")
PROTECTED_PREFIXES = ("/api/", "/docs", "/redoc", "/openapi.json")
MUTATING_METHODS = {"POST", "PATCH", "PUT", "DELETE"}

_AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status INTEGER NOT NULL,
    client TEXT NOT NULL DEFAULT '',
    auth_outcome TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
"""


def environment_name() -> str:
    return "production" if deployed_mode() else "local"


def is_public_path(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# Metrics (in-memory, single-instance)
# ---------------------------------------------------------------------------

_started_at = time.monotonic()
_metrics: dict[str, Counter] = {
    "by_status": Counter(),
    "by_path_group": Counter(),
}
_metrics_total = 0


def _path_group(path: str) -> str:
    parts = [segment for segment in path.split("/") if segment]
    normalised = ["{id}" if segment.isdigit() else segment for segment in parts]
    return "/" + "/".join(normalised[:3]) if normalised else "/"


def record_metric(path: str, status: int) -> None:
    global _metrics_total
    _metrics_total += 1
    _metrics["by_status"][str(status)] += 1
    _metrics["by_path_group"][_path_group(path)] += 1


def metrics_snapshot() -> dict:
    server_errors = sum(count for status, count in _metrics["by_status"].items()
                        if int(status) >= 500)
    client_errors = sum(count for status, count in _metrics["by_status"].items()
                        if 400 <= int(status) < 500)
    return {
        "uptime_seconds": round(time.monotonic() - _started_at, 3),
        "requests_total": _metrics_total,
        "by_status": dict(sorted(_metrics["by_status"].items())),
        "by_path_group": dict(sorted(_metrics["by_path_group"].items())),
        "client_errors": client_errors,
        "server_errors": server_errors,
        "error_rate": round(server_errors / _metrics_total, 6) if _metrics_total else 0.0,
        "environment": environment_name(),
        "deployed": deployed_mode(),
    }


def reset_metrics() -> None:
    """Test helper: clear counters (uptime keeps running)."""
    global _metrics_total
    _metrics_total = 0
    for counter in _metrics.values():
        counter.clear()


# ---------------------------------------------------------------------------
# Rate limiting (in-memory fixed window, single-instance)
# ---------------------------------------------------------------------------

_rate_windows: dict[str, tuple[float, int]] = defaultdict(lambda: (0.0, 0))


def _rate_limit_check(client: str) -> float | None:
    """Return Retry-After seconds when limited, else None."""
    limit = _int_env("QA_AGENT_RATE_LIMIT", 300)
    window = _int_env("QA_AGENT_RATE_LIMIT_WINDOW_SECONDS", 60)
    now = time.monotonic()
    window_start, count = _rate_windows[client]
    if now - window_start >= window:
        window_start, count = now, 0
    count += 1
    _rate_windows[client] = (window_start, count)
    if count > limit:
        return max(1.0, math.ceil(window - (now - window_start)))
    return None


def reset_rate_limits() -> None:
    """Test helper."""
    _rate_windows.clear()


# ---------------------------------------------------------------------------
# Audit log (SQLite, bounded retention; no bodies or secrets)
# ---------------------------------------------------------------------------

def record_audit(*, method: str, path: str, status: int, client: str,
                 auth_outcome: str) -> None:
    max_entries = _int_env("QA_AGENT_AUDIT_LOG_MAX_ENTRIES", 1000)
    # Paths are stored without query strings so nothing sensitive in a
    # query parameter can land in the log.
    clean_path = re.sub(r"\?.*$", "", path)[:300]
    with storage._connect() as connection:
        connection.executescript(_AUDIT_SCHEMA)
        connection.execute(
            "INSERT INTO audit_log (created_at, method, path, status, client, auth_outcome) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(UTC).isoformat(timespec="seconds"), method,
             clean_path, status, client, auth_outcome),
        )
        connection.execute(
            "DELETE FROM audit_log WHERE id NOT IN "
            "(SELECT id FROM audit_log ORDER BY id DESC LIMIT ?)",
            (max_entries,),
        )


def list_audit(limit: int = 100) -> list[dict]:
    with storage._connect() as connection:
        connection.executescript(_AUDIT_SCHEMA)
        rows = connection.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 1000)),),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

def _auth_outcome(request: Request) -> tuple[str, JSONResponse | None]:
    """(outcome, error response or None) for this request."""
    if not is_enabled("auth"):
        return "disabled", None
    if is_public_path(request.url.path):
        return "public", None
    if not request.url.path.startswith(PROTECTED_PREFIXES):
        return "public", None
    expected = os.getenv("QA_AGENT_API_KEY", "")
    if not expected:
        return "misconfigured", JSONResponse(
            status_code=503,
            content={"detail": "Authentication is enabled (FEATURE_AUTH=true) "
                               "but QA_AGENT_API_KEY is not set. Set "
                               "QA_AGENT_API_KEY in the environment, or "
                               "disable FEATURE_AUTH for local use."})
    provided = request.headers.get("x-api-key", "")
    if not provided or not hmac.compare_digest(provided, expected):
        return "rejected", JSONResponse(
            status_code=401,
            content={"detail": "Missing or invalid X-API-Key header."},
            headers={"WWW-Authenticate": "ApiKey"})
    return "ok", None


class HardeningMiddleware(BaseHTTPMiddleware):
    """Auth + rate limiting + metrics + audit + security headers."""

    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path
        client = request.client.host if request.client else ""
        outcome, error = _auth_outcome(request)
        response: Response
        if error is not None:
            response = error
        elif (is_enabled("rate_limit") and path.startswith("/api/")
              and path != "/api/health"):
            retry_after = _rate_limit_check(client or "unknown")
            if retry_after is not None:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Retry later."},
                    headers={"Retry-After": str(int(retry_after))})
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)

        if is_enabled("security_headers"):
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
        if is_enabled("metrics"):
            record_metric(path, response.status_code)
        if (is_enabled("audit_log") and request.method in MUTATING_METHODS
                and path.startswith("/api/")):
            # Audit must never break the request.
            with contextlib.suppress(Exception):
                record_audit(method=request.method, path=path,
                             status=response.status_code, client=client,
                             auth_outcome=outcome)
        return response
