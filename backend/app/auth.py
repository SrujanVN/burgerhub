"""Small stdlib-only password and bearer-token helpers for customer accounts."""
import base64
import hashlib
import hmac
import json
import os
import time

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import User

bearer = HTTPBearer(auto_error=False)


def _secret() -> bytes:
    if not settings.auth_secret or len(settings.auth_secret.encode("utf-8")) < 32:
        raise HTTPException(503, "Customer accounts are not configured. Set AUTH_SECRET to at least 32 characters.")
    return settings.auth_secret.encode("utf-8")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(derived).decode()}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        algorithm, salt, expected = encoded.split("$", 2)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=base64.urlsafe_b64decode(salt), n=2**14, r=8, p=1)
        return algorithm == "scrypt" and hmac.compare_digest(actual, base64.urlsafe_b64decode(expected))
    except (ValueError, TypeError):
        return False


def issue_token(user: User) -> str:
    secret = _secret()
    enc = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")
    header = enc(b'{"alg":"HS256","typ":"JWT"}')
    payload = enc(json.dumps({"sub": str(user.id), "iat": int(time.time()), "exp": int(time.time()) + 60 * 60 * 24 * 14}, separators=(",", ":")).encode())
    signing = f"{header}.{payload}"
    signature = enc(hmac.new(secret, signing.encode(), hashlib.sha256).digest())
    return f"{signing}.{signature}"


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if credentials is None:
        raise HTTPException(401, "Sign in to access this account.", headers={"WWW-Authenticate": "Bearer"})
    try:
        secret = _secret()
        header, payload, signature = credentials.credentials.split(".")
        enc = lambda value: base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")
        signing = f"{header}.{payload}"
        expected = enc(hmac.new(secret, signing.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        header_data = json.loads(base64.urlsafe_b64decode(header + "=="))
        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
        if header_data.get("alg") != "HS256" or int(claims["exp"]) <= int(time.time()):
            raise ValueError("claims")
        user_id = int(claims["sub"])
    except HTTPException:
        raise
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "Invalid or expired sign-in token.", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Account is unavailable.")
    return user


def optional_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User | None:
    if credentials is None:
        return None
    return current_user(credentials, db)
