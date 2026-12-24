from fastapi import status

from app.db.test_database import TestingSessionLocal
from app.models.user import User


def test_register_user(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "gautam",
            "email": "gautam@example.com",
            "password": "password123",
        },
    )

    assert response.status_code == status.HTTP_201_CREATED
    assert response.json()["role"] == "customer"


def test_duplicate_email(client):
    payload = {
        "username": "gautam",
        "email": "duplicate@example.com",
        "password": "password123",
    }

    response = client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert response.status_code == status.HTTP_201_CREATED

    response = client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert response.json() == {
        "detail": "Email already registered"
    }


def test_password_is_hashed(client):
    payload = {
        "username": "john",
        "email": "john@example.com",
        "password": "password123",
    }

    response = client.post(
        "/api/v1/auth/register",
        json=payload,
    )

    assert response.status_code == 201

    with TestingSessionLocal() as db:
        user = db.query(User).filter(User.email == payload["email"]).first()

        assert user is not None
        assert user.password != payload["password"]
        assert user.password.startswith("$2")


def test_public_registration_rejects_role_field(client):
    """Privilege-escalation regression: role must not be accepted from clients."""
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "attacker",
            "email": "attacker@example.com",
            "password": "password123",
            "role": "admin",
        },
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    with TestingSessionLocal() as db:
        assert db.query(User).filter(User.email == "attacker@example.com").first() is None


def test_public_registration_ignores_role_case_variants(client):
    for role in ("admin", "ADMIN", "Admin"):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "username": f"user-{role.lower()}",
                "email": f"{role.lower()}@example.com",
                "password": "password123",
                "role": role,
            },
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_password_over_bcrypt_limit_is_rejected(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": "longpass",
            "email": "longpass@example.com",
            "password": "a" * 73,
        },
    )
    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
