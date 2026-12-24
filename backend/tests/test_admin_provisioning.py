import pytest
from fastapi import status

from app.cli import AdminProvisioningError, main, provision_admin
from app.core.security import verify_password
from app.db.test_database import TestingSessionLocal, test_engine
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


def test_cli_create_admin_uses_injected_database(client, monkeypatch, capsys):
    # CLI runs against the disposable test engine, never the developer's
    # configured application database. The client fixture drops test tables
    # before and after this test.
    monkeypatch.setenv("ADMIN_PASSWORD", "cliadmintest123")
    exit_code = main(
        [
            "create-admin",
            "--username",
            "CLI Admin",
            "--email",
            EMAIL,
        ],
        engine=test_engine,
        session_factory=TestingSessionLocal,
    )
    assert exit_code == 0
    assert "Created admin account" in capsys.readouterr().out

    with TestingSessionLocal() as db:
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
        ],
        engine=test_engine,
        session_factory=TestingSessionLocal,
    )
    assert exit_code == 1
    assert "already registered" in capsys.readouterr().err


def test_cli_create_admin_short_password_fails_cleanly(client, monkeypatch, capsys):
    email = "cli-short@example.com"
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    exit_code = main(
        [
            "create-admin",
            "--username",
            "CLI Admin",
            "--email",
            email,
        ],
        engine=test_engine,
        session_factory=TestingSessionLocal,
    )
    assert exit_code == 1
    assert "at least 8" in capsys.readouterr().err

    with TestingSessionLocal() as db:
        assert UserRepository.get_by_email(db, email) is None
