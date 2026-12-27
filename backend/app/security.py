import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from datetime import timedelta
from functools import lru_cache

import jwt
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .config import get_settings
from .models import utcnow

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    _, salt, digest = stored.split("$")
    actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=_N, r=_R, p=_P)
    return hmac.compare_digest(actual, base64.b64decode(digest))


def issue_token(user_id, token_version: int) -> str:
    s = get_settings()
    return jwt.encode(
        {"sub": str(user_id), "ver": token_version, "exp": utcnow() + timedelta(minutes=s.jwt_expire_minutes)},
        s.jwt_secret, algorithm="HS256",
    )


@lru_cache
def _jwks(url: str):
    return jwt.PyJWKClient(f"{url.rstrip('/')}/auth/v1/.well-known/jwks.json")


def decode_token(token: str) -> dict:
    s = get_settings()
    try:
        if s.auth_mode == "local":
            return jwt.decode(token, s.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
        options = {"require": ["exp", "sub"]}
        if s.supabase_jwt_secret:
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"],
                              audience="authenticated", options=options)
        key = _jwks(s.supabase_url).get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["ES256", "RS256"], audience="authenticated", options=options)
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired session")


def _fernet() -> Fernet:
    s = get_settings()
    key = s.encryption_key or base64.urlsafe_b64encode(hashlib.sha256(s.jwt_secret.encode()).digest()).decode()
    return Fernet(key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return ""


class RateLimiter:
    """In-process sliding window. Use a shared store if you run several API instances."""

    def __init__(self, limit: int, seconds: int):
        self.limit, self.seconds = limit, seconds
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.seconds:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many attempts. Try again later.")
        q.append(now)
