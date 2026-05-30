from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.conn import get_db
from src.db.repository.outbox import OutboxRepository
from src.db.repository.payments import PaymentRepository
from src.services.payment_service import PaymentService


async def get_payment_repo(
    session: AsyncSession = Depends(get_db),
) -> PaymentRepository:
    """
    FastAPI-зависимость: репозиторий платежей с объявленной сессией.

    Связывает слой api с db: роутер не создаёт репозиторий вручную и не
    передаёт session сам. FastAPI вызовет get_db один раз и подставит ту же
    сессию, что и в get_outbox_repo — это нужно для общей транзакции.
    """
    return PaymentRepository(session)


async def get_outbox_repo(
    session: AsyncSession = Depends(get_db),
) -> OutboxRepository:
    """
    FastAPI-зависимость: репозиторий outbox с объявленной сессией.

    Используется вместе с get_payment_repo: при создании платежа payment и
    outbox пишутся в одной транзакции через общую AsyncSession.
    """
    return OutboxRepository(session)


async def get_payment_service(
    payment_repo: PaymentRepository = Depends(get_payment_repo),
    outbox_repo: OutboxRepository = Depends(get_outbox_repo),
) -> PaymentService:
    """
    FastAPI-зависимость: сервис платежей, собранный из репозиториев с объявленной сессией.

    Точка входа для роутеров: в handler достаточно Depends(get_payment_service),
    чтобы вызвать create_payment / get_payment без знания о session и SQL.
    """
    return PaymentService(payment_repo, outbox_repo)
