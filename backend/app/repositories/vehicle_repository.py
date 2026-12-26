from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models.vehicle import Vehicle
from app.schemas.vehicle import VehicleUpdate, VehicleFilter

class VehicleRepository:

    @staticmethod
    def create(db: Session, **kwargs):
        vehicle = Vehicle(**kwargs)

        db.add(vehicle)
        db.commit()
        db.refresh(vehicle)

        return vehicle
    @staticmethod
    def search(
        db: Session,
        filters: VehicleFilter,
    ):
        query = db.query(Vehicle)

        if filters.make:
            query = query.filter(
                Vehicle.make.ilike(f"%{filters.make}%")
            )

        if filters.year:
            query = query.filter(
                Vehicle.year == filters.year
            )

        if filters.min_price is not None:
            query = query.filter(
                Vehicle.price >= filters.min_price
            )

        if filters.max_price is not None:
            query = query.filter(
                Vehicle.price <= filters.max_price
            )

        if filters.model:
            query = query.filter(Vehicle.model.ilike(f"%{filters.model}%"))


        if filters.category:
            query = query.filter(
                Vehicle.category.ilike(f"%{filters.category}%")
        )

        return query.all()

    @staticmethod
    def get_by_id(
        db: Session,
        vehicle_id: int,
    ):
        return (
            db.query(Vehicle)
            .filter(Vehicle.id == vehicle_id)
            .first()
        )

    @staticmethod
    def update(
        db: Session,
        vehicle: Vehicle,
        request: VehicleUpdate,
    ) -> Vehicle:
        vehicle.make = request.make
        vehicle.model = request.model
        vehicle.category = request.category
        vehicle.year = request.year
        vehicle.price = request.price
        vehicle.stock = request.stock

        db.commit()
        db.refresh(vehicle)

        return vehicle

    @staticmethod
    def delete(
        db: Session,
        vehicle: Vehicle,
    ) -> None:
        db.delete(vehicle)
        db.commit()


    @staticmethod
    def _adjust_stock(
        db: Session,
        vehicle_id: int,
        delta: int,
        *,
        require_positive_stock: bool = False,
    ) -> Vehicle | None:
        """Apply a relative stock change with one conditional UPDATE.

        The stock check, arithmetic and write happen inside the database in a
        single statement, so two concurrent transactions cannot both act on
        the same unit of stock. The row count tells us whether anything
        matched; ``None`` means no row was updated.

        The statement bypasses the ORM unit of work and the session's identity
        map is deliberately not used to decide the result. On failure the
        transaction is rolled back so the session remains usable.
        """
        conditions = [Vehicle.id == vehicle_id]
        if require_positive_stock:
            conditions.append(Vehicle.stock > 0)

        statement = (
            update(Vehicle)
            .where(*conditions)
            .values(stock=Vehicle.stock + delta)
            .execution_options(synchronize_session=False)
        )

        try:
            result = db.execute(statement)
            if result.rowcount != 1:
                db.rollback()
                return None
            db.commit()
        except Exception:
            db.rollback()
            raise

        # Commit expires loaded attributes; read the row the database just
        # updated so callers never receive a stale identity-map instance.
        return db.get(Vehicle, vehicle_id, populate_existing=True)

    @staticmethod
    def purchase(
        db: Session,
        vehicle_id: int,
    ) -> Vehicle | None:
        # UPDATE vehicles
        # SET stock = stock - 1
        # WHERE id = :vehicle_id AND stock > 0
        return VehicleRepository._adjust_stock(
            db=db,
            vehicle_id=vehicle_id,
            delta=-1,
            require_positive_stock=True,
        )

    @staticmethod
    def restock(
        db: Session,
        vehicle_id: int,
        quantity: int,
    ) -> Vehicle | None:
        # UPDATE vehicles
        # SET stock = stock + :quantity
        # WHERE id = :vehicle_id
        return VehicleRepository._adjust_stock(
            db=db,
            vehicle_id=vehicle_id,
            delta=quantity,
        )

    @staticmethod
    def get_all(db: Session):
        return db.query(Vehicle).all()