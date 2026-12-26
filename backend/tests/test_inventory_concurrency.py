"""Database-backed inventory concurrency and atomicity tests.

Each test gets its own temporary file-backed SQLite database (never ``:memory:``)
so threads and HTTP requests use independent connections to the same database.
Concurrency tests are bounded by explicit timeouts and repeated to catch
intermittent races. Lock errors, unexpected exceptions and HTTP 500 responses
are treated as test failures, never as valid out-of-stock responses.
"""
from __future__ import annotations

import asyncio
import random
import threading
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx
import pytest
from fastapi import HTTPException, status
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.core.jwt import create_access_token
from app.db.database import Base, get_db
from app.main import app
from app.models.enums import UserRole
from app.models.user import User
from app.models.vehicle import Vehicle
from app.repositories.vehicle_repository import VehicleRepository
from app.services.vehicle_service import VehicleService

PURCHASE_OUT_OF_STOCK = "Vehicle is out of stock"
VEHICLE_NOT_FOUND = "Vehicle not found"
REQUEST_TIMEOUT_SECONDS = 30.0
CONCURRENT_CALL_TIMEOUT_SECONDS = 60.0
THREAD_JOIN_TIMEOUT_SECONDS = 30.0
BARRIER_TIMEOUT_SECONDS = 10.0


@dataclass
class InventoryContext:
    engine: object
    Session: sessionmaker
    customer_headers: dict[str, str]
    admin_headers: dict[str, str]


def _make_headers(Session, role: UserRole, email: str) -> dict[str, str]:
    """Create a user row and a directly signed token (login is not under test)."""
    with Session() as db:
        user = User(
            username=role.value,
            email=email,
            # get_current_user only reads the row; no password is verified here.
            password="not-used-by-inventory-tests",
            role=role,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        token = create_access_token({"sub": str(user.id), "role": role.value})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def inventory_ctx(tmp_path):
    db_path = tmp_path / "inventory-concurrency.db"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    previous_override = app.dependency_overrides.get(get_db)

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield InventoryContext(
            engine=engine,
            Session=Session,
            customer_headers=_make_headers(
                Session, UserRole.CUSTOMER, "customer@inventory.test"
            ),
            admin_headers=_make_headers(Session, UserRole.ADMIN, "admin@inventory.test"),
        )
    finally:
        if previous_override is not None:
            app.dependency_overrides[get_db] = previous_override
        else:
            app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def _add_vehicle(ctx: InventoryContext, stock: int) -> int:
    with ctx.Session() as db:
        vehicle = Vehicle(
            make="Toyota",
            model="Camry",
            category="Sedan",
            year=2024,
            price=Decimal("35000.00"),
            stock=stock,
        )
        db.add(vehicle)
        db.commit()
        db.refresh(vehicle)
        return vehicle.id


def _stock_of(ctx: InventoryContext, vehicle_id: int) -> int:
    with ctx.Session() as db:
        return db.execute(
            select(Vehicle.stock).where(Vehicle.id == vehicle_id)
        ).scalar_one()


def _purchase_spec(vehicle_id: int, headers: dict[str, str]) -> dict:
    return {
        "method": "POST",
        "path": f"/api/v1/vehicles/{vehicle_id}/purchase",
        "headers": headers,
    }


def _restock_spec(vehicle_id: int, quantity: object, headers: dict[str, str]) -> dict:
    return {
        "method": "POST",
        "path": f"/api/v1/vehicles/{vehicle_id}/restock",
        "headers": headers,
        "json": {"quantity": quantity},
    }


async def _gather_requests(specs: list[dict]) -> list[tuple[int, object]]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://inventory.test",
        timeout=REQUEST_TIMEOUT_SECONDS,
    ) as client:

        async def one(spec: dict) -> tuple[int, object]:
            try:
                response = await client.request(
                    spec["method"],
                    spec["path"],
                    headers=spec.get("headers"),
                    json=spec.get("json"),
                )
                try:
                    body = response.json()
                except ValueError:
                    body = response.text
                return response.status_code, body
            except Exception as exc:  # recorded as an unexpected error, fails assertions
                return -1, f"{type(exc).__name__}: {exc}"

        return await asyncio.wait_for(
            asyncio.gather(*(one(spec) for spec in specs)),
            timeout=CONCURRENT_CALL_TIMEOUT_SECONDS,
        )


def _run_requests(specs: list[dict]) -> list[tuple[int, object]]:
    return asyncio.run(_gather_requests(specs))


# ---------------------------------------------------------------------------
# A. Normal purchase, B. Out of stock, C. Missing vehicle
# ---------------------------------------------------------------------------


def test_purchase_decrements_stock_by_one(inventory_ctx):
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)

    [(status_code, body)] = _run_requests(
        [_purchase_spec(vehicle_id, inventory_ctx.customer_headers)]
    )

    assert status_code == status.HTTP_200_OK
    assert body["id"] == vehicle_id
    assert body["stock"] == 4
    assert _stock_of(inventory_ctx, vehicle_id) == 4


def test_purchase_refreshes_preloaded_identity_map_instance(inventory_ctx):
    """A Vehicle already loaded in the session must not stay stale after purchase."""
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)
    with inventory_ctx.Session() as db:
        preloaded = db.get(Vehicle, vehicle_id)
        assert preloaded is not None
        assert preloaded.stock == 5

        updated = VehicleService.purchase(db=db, vehicle_id=vehicle_id)

        assert updated.stock == 4
        assert preloaded.stock == 4
        assert db.get(Vehicle, vehicle_id).stock == 4
    assert _stock_of(inventory_ctx, vehicle_id) == 4


def test_purchase_out_of_stock_is_rejected_without_going_negative(inventory_ctx):
    vehicle_id = _add_vehicle(inventory_ctx, stock=0)

    [(status_code, body)] = _run_requests(
        [_purchase_spec(vehicle_id, inventory_ctx.customer_headers)]
    )

    assert status_code == status.HTTP_400_BAD_REQUEST
    assert body == {"detail": PURCHASE_OUT_OF_STOCK}
    assert _stock_of(inventory_ctx, vehicle_id) == 0


def test_purchase_missing_vehicle_returns_not_found(inventory_ctx):
    [(status_code, body)] = _run_requests(
        [_purchase_spec(999_999, inventory_ctx.customer_headers)]
    )

    assert status_code == status.HTTP_404_NOT_FOUND
    assert body == {"detail": VEHICLE_NOT_FOUND}


def test_restock_missing_vehicle_returns_not_found(inventory_ctx):
    [(status_code, body)] = _run_requests(
        [_restock_spec(999_999, 5, inventory_ctx.admin_headers)]
    )

    assert status_code == status.HTTP_404_NOT_FOUND
    assert body == {"detail": VEHICLE_NOT_FOUND}


# ---------------------------------------------------------------------------
# Service-level concurrency using one Session/connection per thread + Barrier
# ---------------------------------------------------------------------------


def _run_threaded_service_calls(ctx: InventoryContext, calls):
    """Run callables(db) in parallel threads with independent Sessions.

    Every worker waits on a threading.Barrier immediately before invoking its
    database work, so the calls genuinely contend instead of running
    sequentially. No lock is held by the test while workers run.
    """
    barrier = threading.Barrier(len(calls))
    outcomes: list[object] = [None] * len(calls)

    def worker(index: int, call) -> None:
        db = ctx.Session()
        try:
            barrier.wait(timeout=BARRIER_TIMEOUT_SECONDS)
            call(db)
            outcomes[index] = ("success", None, None)
        except HTTPException as exc:
            outcomes[index] = ("http_error", exc.status_code, exc.detail)
        except Exception as exc:  # recorded, then asserted to be empty
            outcomes[index] = (
                "unexpected_error",
                None,
                f"{type(exc).__name__}: {exc}",
            )
        finally:
            db.close()

    threads = [
        threading.Thread(target=worker, args=(i, call), daemon=True)
        for i, call in enumerate(calls)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=THREAD_JOIN_TIMEOUT_SECONDS)
    assert not any(thread.is_alive() for thread in threads), "worker thread hung"
    return outcomes


def test_last_unit_concurrent_purchases_threads_with_barrier(inventory_ctx):
    """Initial stock 1, two simultaneous purchases: exactly one 200, one 400."""
    trials = 10
    oversold_trials = 0
    started = time.perf_counter()

    for _ in range(trials):
        vehicle_id = _add_vehicle(inventory_ctx, stock=1)
        outcomes = _run_threaded_service_calls(
            inventory_ctx,
            [
                lambda db, vid=vehicle_id: VehicleService.purchase(db=db, vehicle_id=vid)
                for _ in range(2)
            ],
        )

        successes = [o for o in outcomes if o[0] == "success"]
        out_of_stock = [
            o
            for o in outcomes
            if o[0] == "http_error"
            and o[1] == status.HTTP_400_BAD_REQUEST
            and o[2] == PURCHASE_OUT_OF_STOCK
        ]
        unexpected = [o for o in outcomes if o[0] == "unexpected_error"]

        assert unexpected == []
        assert len(successes) == 1, outcomes
        assert len(out_of_stock) == 1, outcomes
        assert _stock_of(inventory_ctx, vehicle_id) == 0
        if len(successes) > 1:
            oversold_trials += 1

    assert oversold_trials == 0
    assert time.perf_counter() - started < CONCURRENT_CALL_TIMEOUT_SECONDS


def test_concurrent_restocks_threads_with_barrier_do_not_lose_updates(inventory_ctx):
    """Concurrent increments through the service must all be applied."""
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)
    quantities = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]

    outcomes = _run_threaded_service_calls(
        inventory_ctx,
        [
            lambda db, qty=qty: VehicleService.restock(
                db=db, vehicle_id=vehicle_id, quantity=qty
            )
            for qty in quantities
        ],
    )

    assert [o for o in outcomes if o[0] != "success"] == []
    assert _stock_of(inventory_ctx, vehicle_id) == 5 + sum(quantities)


# ---------------------------------------------------------------------------
# E. Concurrent purchases over HTTP (independent sessions per request)
# ---------------------------------------------------------------------------


def test_concurrent_purchase_requests_never_oversell(inventory_ctx):
    """Stock 10, 50 competing purchase requests: 10 x 200, 40 x 400, final 0."""
    attempts = 50
    initial_stock = 10
    repeats = 5
    durations: list[float] = []
    unexpected: list[object] = []

    for _ in range(repeats):
        vehicle_id = _add_vehicle(inventory_ctx, stock=initial_stock)
        specs = [
            _purchase_spec(vehicle_id, inventory_ctx.customer_headers)
            for _ in range(attempts)
        ]

        started = time.perf_counter()
        responses = _run_requests(specs)
        durations.append(time.perf_counter() - started)

        successes = [
            (code, body)
            for code, body in responses
            if code == status.HTTP_200_OK and isinstance(body, dict)
        ]
        out_of_stock = [
            (code, body)
            for code, body in responses
            if code == status.HTTP_400_BAD_REQUEST
            and body == {"detail": PURCHASE_OUT_OF_STOCK}
        ]
        other = [
            (code, body)
            for code, body in responses
            if not (
                (code == status.HTTP_200_OK and isinstance(body, dict))
                or (
                    code == status.HTTP_400_BAD_REQUEST
                    and body == {"detail": PURCHASE_OUT_OF_STOCK}
                )
            )
        ]
        unexpected.extend(other)

        assert len(successes) == initial_stock, (len(successes), other[:3])
        assert len(out_of_stock) == attempts - initial_stock, (len(out_of_stock), other[:3])
        assert len(responses) == attempts
        assert all(body["stock"] >= 0 for _, body in successes)
        assert _stock_of(inventory_ctx, vehicle_id) == 0

    assert unexpected == []
    assert len(durations) == repeats


# ---------------------------------------------------------------------------
# F. Concurrent restocks over HTTP
# ---------------------------------------------------------------------------


def test_concurrent_restock_requests_are_not_lost(inventory_ctx):
    """Simultaneous admin restocks all add to the final stock."""
    repeats = 3
    initial_stock = 5
    quantities = [1, 2, 3, 4, 5] * 4  # 20 simultaneous restocks, total +60
    expected_stock = initial_stock + sum(quantities)

    for _ in range(repeats):
        vehicle_id = _add_vehicle(inventory_ctx, stock=initial_stock)
        specs = [
            _restock_spec(vehicle_id, quantity, inventory_ctx.admin_headers)
            for quantity in quantities
        ]

        responses = _run_requests(specs)

        for code, body in responses:
            assert code == status.HTTP_200_OK, (code, body)
            assert isinstance(body, dict)
            assert body["id"] == vehicle_id
            assert body["stock"] >= initial_stock
        assert _stock_of(inventory_ctx, vehicle_id) == expected_stock


# ---------------------------------------------------------------------------
# G. Mixed concurrent purchases and restocks: inventory conservation
# ---------------------------------------------------------------------------


def test_mixed_purchases_and_restocks_conserve_inventory(inventory_ctx):
    """final = initial + successful restock quantities - successful purchases."""
    repeats = 5
    initial_stock = 5
    purchase_attempts = 25
    restock_quantities = [2] * 10  # +20 in total when all succeed
    observations: list[tuple[int, int, int]] = []

    for seed in range(repeats):
        vehicle_id = _add_vehicle(inventory_ctx, stock=initial_stock)
        specs = [  # type: ignore[assignment]
            _purchase_spec(vehicle_id, inventory_ctx.customer_headers)
            for _ in range(purchase_attempts)
        ] + [
            _restock_spec(vehicle_id, quantity, inventory_ctx.admin_headers)
            for quantity in restock_quantities
        ]
        random.Random(seed).shuffle(specs)

        started = time.perf_counter()
        responses = _run_requests(specs)
        elapsed = time.perf_counter() - started
        assert elapsed < CONCURRENT_CALL_TIMEOUT_SECONDS

        successful_purchases = 0
        rejected_purchases = 0
        restocked_units = 0
        restock_successes = 0
        unexpected: list[tuple[dict, int, object]] = []

        # asyncio.gather returns results in the same order as the input specs.
        for spec, (code, body) in zip(specs, responses):
            if "json" in spec:  # restock request
                if code == status.HTTP_200_OK and isinstance(body, dict):
                    restock_successes += 1
                    restocked_units += spec["json"]["quantity"]
                else:
                    unexpected.append((spec, code, body))
            else:  # purchase request
                if code == status.HTTP_200_OK and isinstance(body, dict):
                    assert body["stock"] >= 0
                    successful_purchases += 1
                elif code == status.HTTP_400_BAD_REQUEST and body == {
                    "detail": PURCHASE_OUT_OF_STOCK
                }:
                    rejected_purchases += 1
                else:
                    unexpected.append((spec, code, body))

        final_stock = _stock_of(inventory_ctx, vehicle_id)
        assert unexpected == []
        assert restock_successes == len(restock_quantities)
        assert restocked_units == sum(restock_quantities)
        assert successful_purchases + rejected_purchases == purchase_attempts
        assert final_stock >= 0
        assert final_stock == initial_stock + restocked_units - successful_purchases
        observations.append((successful_purchases, rejected_purchases, final_stock))

    assert len(observations) == repeats


# ---------------------------------------------------------------------------
# H. Invalid restocking
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "quantity",
    [
        0,
        -1,
        -25,
        1.5,
        2.0,
        "5",
        "ten",
        True,
        False,
        None,
        [1],
        {"value": 1},
    ],
    ids=[
        "zero",
        "negative",
        "large-negative",
        "float",
        "integral-float",
        "numeric-string",
        "non-numeric-string",
        "boolean-true",
        "boolean-false",
        "null",
        "list",
        "object",
    ],
)
def test_restock_rejects_invalid_quantities_and_types(inventory_ctx, quantity):
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)

    [(status_code, _body)] = _run_requests(
        [_restock_spec(vehicle_id, quantity, inventory_ctx.admin_headers)]
    )

    assert status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert _stock_of(inventory_ctx, vehicle_id) == 5


def test_restock_rejects_missing_body_and_missing_field(inventory_ctx):
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)

    no_body = _run_requests(
        [
            {
                "method": "POST",
                "path": f"/api/v1/vehicles/{vehicle_id}/restock",
                "headers": inventory_ctx.admin_headers,
            }
        ]
    )
    missing_field = _run_requests(
        [
            {
                "method": "POST",
                "path": f"/api/v1/vehicles/{vehicle_id}/restock",
                "headers": inventory_ctx.admin_headers,
                "json": {},
            }
        ]
    )

    assert no_body[0][0] == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert missing_field[0][0] == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert _stock_of(inventory_ctx, vehicle_id) == 5


def test_restock_service_guard_rejects_invalid_quantity_without_session(inventory_ctx):
    """Defence in depth when the service is called outside the HTTP schema."""
    vehicle_id = _add_vehicle(inventory_ctx, stock=5)
    with inventory_ctx.Session() as db:
        for quantity in (0, -3, True, 1.5, "2"):
            with pytest.raises(HTTPException) as exc_info:
                VehicleService.restock(db=db, vehicle_id=vehicle_id, quantity=quantity)
            assert exc_info.value.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
    assert _stock_of(inventory_ctx, vehicle_id) == 5


# ---------------------------------------------------------------------------
# I. Transaction failure: rollback and continued session usability
# ---------------------------------------------------------------------------


def _install_abort_trigger(ctx: InventoryContext, vehicle_id: int, name: str) -> None:
    with ctx.engine.begin() as connection:
        connection.execute(
            text(
                f"CREATE TRIGGER {name} BEFORE UPDATE ON vehicles "
                f"WHEN OLD.id = {int(vehicle_id)} "
                "BEGIN SELECT RAISE(ABORT, 'simulated stock update failure'); END"
            )
        )


def test_failed_stock_updates_roll_back_and_session_remains_usable(inventory_ctx):
    purchase_fails_id = _add_vehicle(inventory_ctx, stock=7)
    restock_fails_id = _add_vehicle(inventory_ctx, stock=11)
    healthy_id = _add_vehicle(inventory_ctx, stock=3)
    _install_abort_trigger(inventory_ctx, purchase_fails_id, "abort_purchase_update")
    _install_abort_trigger(inventory_ctx, restock_fails_id, "abort_restock_update")

    with inventory_ctx.Session() as db:
        # Purchase: the database aborts the UPDATE; the repository must roll
        # back and leave both the row and the Session usable.
        with pytest.raises(SQLAlchemyError):
            VehicleRepository.purchase(db=db, vehicle_id=purchase_fails_id)
        assert (
            db.execute(
                select(Vehicle.stock).where(Vehicle.id == purchase_fails_id)
            ).scalar_one()
            == 7
        )

        # Restock: same guarantee for the increment path.
        with pytest.raises(SQLAlchemyError):
            VehicleService.restock(db=db, vehicle_id=restock_fails_id, quantity=4)
        assert (
            db.execute(
                select(Vehicle.stock).where(Vehicle.id == restock_fails_id)
            ).scalar_one()
            == 11
        )

        # The same Session instance can still run and commit new work.
        updated = VehicleRepository.purchase(db=db, vehicle_id=healthy_id)
        assert updated is not None
        assert updated.stock == 2

    assert _stock_of(inventory_ctx, purchase_fails_id) == 7
    assert _stock_of(inventory_ctx, restock_fails_id) == 11
    assert _stock_of(inventory_ctx, healthy_id) == 2
