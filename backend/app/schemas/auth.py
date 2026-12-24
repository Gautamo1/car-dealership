from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.models.enums import UserRole


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=72)


class RegisterRequest(BaseModel):
    """Public self-service registration.

    Deliberately has no ``role`` field: every self-registered account is a
    customer. Admin accounts are provisioned only by an operator via
    ``python -m app.cli create-admin``. ``extra="forbid"`` rejects attempts to
    smuggle a role (or any other unexpected field) into the payload.
    """

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=2, max_length=50)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    @field_validator("username")
    @classmethod
    def strip_username(cls, value: str) -> str:
        stripped = value.strip()
        if len(stripped) < 2:
            raise ValueError("Username must be at least 2 characters")
        return stripped

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        # bcrypt only uses the first 72 bytes and bcrypt>=5 rejects longer input.
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes")
        if "\x00" in value:
            raise ValueError("Password must not contain null bytes")
        return value


# Kept for callers that need the role enum (e.g. admin provisioning / tests).
DEFAULT_PUBLIC_ROLE = UserRole.CUSTOMER
