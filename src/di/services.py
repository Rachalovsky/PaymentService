from sqlalchemy.ext.asyncio import AsyncSession

from src.db.repository.outbox import OutboxRepository
from src.db.repository.payments import PaymentRepository
from src.services.outbox_service import OutboxService
from src.services.payment_service import PaymentService


def payment_service(session: AsyncSession) -> PaymentService:
    """Фабрика для ``PaymentService``. Используется для создания и чтения платежей (api)."""
    return PaymentService(PaymentRepository(session), OutboxRepository(session))


def outbox_service(session: AsyncSession) -> OutboxService:
    """Фабрика для ``OutboxService``. Используется для публикации pending-событий в RabbitMQ (worker)."""
    return OutboxService(OutboxRepository(session))
