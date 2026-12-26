from sqlalchemy.orm import Session
from app.schemas.vehicle import VehicleResponse, VehicleUpdate, VehicleFilter
from app.repositories.vehicle_repository import VehicleRepository
from fastapi import HTTPException, status



class VehicleService:

    @staticmethod
    def create(db: Session, request):
        return VehicleRepository.create(
            db,
            make=request.make,
            model=request.model,
            category=request.category,
            year=request.year,
            price=request.price,
            stock=request.stock,
        )

    
    @staticmethod
    def search(
        db: Session,
        filters: VehicleFilter,
    ):
        return VehicleRepository.search(
            db=db,
            filters=filters,
        )
    @staticmethod
    def _get_vehicle_or_404(
        db: Session,
        vehicle_id: int,
    ) -> VehicleResponse:
        vehicle = VehicleRepository.get_by_id(
            db=db,
            vehicle_id=vehicle_id,
        )

        if vehicle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Vehicle not found",
            )

        return vehicle

    @staticmethod
    def get_by_id(
        db: Session,
        vehicle_id: int,
    ) -> VehicleResponse:
        return VehicleService._get_vehicle_or_404(
            db=db,
            vehicle_id=vehicle_id,
        )

    @staticmethod
    def update(
        db: Session,
        vehicle_id: int,
        request: VehicleUpdate,
    ) -> VehicleResponse:
        vehicle = VehicleService._get_vehicle_or_404(
            db=db,
            vehicle_id=vehicle_id,
        )

        return VehicleRepository.update(
            db=db,
            vehicle=vehicle,
            request=request,
        )

    @staticmethod
    def delete(
        db: Session,
        vehicle_id: int,
    ) -> None:
        vehicle = VehicleService._get_vehicle_or_404(
            db=db,
            vehicle_id=vehicle_id,
        )

        VehicleRepository.delete(
            db=db,
            vehicle=vehicle,
        )


    @staticmethod
    def purchase(
        db: Session,
        vehicle_id: int,
    ):
        vehicle = VehicleRepository.purchase(
            db=db,
            vehicle_id=vehicle_id,
        )

        if vehicle is not None:
            return vehicle

        # The conditional UPDATE matched no row. A missing vehicle is a 404;
        # an existing vehicle whose stock is already 0 is a 400.
        VehicleService._get_vehicle_or_404(
            db=db,
            vehicle_id=vehicle_id,
        )

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Vehicle is out of stock",
        )

    @staticmethod
    def restock(
        db: Session,
        vehicle_id: int,
        quantity: int,
    ):
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Quantity must be a positive integer",
            )

        vehicle = VehicleRepository.restock(
            db=db,
            vehicle_id=vehicle_id,
            quantity=quantity,
        )

        if vehicle is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Vehicle not found",
            )

        return vehicle
    
    @staticmethod
    def get_all(db: Session):
        return VehicleRepository.get_all(db)