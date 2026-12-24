"""Operator-controlled admin account provisioning.

Public registration can only create CUSTOMER accounts. Admins are created
from a trusted shell / deployment step with database access:

    cd backend
    ..\\venv\\Scripts\\python.exe -m app.cli create-admin \\
        --username "Site Admin" --email admin@example.com

The password is read from the ``ADMIN_PASSWORD`` environment variable when
set, otherwise prompted twice with hidden input. It is never accepted as a
CLI argument (to avoid leaking into shell history / process lists).

The database is the one configured by ``app.db.database`` (SQLite file).
Tests can inject an isolated engine/session factory into ``main`` so they
never touch the developer's configured application database.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from typing import Sequence

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db import database as db_module
from app.db.database import Base
from app.models.enums import UserRole
from app.models.user import User
from app.models.vehicle import Vehicle  # noqa: F401  (register table metadata)
from app.repositories.user_repository import UserRepository


class AdminProvisioningError(RuntimeError):
    """Raised when an admin account cannot be provisioned."""


def provision_admin(
    db: Session,
    *,
    username: str,
    email: str,
    password: str,
) -> User:
    """Create an ADMIN account directly in the database.

    Raises ``AdminProvisioningError`` if the email already exists or the
    input does not satisfy the registration policy.
    """

    username = username.strip()
    email = email.strip()
    if len(username) < 2:
        raise AdminProvisioningError("Username must be at least 2 characters")
    if not email or "@" not in email:
        raise AdminProvisioningError("A valid email address is required")
    if len(password) < 8:
        raise AdminProvisioningError("Password must be at least 8 characters")
    if len(password.encode("utf-8")) > 72 or "\x00" in password:
        raise AdminProvisioningError("Password must be at most 72 bytes and contain no null bytes")

    if UserRepository.get_by_email(db, email) is not None:
        raise AdminProvisioningError(f"Email already registered: {email}")

    return UserRepository.create(
        db=db,
        username=username,
        email=email,
        password=hash_password(password),
        role=UserRole.ADMIN,
    )


def _resolve_password() -> str:
    env_password = os.environ.get("ADMIN_PASSWORD")
    if env_password is not None:
        return env_password
    first = getpass.getpass("Admin password: ")
    second = getpass.getpass("Confirm password: ")
    if first != second:
        raise AdminProvisioningError("Passwords do not match")
    return first


def main(
    argv: Sequence[str] | None = None,
    *,
    engine=None,
    session_factory=None,
) -> int:
    """Run operator CLI commands.

    ``engine`` and ``session_factory`` default to the application database.
    Tests inject a disposable database so CLI coverage cannot mutate real
    local data.
    """
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Operator-only administration tasks for the car dealership backend.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser(
        "create-admin",
        help="Create an ADMIN account (password via ADMIN_PASSWORD env or hidden prompt).",
    )
    create.add_argument("--username", required=True)
    create.add_argument("--email", required=True)

    args = parser.parse_args(argv)

    if args.command == "create-admin":
        target_engine = engine if engine is not None else db_module.engine
        target_session_factory = (
            session_factory if session_factory is not None else db_module.SessionLocal
        )
        Base.metadata.create_all(bind=target_engine)
        try:
            password = _resolve_password()
            with target_session_factory() as db:
                user = provision_admin(
                    db,
                    username=args.username,
                    email=args.email,
                    password=password,
                )
        except AdminProvisioningError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Created admin account id={user.id} email={user.email}")
        return 0

    return 1  # pragma: no cover - argparse rejects unknown commands


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
