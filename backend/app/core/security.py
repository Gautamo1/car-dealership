"""Password hashing helpers.

Uses the ``bcrypt`` library directly. The previous ``passlib`` wrapper is
unmaintained and incompatible with ``bcrypt>=5`` (registration raised
``ValueError`` at runtime), so it was removed.
"""

import bcrypt


def hash_password(password: str) -> str:
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except (ValueError, TypeError):
        # Malformed/legacy hash or invalid input — treat as a failed login.
        return False
