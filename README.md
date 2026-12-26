# Car Dealership Inventory System

**Portfolio:** [gautamo1.github.io](https://gautamo1.github.io)

A full-stack inventory and purchase demo for a car dealership, with JWT authentication and role-based access:

- **Backend:** FastAPI + SQLAlchemy (SQLite), JWT bearer tokens, bcrypt password hashing.
- **Frontend:** React 19 + Vite + React Router + Tailwind CSS, tested with Vitest and linted with oxlint.

**The problem it addresses.** A dealership needs to list vehicles, let customers search and purchase, and let staff manage inventory — with real separation between customers and administrators. The interesting part is the access-control boundary: public registration must only ever create customers, admin accounts are provisioned out of band, and authorization reads the user's role from the database rather than trusting anything in the request body or token claims.

**What is in this repository**

- `backend/` — layered FastAPI application (routes → services → repositories → models), JWT auth, an operator CLI for admin provisioning, and pytest tests.
- `frontend/` — React single-page app with route guards, inventory and purchase UI, and Vitest tests.
- `image*.png` — screenshots (see [Screenshots](#screenshots)).

## Features

- Email/password registration and login issuing JWT access tokens (30-minute expiry).
- Two roles: `customer` and `admin`.
  - **Public registration creates customer accounts only.** The registration schema has no role field; sending one is rejected with `422` and the UI has no role selector.
  - **Admin accounts are provisioned out of band** with an operator CLI (`python -m app.cli create-admin`).
- Vehicle catalogue: list, multi-field search/filter (make, model, category, year, price range), view details, purchase as an authenticated customer, and admin-only create, update, delete and restock.
- Frontend route guards (`ProtectedRoute`, `PublicRoute`, `AdminRoute`) and role-aware navigation.

## Architecture

```mermaid
flowchart LR
  subgraph FE["Frontend — React 19 + Vite"]
    UI["Pages and components"] --> Guard["Route guards"]
    Guard --> Client["API client (axios)"]
  end

  subgraph BE["Backend — FastAPI"]
    API["api/v1 routes"] --> Dep["dependencies/auth<br/>JWT → current user"]
    Dep --> Svc["services"]
    API --> Svc
    Svc --> Repo["repositories"]
    Schema["schemas (Pydantic)"] --- API
  end

  CLI["Operator CLI<br/>python -m app.cli create-admin"] --> Repo
  Client -->|"Authorization: Bearer JWT"| API
  Repo --> DB[("SQLite<br/>car_dealership.db")]
```

### Request flow and authorization

1. A request reaches a route in `backend/app/api/v1/` (`auth.py` for registration/login, `vehicles.py` for inventory).
2. Pydantic schemas validate the payload. `Auth` schemas deliberately define no `role` for registration, so admin self-registration is structurally impossible.
3. `backend/app/dependencies/auth.py` decodes the JWT, loads the user row from the database and builds the current-user object. Authorization checks use the role stored in that row, not a `role` claim in the token.
4. Services implement business rules (`purchase` rejects out-of-stock vehicles with `400`; `restock` requires a positive quantity) and call repositories for SQLAlchemy operations.
5. Responses are serialised through `VehicleResponse` / user schemas.

### Engineering decisions

- **No role in the public signup schema.** Removing the field entirely is stronger than validating it: a client cannot self-assign admin.
- **Operator CLI for admins.** `create-admin` keeps admin provisioning under an operator with database access. The password is read from `ADMIN_PASSWORD` or prompted twice with hidden input; it is never accepted as a command-line argument.
- **Direct `bcrypt` hashing.** Passwords are hashed with `bcrypt==5.0.0` directly; passwords over bcrypt's 72-byte limit are rejected at registration rather than silently truncated.
- **Defensive JWT parsing.** Missing, malformed, null or non-numeric `sub` claims return `401`, not `500`.
- **Database-backed role checks.** A stale or forged token claim cannot grant admin access because the role comes from the user row.
- **CORS restricted** to `http://localhost:5173`.

## Project structure

```text
car-dealership/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, CORS, router wiring
│   │   ├── cli.py                  # `create-admin` operator provisioning
│   │   ├── api/v1/                 # auth.py, vehicles.py
│   │   ├── core/                   # config.py, jwt.py, security.py (bcrypt)
│   │   ├── db/                     # SQLAlchemy engine/session + test database helper
│   │   ├── dependencies/auth.py    # current-user resolution + admin guard
│   │   ├── models/                 # User, Vehicle, enums
│   │   ├── repositories/           # DB access for users and vehicles
│   │   ├── schemas/                # Pydantic request/response models
│   │   └── services/               # auth and vehicle business logic
│   └── tests/                      # pytest suite (auth, roles, JWT, CLI, vehicles)
├── frontend/                       # React app, API client, Vitest tests
├── requirements.txt                # backend dependencies
├── image.png, image-2.png, image-3.png
├── image-1.png                     # historical screenshot (see Screenshots)
├── LICENSE
└── .github/workflows/ci.yml
```

## Local setup

### Prerequisites

- Python 3.11+ (tests were run on 3.12; CI uses 3.11)
- Node.js 22.22.2+ and npm (required by the locked Vite 8 / jsdom 30 test toolchain; CI uses Node 22)

### 1. Backend

From the repository root:

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# macOS/Linux: source venv/bin/activate

pip install -r requirements.txt
```

Create `backend/.env`:

```env
SECRET_KEY=replace-with-a-long-random-secret
```

Generate a long random value for anything beyond local use, for example `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

Run the API from `backend/`:

```bash
uvicorn app.main:app --reload
```

The backend listens on `http://localhost:8000` and exposes routes under `/api/v1`.

#### Provisioning an admin account

Public registration only creates customers. To create an admin (from `backend/`, with the database and `backend/.env` in place):

```bash
# Windows (PowerShell)
$env:ADMIN_PASSWORD = "choose-a-strong-password"
python -m app.cli create-admin --username "Site Admin" --email admin@example.com
Remove-Item Env:ADMIN_PASSWORD

# macOS/Linux
ADMIN_PASSWORD='choose-a-strong-password' python -m app.cli create-admin \
  --username "Site Admin" --email admin@example.com
```

If `ADMIN_PASSWORD` is not set, the CLI prompts twice with hidden input. It refuses duplicate emails and invalid input with a non-zero exit code. Never commit the password or `.env`.

### 2. Frontend

```bash
cd frontend
npm ci
npm run dev
```

The frontend runs at `http://localhost:5173` and calls `http://localhost:8000/api/v1`.

## API overview

All vehicle routes are prefixed with `/api/v1`.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | Public | Create a customer account (role field rejected) |
| `POST` | `/auth/login` | Public | Obtain a JWT access token |
| `GET` | `/vehicles` | Public | List vehicles |
| `GET` | `/vehicles/search` | Public | Filter by make, model, category, year, min/max price |
| `GET` | `/vehicles/{id}` | Public | Vehicle details |
| `POST` | `/vehicles` | Admin | Create a vehicle |
| `PUT` | `/vehicles/{id}` | Admin | Update a vehicle |
| `DELETE` | `/vehicles/{id}` | Admin | Delete a vehicle |
| `POST` | `/vehicles/{id}/purchase` | Authenticated customer | Purchase one unit; `400` when out of stock |
| `POST` | `/vehicles/{id}/restock` | Admin | Increase stock by a positive quantity |

Validation rules: `year >= 1886`, `price > 0`, `stock >= 0` on create, and `quantity > 0` on restock.

## Testing and checks

### Backend (from `backend/`)

```bash
python -m pytest
```

The suite sets a throwaway `SECRET_KEY` and uses a disposable SQLite database (`test.db`). CLI tests inject that disposable engine/session directly and never touch the configured `car_dealership.db`.

### Frontend (from `frontend/`)

```bash
npm run lint
npm test
npm run build
npm audit
```

### Recorded local results

| Check | Result |
| --- | --- |
| Backend `python -m pytest -q` | **40 passed** (7 warnings from upstream Starlette/Pydantic deprecations) |
| Frontend `npm run lint` (oxlint) | 0 warnings, 0 errors |
| Frontend `npm test` (Vitest) | **13 files passed, 34 tests passed** |
| Frontend `npm run build` (Vite 8) | Passed |
| Frontend `npm audit` | 0 vulnerabilities |

Backend coverage includes registration (including attempts to smuggle a `role`), login, bcrypt password policy, JWT parsing and malformed tokens, protected routes, admin-only operations, restock validation and admin provisioning. Frontend tests cover components, route guards and API interactions.

### CI

`.github/workflows/ci.yml` runs on pushes and pull requests:

- **backend:** Python 3.11, `pip install -r requirements.txt`, `python -m pytest -q` from `backend/`.
- **frontend:** Node 22, `npm ci`, `npm run lint`, `npm test`, `npm run build`, `npm audit --audit-level=high` from `frontend/`.

## Screenshots

| Login | Admin dashboard | Customer view |
| --- | --- | --- |
| ![Login](image.png) | ![Admin dashboard](image-2.png) | ![Customer dashboard](image-3.png) |

`image-1.png` is a historical registration screenshot that still shows the removed role selector; it does not describe current behaviour (public registration is customer-only) and should be replaced if refreshed screenshots are taken.

## Limitations and security notes

- No refresh-token rotation, revocation list, or logout invalidation beyond the client discarding the token.
- No login rate limiting or account lockout.
- SQLite is a single local file and is not intended for concurrent production use; SQLite-specific defaults are used for local development.
- No HTTPS enforcement; terminate TLS at a proxy in a real deployment.
- The frontend stores the JWT in `localStorage`, which has XSS implications; an HttpOnly cookie strategy would be safer for production.
- No pagination on the vehicle list and no dedicated database migration tool (tables are created from SQLAlchemy metadata).
- No email verification or password reset flow.

## Future improvements

- Rate limiting and lockout on login/registration, and refresh-token rotation or server-side session revocation.
- PostgreSQL support and Alembic migrations for production deployments.
- Pagination and server-side sorting for large inventories, with optimistic stock updates to avoid overselling under concurrent purchases.
- Moving the JWT to an HttpOnly, SameSite cookie with CSRF protection.
- Email verification and password reset.

## License

MIT — see [`LICENSE`](LICENSE).
