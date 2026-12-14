from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from app.auth.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.auth.throttle import login_throttle
from app.config import settings
from app.db import get_db
from app.deps import current_user
from app.models import User
from app.store import Session

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "ckmapper_refresh"


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    email: str


def _set_refresh_cookie(response: Response, email: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        create_refresh_token(email),
        max_age=settings.refresh_token_days * 86400,
        httponly=True,
        secure=settings.frontend_origin.startswith("https://"),  # Secure flag as soon as the app is served over HTTPS
        samesite="lax",
        path="/api/auth",
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else '?'}|{body.email.strip().lower()}"
    wait = login_throttle.retry_after(key)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"Too many failed attempts. Try again in {wait} seconds.", headers={"Retry-After": str(wait)})
    user = db.first(User, {"email": body.email})
    if user is None or not verify_password(body.password, user.password_hash):
        login_throttle.failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    login_throttle.success(key)
    _set_refresh_cookie(response, user.email)
    return TokenOut(access_token=create_access_token(user.email), email=user.email)


@router.post("/refresh", response_model=TokenOut)
def refresh(
    response: Response,
    db: Session = Depends(get_db),
    ckmapper_refresh: str | None = Cookie(default=None),
):
    email = decode_token(ckmapper_refresh, "refresh") if ckmapper_refresh else None
    user = db.first(User, {"email": email}) if email else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    _set_refresh_cookie(response, user.email)
    return TokenOut(access_token=create_access_token(user.email), email=user.email)


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"email": user.email, "is_admin": user.is_admin}
