# Car Dealership Inventory System
**Portfolio:** [gautamo1.github.io](https://gautamo1.github.io) — case studies, architecture diagrams and verification notes.

A full-stack demo for managing vehicle inventory with authentication and role-based access:

- **Backend:** FastAPI + SQLAlchemy (SQLite), JWT bearer auth, bcrypt password hashing.
- **Frontend:** React 19 + Vite + React Router + Tailwind CSS, tested with Vitest and linted with oxlint.

## Features

- Email/password registration and login issuing JWT access tokens (30-minute expiry).
- Two roles: `customer` and `admin`.
  - **Public registration creates customer accounts only.** The API rejects a `role` field in the registration payload (`422`), and the UI has no role selector.
  - **Admin accounts are provisioned out-of-band** by an operator with database access (see below).
- Vehicle catalogue: list, search/filter, view details, purchase (authenticated customers), and admin-only create/update/delete/restock.
- Route guards on the frontend (`ProtectedRoute`, `PublicRoute`, `AdminRoute`).

## Security model

- Passwords are hashed with the `bcrypt` library directly (`bcrypt==5.0.0`); passwords over 72 bytes are rejected at registration rather than silently truncated. `passlib` was removed because it is unmaintained and incompatible with `bcrypt>=5`.
- Authorization reads the user's role from the database row, not from the JWT `role` claim, so a stale or forged claim cannot grant admin access.
- Missing, malformed, null, or non-numeric JWT `sub` values return `401` rather than crashing with a `500`.
- `SECRET_KEY` is required from the environment / `backend/.env`; generate a long random value for anything beyond local use, e.g. `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- CORS is restricted to `http://localhost:5173`.

Known limitations (not addressed here): no refresh-token rotation or revocation list, no login rate limiting/lockout, SQLite is a single local file (not for concurrent production use), no HTTPS enforcement (terminate TLS at a proxy), and the frontend stores the token in `localStorage`.

## Project Structure

- `backend/` – FastAPI app, SQLAlchemy models, repositories, services, tests, and the operator CLI.
  - `app/cli.py` – `create-admin` provisioning command.
  - `app/schemas/auth.py` – request validation (public registration cannot carry a role).
  - `app/dependencies/auth.py` – JWT validation and admin guard.
- `frontend/` – React application, API clients, and Vitest tests.

## Local Setup

### Prerequisites

- Python 3.11+ (verified with 3.11.9)
- Node.js 22.22.2+ and npm (required by the locked Vite 8 / jsdom 30 test toolchain; CI uses Node 22)

### 1. Backend

From the repository root:

```bash
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
```

Create `backend/.env`:

```env
SECRET_KEY=replace-with-a-long-random-secret
```

Run the API from `backend/`:

```bash
uvicorn app.main:app --reload
```

The backend listens on `http://localhost:8000` and exposes `/api/v1`.

#### Provisioning an admin account

Public registration only creates customers. To create an admin (from `backend/`, with the database and `backend/.env` in place):

```bash
# Password is read from ADMIN_PASSWORD, or prompted twice with hidden input.
# Windows (PowerShell):
$env:ADMIN_PASSWORD = "choose-a-strong-password"
python -m app.cli create-admin --username "Site Admin" --email admin@example.com
Remove-Item Env:ADMIN_PASSWORD

# macOS/Linux:
ADMIN_PASSWORD='choose-a-strong-password' python -m app.cli create-admin \
  --username "Site Admin" --email admin@example.com
```

The command hashes the password with bcrypt and inserts an `ADMIN` row into the configured SQLite database. It refuses duplicate emails and invalid input with a non-zero exit code. Never commit the password or `.env`.

### 2. Frontend

```bash
cd frontend
npm ci
npm run dev
```

The frontend runs at `http://localhost:5173` and calls `http://localhost:8000/api/v1`.

## Running Tests and Checks

### Backend (from `backend/`)

```bash
python -m pytest
# or, with the venv at the repo root:
# Windows: ..\venv\Scripts\python.exe -m pytest
# macOS/Linux: ../venv/bin/python -m pytest
```

The test suite sets a throwaway `SECRET_KEY` and uses a disposable SQLite database (`test.db`). The CLI tests inject that disposable test engine/session directly and never touch the app's configured `car_dealership.db`.

### Frontend (from `frontend/`)

```bash
npm run lint
npm test
npm run build
npm audit
```

## Verified Test Report

Recorded after the Phase 2 remediation pass:

| Check | Command | Result |
| --- | --- | --- |
| Backend tests | `python -m pytest -q` (from `backend/`, in venv with pinned deps) | **40 passed**, 7 warnings in ~28s |
| Frontend lint | `npm run lint` | **0 warnings, 0 errors** |
| Frontend tests | `npm test` | **13 files passed, 34 tests passed** |
| Frontend production build | `npm run build` | **Passed** (Vite 8) |
| Frontend dependency audit | `npm audit` | **0 vulnerabilities** (after `npm audit fix` within semver ranges) |

Notes:

- Backend warnings are upstream deprecation warnings (Starlette `TestClient`/`httpx`, Pydantic class-based `config` in `schemas/vehicle.py`, and deprecated `HTTP_422_UNPROCESSABLE_ENTITY` constant in tests); none are failures.
- `python -m pytest` uses the pinned dependencies in `requirements.txt` (`bcrypt==5.0.0`; `passlib` removed).

## Continuous Integration

`.github/workflows/ci.yml` runs on pushes and pull requests:

- **backend:** checkout, Python 3.11, `pip install -r requirements.txt`, `python -m pytest -q` from `backend/`.
- **frontend:** checkout, Node 22, `npm ci`, `npm run lint`, `npm test`, `npm run build`, `npm audit --audit-level=high` from `frontend/`.

## Screenshots

The repository's existing screenshots predate the registration change:

- `image.png` — Login screen.
- `image-1.png` — Historical Register screen **showing the removed role selector**; do not use this screenshot to describe current registration behavior (public registration is customer-only).
- `image-2.png` — Admin dashboard (inventory management controls).
- `image-3.png` — Customer dashboard (purchase flow).

Regenerate `image-1.png` against the current build if refreshed UI screenshots are desired.

## My AI Usage

AI assistance was used to draft documentation, reconstruct the setup guide, and summarize test outcomes. All generated documentation was checked against the implementation and the commands/results recorded above.
