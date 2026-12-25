"""Authentication & authorisation dependencies (lot 03).

- Session cookie `soma_session` (HttpOnly, SameSite=Lax) backed by the
  `auth_sessions` table — token stored as SHA-256 hash only.
- Roles: admin / manager / employee. Only admin & manager may approve HITL.
- Tenant isolation: every persisted row carries org_id; queries are scoped.
"""

import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, Response, status

from . import db
from .config import get_settings
from .db import User
from .schemas import UserOut

COOKIE_NAME = "soma_session"
APPROVER_ROLES = ("admin", "manager")


def _cookie_flags(request: Request | None) -> tuple[str, bool]:
    """Return (samesite, secure) for the session cookie.

    Cross-site deployments — frontend and backend on different hosts, e.g.
    two *.vercel.app domains (vercel.app is a public suffix, so each subdomain
    is its own site) — require SameSite=None + Secure, otherwise the browser
    drops the cookie on credentialed fetches and every endpoint returns 401.
    Detected automatically from the Origin header; AUTH_COOKIE_SAMESITE
    overrides. No Domain attribute: host-only cookie on the API domain.
    """
    settings = get_settings()
    samesite = settings.auth_cookie_samesite
    # Behind Vercel the TLS is terminated at the edge: honour
    # X-Forwarded-Proto so secure/SameSite=None is still applied.
    scheme = (
        request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        if request is not None
        else "http"
    )
    secure = settings.auth_cookie_secure or scheme == "https"

    if samesite is None:
        origin = request.headers.get("origin") if request is not None else None
        cross_site = False
        if origin:
            try:
                cross_site = (
                    urlparse(origin).hostname != request.url.hostname  # type: ignore[union-attr]
                )
            except ValueError:
                cross_site = False
        samesite = "none" if (cross_site and scheme == "https") else "lax"
    if samesite == "none":
        secure = True
    return samesite, secure


def set_session_cookie(response: Response, token: str, request: Request | None = None) -> None:
    samesite, secure = _cookie_flags(request)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=get_settings().session_ttl_hours * 3600,
        httponly=True,
        samesite=samesite,  # type: ignore[arg-type]
        secure=secure,
        path="/",
    )


def clear_session_cookie(response: Response, request: Request | None = None) -> None:
    samesite, secure = _cookie_flags(request)
    response.delete_cookie(
        COOKIE_NAME, path="/", samesite=samesite, secure=secure  # type: ignore[arg-type]
    )


def current_user(request: Request) -> User:
    """FastAPI dependency: resolve the session cookie to a User (401 else)."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentification requise")
    user = db.get_user_by_token(token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session invalide ou expirée")
    return user


def require_approver(user: User = Depends(current_user)) -> User:
    """Only admin/manager roles may approve or reject HITL actions."""
    if user.role not in APPROVER_ROLES:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Votre rôle ne permet pas de valider des actions",
        )
    return user


def user_out(user: User) -> UserOut:
    org = db.get_organization(user.org_id)
    return UserOut(
        id=user.id,
        org_id=user.org_id,
        org_name=org.name if org else "",
        name=user.name,
        email=user.email,
        role=user.role,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# Rate limiting — sliding window per organisation (lot 03)
# ---------------------------------------------------------------------------

_hits: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(user: User = Depends(current_user)) -> User:
    """Throttle /run and /approve per organisation (in-memory, single worker —
    consistent with the documented 1-worker deployment for SSE sessions)."""
    limit = get_settings().rate_limit_per_minute
    if limit <= 0:
        return user
    now = time.monotonic()
    window = _hits[user.org_id]
    while window and now - window[0] > 60.0:
        window.popleft()
    if len(window) >= limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Limite de requêtes atteinte pour votre organisation — réessayez dans une minute",
        )
    window.append(now)
    return user
