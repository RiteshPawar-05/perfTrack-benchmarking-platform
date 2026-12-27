"""Authentication, password hashing, and per-developer session management."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
from uuid import uuid4

import bcrypt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.config import load_env
from backend.app.database import SessionLocal

load_env()

ALGORITHM = "HS256"
SESSION_TTL_HOURS = int(os.environ.get("SESSION_TTL_HOURS", "24"))
SESSION_COOKIE_NAME = "perftrack_session"

_SECRET_FILE = Path(__file__).resolve().parents[1] / ".auth_secret"
_bearer_scheme = HTTPBearer(auto_error=False)


def _load_or_create_secret() -> str:
    env_secret = os.environ.get("PERFTRACK_SECRET_KEY", "").strip()
    if env_secret:
        return env_secret

    try:
        if _SECRET_FILE.is_file():
            stored = _SECRET_FILE.read_text(encoding="utf-8").strip()
            if len(stored) >= 32:
                return stored
        generated = secrets.token_urlsafe(48)
        _SECRET_FILE.write_text(generated, encoding="utf-8")
        return generated
    except OSError:
        return secrets.token_urlsafe(48)


SECRET_KEY = _load_or_create_secret()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    if not password or len(password) < 6:
        raise ValueError("Password must be at least 6 characters long")
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("Password must not exceed 72 bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    encoded = password.encode("utf-8")
    if len(encoded) > 72:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_user_session(db: Session, user: models.User) -> tuple[str, models.UserSession]:
    """Create a persisted server-side session and signed JWT for the developer."""
    now_utc = datetime.now(timezone.utc)
    expires_utc = now_utc + timedelta(hours=SESSION_TTL_HOURS)
    expires_naive = expires_utc.replace(tzinfo=None)

    session_id = uuid4().hex
    session_row = models.UserSession(
        session_id=session_id,
        user_id=user.id,
        expires_at=expires_naive,
        revoked=0,
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)

    token = jwt.encode(
        {
            "sub": str(user.id),
            "sid": session_id,
            "username": user.username,
            "exp": int(expires_utc.timestamp()),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )
    return token, session_row


def _extract_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    if credentials and credentials.scheme.lower() == "bearer" and credentials.credentials:
        return credentials.credentials
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    return None


def get_current_session_and_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> tuple[models.User, models.UserSession]:
    token = _extract_token(request, credentials)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub", ""))
        session_id = str(payload.get("sid", ""))
    except (JWTError, TypeError, ValueError):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    session_row = db.query(models.UserSession).filter(
        models.UserSession.session_id == session_id,
        models.UserSession.user_id == user_id,
        models.UserSession.revoked == 0,
    ).first()

    if not session_row or session_row.expires_at <= _utcnow_naive():
        raise HTTPException(
            status_code=401,
            detail="Session expired or logged out; please sign in again",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(models.User).filter(
        models.User.id == user_id,
        models.User.is_active == 1,
    ).first()

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Account is inactive or not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user, session_row


def get_current_user(
    session_pair: tuple[models.User, models.UserSession] = Depends(
        get_current_session_and_user
    ),
) -> models.User:
    return session_pair[0]


def ensure_auth_schema(target_engine):
    """Create auth tables and add owner_id to pre-existing projects tables."""
    models.Base.metadata.create_all(bind=target_engine)

    inspector = inspect(target_engine)
    if "projects" in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns("projects")}
        if "owner_id" not in columns:
            with target_engine.begin() as conn:
                conn.execute(text("ALTER TABLE projects ADD COLUMN owner_id INTEGER NULL"))
                try:
                    conn.execute(
                        text("CREATE INDEX ix_projects_owner_id ON projects (owner_id)")
                    )
                except Exception:
                    pass
