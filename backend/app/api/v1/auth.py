import uuid

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import (
    PasswordCheckBusy, create_access_token, create_refresh_token, decode_token, hash_password, verify_password,
)
from app.db.models import User
from app.db.session import get_db
from app.deps import current_user
from app.schemas.auth import LoginIn, RegisterIn, TokenOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "resolveiq_refresh"

# Pre-computed so unknown-email logins cost the same as wrong-password ones.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def _issue(response: Response, user: User) -> TokenOut:
    s = get_settings()
    response.set_cookie(
        COOKIE, create_refresh_token(user.id, user.role), httponly=True, samesite="lax",
        secure=s.environment != "development", max_age=s.refresh_token_days * 86400, path="/api/v1/auth",
    )
    return TokenOut(access_token=create_access_token(user.id, user.role), user=UserOut.model_validate(user))


@router.post("/register", response_model=TokenOut, status_code=201)
@limiter.limit("10/minute")
def register(request: Request, body: RegisterIn, response: Response, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=email, name=body.name, password_hash=hash_password(body.password),
                role="student", language_pref=body.language_pref)
    db.add(user)
    db.commit()
    return _issue(response, user)


@router.post("/login", response_model=TokenOut)
@limiter.limit("10/minute")
def login(request: Request, body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    try:
        ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    except PasswordCheckBusy:
        raise HTTPException(503, "Sign-in is busy right now. Please try again in a moment.")
    if not user or not ok or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    return _issue(response, user)


@router.post("/refresh", response_model=TokenOut)
@limiter.limit("30/minute")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No refresh token")
    try:
        data = decode_token(token, "refresh")
        user = db.get(User, uuid.UUID(data["sub"]))
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token")
    if data.get("scope") == "diag":   # Browser Agent session: short read-only access token, no new cookie
        return TokenOut(access_token=create_access_token(user.id, user.role, scope="diag"), user=UserOut.model_validate(user), diagnostic=True)
    return _issue(response, user)


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/api/v1/auth")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
