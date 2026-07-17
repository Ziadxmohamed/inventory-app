from __future__ import annotations

import secrets
import time
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from passlib.context import CryptContext

from .supabase_db import one

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
SESSIONS: dict[str, int] = {}
_USER_CACHE: dict[int, tuple[float, dict]] = {}
_AUTH_CACHE_TTL = 120


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = user_id
    return token


def clear_session(token: str | None) -> None:
    if token:
        SESSIONS.pop(token, None)


def clear_auth_cache() -> None:
    _USER_CACHE.clear()


def get_current_user(session: Annotated[str | None, Cookie()] = None) -> dict:
    if not session or session not in SESSIONS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user_id = SESSIONS[session]
    cached = _USER_CACHE.get(user_id)
    if cached and time.time() - cached[0] < _AUTH_CACHE_TTL:
        return cached[1].copy()
    user = one("app_users", id=f"eq.{user_id}")
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    branch = one("branches", branch_code=f"eq.{user.get('branch_id')}")
    user["branch_name"] = (branch or {}).get("branch_name")
    user["is_admin"] = user["role"] == "admin"
    user["can_add_items"] = bool(user["can_add_items"])
    _USER_CACHE[user_id] = (time.time(), user.copy())
    return user


def require_page_user(request: Request) -> dict | RedirectResponse:
    try:
        return get_current_user(request.cookies.get("session"))
    except HTTPException:
        return RedirectResponse("/login", status_code=303)


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return user


def require_add_item(user: dict = Depends(get_current_user)) -> dict:
    if not user["can_add_items"]:
        raise HTTPException(status_code=403, detail="You do not have permission to add items")
    return user
