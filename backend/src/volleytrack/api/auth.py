"""Optional password of the app (SPEC §5.16, D69): sign in, lock, set, remove.

DE: Optionales Passwort der App: anmelden, sperren, setzen, entfernen.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from volleytrack.core import password as pw
from volleytrack.core.auth import SESSION_COOKIE, get_account, get_current_user, is_signed_in
from volleytrack.db.models import User
from volleytrack.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

Db = Annotated[Session, Depends(get_db)]
Account = Annotated[User, Depends(get_account)]
CurrentUser = Annotated[User, Depends(get_current_user)]

REMEMBER_S = 30 * 24 * 3600
# Browsers may bring a session cookie back after a restart, so the server sets an end too.
# DE: Browser stellen Sitzungs-Cookies nach Neustart teils wieder her, daher auch hier ein Ende.
SESSION_S = 12 * 3600


class AuthStatus(BaseModel):
    password_set: bool
    signed_in: bool


class LoginIn(BaseModel):
    password: str = Field(max_length=pw.MAX_LENGTH)
    remember: bool = False


class PasswordIn(BaseModel):
    current: str | None = Field(default=None, max_length=pw.MAX_LENGTH)
    # None removes the password (DE: None entfernt das Passwort).
    new: str | None = Field(min_length=pw.MIN_LENGTH, max_length=pw.MAX_LENGTH)


def _check(password: str, stored: str) -> None:
    right = pw.brake.check(password, stored)
    if right is None:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too many wrong passwords")
    if not right:
        # Not 401, which means "locked" to the frontend (DE: 401 heißt dort "gesperrt").
        raise HTTPException(status.HTTP_403_FORBIDDEN, "wrong password")


def _sign_in(response: Response, user: User, password_hash: str, remember: bool) -> None:
    lifetime_s = REMEMBER_S if remember else SESSION_S
    response.set_cookie(
        SESSION_COOKIE,
        pw.make_token(user.username, password_hash, lifetime_s),
        max_age=lifetime_s if remember else None,
        path="/api",
        httponly=True,
        samesite="strict",
    )


def _sign_out(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/api", httponly=True, samesite="strict")


@router.get("/status", response_model=AuthStatus)
def auth_status(request: Request, user: Account):
    return AuthStatus(
        password_set=user.password_hash is not None, signed_in=is_signed_in(request, user)
    )


@router.post("/login", response_model=AuthStatus)
def login(body: LoginIn, response: Response, user: Account):
    if user.password_hash is None:
        return AuthStatus(password_set=False, signed_in=True)
    _check(body.password, user.password_hash)
    _sign_in(response, user, user.password_hash, body.remember)
    return AuthStatus(password_set=True, signed_in=True)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    _sign_out(response)


@router.put("/password", response_model=AuthStatus)
def set_password(body: PasswordIn, response: Response, db: Db, user: CurrentUser):
    """Set, change or remove the password; every other browser has to sign in again.

    DE: Passwort setzen, ändern oder entfernen; jeder andere Browser muss sich neu anmelden.
    """
    if user.password_hash is not None:
        _check(body.current or "", user.password_hash)
    user.password_hash = None if body.new is None else pw.hash_password(body.new)
    db.commit()
    if user.password_hash is None:
        _sign_out(response)
    else:
        _sign_in(response, user, user.password_hash, remember=False)
    return AuthStatus(password_set=user.password_hash is not None, signed_in=True)
