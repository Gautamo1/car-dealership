import pytest
from fastapi import status

from app.cli import AdminProvisioningError, main, provision_admin
from app.core.security import verify_password
from app.db.test_database import TestingSessionLocal
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository


def test_provision_admin_creates_hashed_admin_account(client):
    with TestingSessionLocal() as db:
        user = provision_admin(
            db,
            username="Site Admin",
            email="ops@example.com",
            password="strongpass123",
        )
        assert user.role == UserRole.ADMIN
        assert user.password != "strongpass123"
        assert verify_password("strongpass123", user.password)

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ops@example.com", "password": "strongpass123"},
    )
    assert response.status_code == status.HTTP_200_OK
    token = response.json()["access_token"]

    # Provisioned admin can perform admin-only actions.
    response = client.post(
        "/api/v1/vehicles",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "make": "Honda",
            "model": "Civic",
            "category": "Sedan",
            "year": 2024,
            "price": 28000,
            "stock": 3,
        },
    )
    assert response.status_code == status.HTTP_201_CREATED


def test_provision_admin_rejects_existing_email(client):
    with TestingSessionLocal() as db:
        provision_admin(
            db,
            username="First",
            email="ops@example.com",
            password="strongpass123",
        )
        with pytest.raises(AdminProvisioningError, match="already registered"):
            provision_admin(
                db,
                username="Second",
                email="ops@example.com",
                password="strongpass123",
            )


@pytest.mark.parametrize(
    "username,email,password",
    [
        ("a", "ok@example.com", "strongpass123"),
        ("admin", "not-an-email", "strongpass123"),
        ("admin", "ok@example.com", "short"),
        ("admin", "ok@example.com", "x" * 73),
    ],
)
def test_provision_admin_validates_input(client, username, email, password):
    with TestingSessionLocal() as db:
        with pytest.raises(AdminProvisioningError):
            provision_admin(
                db,
                username=username,
                email=email,
                password=password,
            )


EMAIL = "cli-admin@example.com"


def _delete_cli_user():
    from app.db.database import SessionLocal

    with SessionLocal() as db:
        db.query(User).filter(User.email == EMAIL).delete()
        db.commit()


def test_cli_create_admin_uses_configured_database(client, monkeypatch, capsys):
    # The CLI writes to the app's configured database (car_dealership.db).
    # Clean only our test account before/after so a developer's local data is
    # left untouched.
    monkeypatch.setenv("ADMIN_PASSWORD", "cliadmintest123")
    _delete_cli_user()
    try:
        exit_code = main(
            [
                "create-admin",
                "--username",
                "CLI Admin",
                "--email",
                EMAIL,
            ]
        )
        assert exit_code == 0
        assert "Created admin account" in capsys.readouterr().out

        from app.db.database import SessionLocal

        with SessionLocal() as db:
            user = db.query(User).filter(User.email == EMAIL).first()
            assert user is not None
            assert user.role == UserRole.ADMIN
            assert verify_password("cliadmintest123", user.password)

        # Second run fails cleanly rather than duplicating the account.
        exit_code = main(
            [
                "create-admin",
                "--username",
                "CLI Admin",
                "--email",
                EMAIL,
            ]
        )
        assert exit_code == 1
        assert "already registered" in capsys.readouterr().err
    finally:
        _delete_cli_user()


def test_cli_create_admin_short_password_fails_cleanly(client, monkeypatch, capsys):
    email = "cli-short@example.com"

    def _delete():
        from app.db.database import SessionLocal

        with SessionLocal() as db:
            db.query(User).filter(User.email == email).delete()
            db.commit()

    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    _delete()
    try:
        exit_code = main(
            [
                "create-admin",
                "--username",
                "CLI Admin",
                "--email",
                email,
            ]
        )
        assert exit_code == 1
        assert "at least 8" in capsys.readouterr().err
        from app.db.database import SessionLocal

        with SessionLocal() as db:
            assert UserRepository.get_by_email(db, email) is None
    finally:
        _delete()
