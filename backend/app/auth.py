"""Authentication & authorisation dependencies (lot 03).

- Session cookie `soma_session` (HttpOnly, SameSite=Lax) backed by the
  `auth_sessions` table — token stored as SHA-256 hash only.
- Roles: admin / manager / employee. Only admin & manager may approve HITL.
- Tenant isolation: every persisted row carries org_id; queries are scoped.
"""

import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request, Response, status

from . import db
from .config import get_settings
from .db import User
from .schemas import UserOut

COOKIE_NAME = "soma_session"
APPROVER_ROLES = ("admin", "manager")


def set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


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
