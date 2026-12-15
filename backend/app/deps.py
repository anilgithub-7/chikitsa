"""Shared dependencies: who is calling, and what they may read.

``current_scope`` is the single place a request turns into a set of readable
rows. Every route that touches patient data depends on it, so none of them has
to remember to narrow a query itself.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import User
from app.scoping import Scope, ScopeError
from app.security import resolve_token

DbSession = Annotated[Session, Depends(get_db)]


def current_user(
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    if not authorization or not authorization.lower().startswith(("token ", "bearer ")):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Sign in first.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raw = authorization.split(" ", 1)[1].strip()
    user = resolve_token(db, raw)
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "That session has expired. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def current_scope(db: DbSession, user: CurrentUser) -> Scope:
    try:
        return Scope.for_user(db, user)
    except ScopeError as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc))


CurrentScope = Annotated[Scope, Depends(current_scope)]


class RateLimiter:
    """A small fixed-window limiter, per user per route.

    In process, so it is per worker -- which is honest for a single-box
    deployment and wrong for several. A multi-worker deployment should move
    this to Redis; the README says so rather than leaving it implied.
    """

    def __init__(self, per_minute: int, name: str) -> None:
        self.per_minute = per_minute
        self.name = name
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        key = request.headers.get("authorization", "") or (
            request.client.host if request.client else "anonymous"
        )
        now = time.monotonic()
        hits = self._hits[f"{self.name}:{key}"]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= self.per_minute:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "That's a lot of requests at once -- give it a minute.",
            )
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


agent_limit = RateLimiter(settings.agent_rate_per_minute, "agent")
auth_limit = RateLimiter(settings.auth_rate_per_minute, "auth")
