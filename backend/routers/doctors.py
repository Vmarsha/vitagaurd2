from fastapi import APIRouter
import ml_service
router = APIRouter(prefix="/api/doctors", tags=["doctors"])
@router.get("")
def list_doctors():
    return ml_service.get_doctors_df().to_dict(orient="records")
