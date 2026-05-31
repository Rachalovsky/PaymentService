from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.conn import get_db
from src.di.services import payment_service
from src.services.payment_service import PaymentService


async def get_payment_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> PaymentService:
    """Обёртка над фабрикой payment_service, с прокинутой через ``Depends(get_db)`` сессией."""
    return payment_service(session)
