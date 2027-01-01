"""HTTP gates that run before a route: errors, workspace scope, and security headers.

CORS is added last so it wraps every response, including the JSON errors this
module returns when a workspace id is missing or a plan is locked.
"""
from collections import defaultdict, deque
import logging
import threading
import time

from fastapi import Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import auth, config, workspaces
from .db import current_db

logger = logging.getLogger("studyflow")
_hits = defaultdict(deque)
_hits_lock = threading.Lock()

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


def _client_ip(request: Request) -> str:
    """The visitor's address, using the first forwarded hop when a proxy set one."""
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")


def _rate_limited(ip: str) -> bool:
    """True when this address has already used its requests for the current minute."""
    now = time.monotonic()
    with _hits_lock:
        window = _hits[ip]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= config.RATE_LIMIT_PER_MINUTE:
            return True
        window.append(now)
        return False


async def workspace_scope(request: Request, call_next):
    """Attach the workspace database to the request, or refuse the call.

    An unhandled error would be answered outside the CORS middleware, and the browser would
    then report a CORS block that hides the real failure. Answer it here instead.
    """
    try:
        return await _scoped_request(request, call_next)
    except Exception:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "StudyFlow hit a server error. Please try again."}, status_code=500)


async def _scoped_request(request: Request, call_next):
    """Check rate limit, workspace id, and saved-plan ownership, then run the route."""
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api/") or path == "/api/health":
        return await call_next(request)
    if _rate_limited(_client_ip(request)):
        return JSONResponse({"detail": "Too many requests. Wait a minute and try again."}, status_code=429)
    workspace = request.headers.get("x-workspace", "").lower()
    if not config.WORKSPACE_ID.match(workspace):
        return JSONResponse({"detail": "Missing or invalid workspace id."}, status_code=400)
    try:
        user = auth.user_from_header(request.headers.get("authorization", ""))
    except auth.InvalidToken as error:
        logger.warning("Rejected sign-in token: %s", error)
        return JSONResponse({"detail": "Your sign-in has expired. Please sign in again.", "code": "signed_out"}, status_code=401)
    # A plan saved to an account opens only for that account. Claiming handles its own checks.
    if path != "/api/account/claim":
        owner = workspaces._owner(workspace)
        if owner and owner != user:
            return JSONResponse({"detail": "This plan is saved to an account. Sign in to open it.", "code": "owned"}, status_code=403)
    db_path = None
    # The account routes only read and write who owns a plan, so they never start one. A new account's
    # plan is made by its first real request; signing in to an existing one makes nothing.
    if path not in ("/api/account", "/api/account/claim"):
        # A signed-in person has their own daily allowance, so a busy shared network
        # (a school, a campus) never stops them opening or saving their plan.
        try:
            db_path = workspaces._workspace_db(workspace, f"user:{user}" if user else _client_ip(request))
        except workspaces.TooManyNewWorkspaces:
            return JSONResponse({"detail": "Several new plans have been started from your network today. "
                                           "Please try again tomorrow, or sign in to open a saved plan.",
                                 "code": "too_many_new"}, status_code=429)
        if db_path is None:
            return JSONResponse({"detail": "StudyFlow's test is full right now. Please try again later."}, status_code=503)
    request.state.workspace = workspace
    request.state.network = workspaces._ip_key(_client_ip(request))
    token = current_db.set(db_path)
    user_token = workspaces.current_user.set(user)
    try:
        return await call_next(request)
    finally:
        workspaces.current_user.reset(user_token)
        current_db.reset(token)


async def security_headers(request: Request, call_next):
    """Add headers that keep a JSON API from being framed or treated as a document."""
    # The API only returns JSON, so it can forbid everything a browser might otherwise load or frame.
    response = await call_next(request)
    docs_page = request.url.path in ("/docs", "/redoc")  # FastAPI's own docs pages load scripts from a CDN.
    for name, value in SECURITY_HEADERS.items():
        if not (docs_page and name == "Content-Security-Policy"):
            response.headers.setdefault(name, value)
    return response


def install(app):
    """Register middleware in the same order the old single-file app used."""
    app.middleware("http")(workspace_scope)
    app.middleware("http")(security_headers)
    # Added last so it wraps everything: error responses from the workspace check still carry CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.ALLOWED_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Workspace", "Authorization"],
    )
