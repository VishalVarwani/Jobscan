from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Resume, User
from ..schemas import LoginRequest, SignupRequest, UserOut
from ..security import (
    clear_session,
    current_user,
    hash_password,
    issue_session,
    limit_auth,
    optional_user,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Verified against when the email is unknown, so "no such user" and "wrong password"
# cost the same time and return the same message.
_DUMMY_HASH = hash_password("timing-equaliser")


def _out(db: Session, user: User) -> UserOut:
    has_resume = db.scalar(select(Resume.id).where(Resume.user_id == user.id)) is not None
    return UserOut(id=user.id, email=user.email, name=user.name, has_resume=has_resume)


@router.post("/signup", response_model=UserOut, status_code=201, dependencies=[Depends(limit_auth)])
def signup(body: SignupRequest, response: Response, db: Session = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    user = User(
        email=email,
        name=body.name.strip() or email.split("@")[0],
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with that email already exists.") from None
    issue_session(response, user)
    return _out(db, user)


@router.post("/login", response_model=UserOut, dependencies=[Depends(limit_auth)])
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)) -> UserOut:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    valid = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password.")
    issue_session(response, user)
    return _out(db, user)


@router.post("/logout", status_code=204)
def logout(response: Response) -> None:
    clear_session(response)


@router.get("/me", response_model=UserOut | None)
def me(user: User | None = Depends(optional_user), db: Session = Depends(get_db)) -> UserOut | None:
    return _out(db, user) if user else None


@router.delete("/me", status_code=204)
def delete_account(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)) -> None:
    """Delete the account and everything attached to it (résumé, tracker, fit reports)."""
    db.delete(user)
    db.commit()
    clear_session(response)
