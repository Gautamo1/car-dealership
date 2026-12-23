from fastapi import Depends
from fastapi import HTTPException
from fastapi import status
from fastapi.security import OAuth2PasswordBearer
from app.models.enums import UserRole
from app.models.user import User

from sqlalchemy.orm import Session

from app.core.jwt import decode_access_token
from app.db.database import get_db
from app.repositories.user_repository import UserRepository

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login",
)

INVALID_CREDENTIALS = "Invalid authentication credentials"


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=INVALID_CREDENTIALS,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    payload = decode_access_token(token)

    if not isinstance(payload, dict):
        raise _unauthorized()

    # Never trust claims for identity/authorisation beyond the user id:
    # a missing, null, boolean, or non-numeric ``sub`` is a 401, not a 500.
    subject = payload.get("sub")
    if isinstance(subject, bool) or subject is None:
        raise _unauthorized()
    try:
        user_id = int(subject)
    except (TypeError, ValueError):
        raise _unauthorized()

    user = UserRepository.get_by_id(
        db,
        user_id,
    )

    if user is None:
        raise _unauthorized()

    return user


def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    # Role comes from the database row, not from the token's ``role`` claim,
    # so a stale/forged claim cannot grant admin privileges.
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )

    return current_user
