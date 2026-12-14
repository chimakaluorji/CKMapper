from datetime import datetime, timedelta, timezone

import jwt
from passlib.context import CryptContext
from app.config import settings
from app.models import User
from app.store import Session

_pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _pwd.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _pwd.verify(password, password_hash)


def _token(sub: str, kind: str, delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": sub, "type": kind, "iat": now, "exp": now + delta}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def create_access_token(email: str) -> str:
    return _token(email, "access", timedelta(minutes=settings.access_token_minutes))


def create_refresh_token(email: str) -> str:
    return _token(email, "refresh", timedelta(days=settings.refresh_token_days))


def decode_token(token: str, kind: str) -> str | None:
    """Return the subject (email) if the token is valid and of the given kind."""
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    if data.get("type") != kind:
        return None
    return data.get("sub")


def seed_admin(db: Session) -> None:
    """Create the single development admin user if missing (only the hash is stored)."""
    exists = db.first(User, {"email": settings.admin_email})
    if exists is None:
        db.add(User(email=settings.admin_email, password_hash=hash_password(settings.admin_password)))
        db.commit()
