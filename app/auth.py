from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from passlib.context import CryptContext

from .supabase_db import one

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
_USER_CACHE: dict[int, tuple[float, dict]] = {}
_AUTH_CACHE_TTL = 120
_SESSION_MAX_AGE = 60 * 60 * 24 * 7


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def _session_secret() -> bytes:
    secret = os.environ.get("SESSION_SECRET") or os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
    if not secret:
        raise HTTPException(status_code=503, detail="SESSION_SECRET is required")
    return secret.encode("utf-8")


def create_session(user_id: int) -> str:
    payload = f"{user_id}:{int(time.time())}".encode("ascii")
    signature = hmac.new(_session_secret(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(payload + b"." + signature).decode("ascii").rstrip("=")


def _session_user_id(token: str) -> int | None:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        payload, signature = raw.rsplit(b".", 1)
        expected = hmac.new(_session_secret(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return None
        user_id_text, created_at_text = payload.decode("ascii").split(":", 1)
        if time.time() - int(created_at_text) > _SESSION_MAX_AGE:
            return None
        return int(user_id_text)
    except (ValueError, TypeError, UnicodeDecodeError):
        return None


def clear_session(token: str | None) -> None:
    # Signed sessions are stateless. Deleting the browser cookie logs the user out.
    return None


def clear_auth_cache() -> None:
    _USER_CACHE.clear()


def get_current_user(session: Annotated[str | None, Cookie()] = None) -> dict:
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user_id = _session_user_id(session)
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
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
