"""Demo login. Replace with a real user database before any real use."""
import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)


def _user(password: str) -> tuple[bytes, bytes]:
    salt = secrets.token_bytes(16)
    return salt, _hash(password, salt)


USERS = {"alice": _user("alice123"), "bob": _user("bob123")}
_tokens: dict[str, str] = {}  # token -> username; cleared when the server restarts
_bearer = HTTPBearer(auto_error=False)


def login(username: str, password: str) -> str:
    record = USERS.get(username)
    if not record or not hmac.compare_digest(_hash(password, record[0]), record[1]):
        raise HTTPException(401, "Wrong username or password")
    token = secrets.token_urlsafe(32)
    _tokens[token] = username
    return token


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    user = _tokens.get(creds.credentials) if creds else None
    if not user:
        raise HTTPException(401, "Please log in")
    return user
