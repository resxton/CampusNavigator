from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import User
from app.services.auth_service import decode_access_token

_bearer = HTTPBearer(auto_error=False)

__all__ = ["get_db", "get_current_user", "get_optional_user", "get_current_admin", "get_routing_db", "get_optional_routing_user"]


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Like get_current_user, but also requires is_admin — use on every /admin/* route.

    A valid Bearer token alone (i.e. any registered mobile-app user) is NOT enough:
    /auth/register is public, so without this check any self-registered user would
    get full write access to /admin/*.
    """
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User | None:
    """Return User if a valid Bearer token is provided, else None. Never raises."""
    if credentials is None:
        return None
    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        return None
    return db.query(User).filter(User.id == user_id).one_or_none()


def get_routing_db(db: Session = Depends(get_db)):
    """Configure the shared request session before optional-user/endpoint SELECTs.

    A pre-existing transaction (e.g. a caller's edits in a test) remains uncached and
    untouched. Normal HTTP routing uses one connection and a coherent committed snapshot.
    """
    if db.in_transaction():
        yield db
        return
    isolation = "REPEATABLE READ" if db.get_bind().dialect.name == "postgresql" else "SERIALIZABLE"
    db.connection(execution_options={"isolation_level": isolation})
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SET TRANSACTION READ ONLY"))
    db.info["routing_snapshot"] = True
    try:
        yield db
    finally:
        db.info.pop("routing_snapshot", None)


def get_optional_routing_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_routing_db),
) -> User | None:
    return get_optional_user(credentials=credentials, db=db)
