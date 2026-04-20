from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional, Dict

from jose import jwt, JWTError

from .config import settings, PREDEFINED_USERS, pwd_context


def authenticate_user(username: str, password: str) -> Optional[Dict[str, str]]:
    u = PREDEFINED_USERS.get(username)
    if not u:
        return None
    # For demo: compare plain stored password (simple)
    # If you want hashed storage, I can convert.
    if password != u["password_plain"]:
        return None
    return {"username": u["username"], "role": u.get("role", "user")}


def create_access_token(subject: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_exp_minutes)
    payload = {"sub": subject, "exp": exp}
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        return payload.get("sub")
    except JWTError:
        return None