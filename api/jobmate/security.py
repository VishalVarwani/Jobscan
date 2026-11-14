"""Password hashing, session tokens, auth dependencies and a small rate limiter."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import Resume, User

COOKIE = "jobmate_session"
_hasher = PasswordHasher()  # argon2id with library defaults
_settings = get_settings()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def issue_session(response: Response, user: User) -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": user.id, "iat": now, "exp": now + timedelta(hours=_settings.jwt_ttl_hours)},
        _settings.jwt_secret,
        algorithm="HS256",
    )
    # httpOnly: page scripts can never read the session, unlike v1's localStorage identity.
    response.set_cookie(
        COOKIE,
        token,
        max_age=_settings.jwt_ttl_hours * 3600,
        httponly=True,
        secure=_settings.cookie_secure,
        samesite=_settings.cookie_samesite,  # type: ignore[arg-type]
        path="/",
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        payload = jwt.decode(token, _settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return db.get(User, payload.get("sub"))


def current_user(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to use this feature.")
    return user


def optional_resume(user: User | None = Depends(optional_user), db: Session = Depends(get_db)) -> Resume | None:
    if user is None:
        return None
    return db.scalar(select(Resume).where(Resume.user_id == user.id))


def require_resume(resume: Resume | None = Depends(optional_resume), _: User = Depends(current_user)) -> Resume:
    if resume is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload a résumé first.")
    return resume


class RateLimiter:
    """Sliding-window limiter, in memory. Enough for one instance; swap for Redis to scale out."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > window_s:
                hits.popleft()
            if len(hits) >= limit:
                retry = int(window_s - (now - hits[0])) + 1
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "Too many requests. Give it a moment.",
                    headers={"Retry-After": str(retry)},
                )
            hits.append(now)


limiter = RateLimiter()


def _client_key(request: Request, user: User | None) -> str:
    if user is not None:
        return f"u:{user.id}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def limit_search(request: Request, user: User | None = Depends(optional_user)) -> None:
    limiter.check(f"search:{_client_key(request, user)}", _settings.rate_limit_search_per_min)


def limit_ai(request: Request, user: User | None = Depends(optional_user)) -> None:
    limiter.check(f"ai:{_client_key(request, user)}", _settings.rate_limit_ai_per_min)


def limit_auth(request: Request) -> None:
    limiter.check(f"auth:{_client_key(request, None)}", 10)
