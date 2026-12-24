from fastapi import status

from app.core.jwt import create_access_token
from app.db.test_database import TestingSessionLocal
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository


def _register_and_login(client, email="gautam@example.com"):
    client.post(
        "/api/v1/auth/register",
        json={
            "username": "gautam",
            "email": email,
            "password": "password123",
        },
    )
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "password123"},
    )
    assert response.status_code == status.HTTP_200_OK
    return response.json()["access_token"]


def _auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def test_token_without_sub_is_rejected_with_401(client):
    token = create_access_token({"role": "admin"})

    response = client.get("/api/v1/vehicles", headers=_auth_header(token))

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_token_with_non_numeric_sub_is_rejected_with_401(client):
    token = create_access_token({"sub": "not-a-number", "role": "admin"})

    response = client.get("/api/v1/vehicles", headers=_auth_header(token))

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_token_with_null_sub_is_rejected_with_401(client):
    token = create_access_token({"sub": None})

    response = client.get("/api/v1/vehicles", headers=_auth_header(token))

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_token_for_unknown_user_is_rejected_with_401(client):
    token = create_access_token({"sub": "99999", "role": "admin"})

    response = client.get("/api/v1/vehicles", headers=_auth_header(token))

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_malformed_token_is_rejected_with_401(client):
    response = client.get(
        "/api/v1/vehicles",
        headers=_auth_header("not.a.jwt"),
    )

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_role_claim_does_not_grant_admin(client):
    """Authorisation uses the DB row, not the token's role claim."""
    token = _register_and_login(client, "customer@example.com")

    with TestingSessionLocal() as db:
        user = UserRepository.get_by_email(db, "customer@example.com")
        assert user is not None
        assert user.role == UserRole.CUSTOMER
        forged = create_access_token({"sub": str(user.id), "role": "admin"})

    response = client.post(
        "/api/v1/vehicles",
        headers=_auth_header(forged),
        json={
            "make": "Toyota",
            "model": "Camry",
            "category": "Sedan",
            "year": 2024,
            "price": 35000,
            "stock": 5,
        },
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN

    # Sanity: the real customer token is also forbidden / accepted as expected.
    assert client.get("/api/v1/vehicles", headers=_auth_header(token)).status_code == 200
