from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import verify_api_key
from src.db.conn import get_db

router = APIRouter(
    prefix="/api/v1/payments",
    tags=["payments"],
    dependencies=[Depends(verify_api_key)],
)


@router.get("/")
async def get_payments(db: AsyncSession = Depends(get_db)):
    return {"message": "Payment!"}
