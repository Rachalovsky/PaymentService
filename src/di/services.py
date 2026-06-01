from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession

from src.integrations.webhook_client import WebhookClient
from src.db.repository.outbox import OutboxRepository
from src.db.repository.payments import PaymentRepository
from src.integrations.payment_gateway import PaymentGateway
from src.services.outbox_service import OutboxService
from src.services.payment_message_service import PaymentMessageService
from src.services.payment_processing_service import PaymentProcessingService
from src.services.payment_service import PaymentService
from src.services.webhook_service import WebhookService


def payment_gateway() -> PaymentGateway:
    """Эмуляция внешнего платёжного шлюза (worker)."""
    return PaymentGateway()


def payment_service(session: AsyncSession) -> PaymentService:
    """Фабрика для API: создание и чтение платежей."""
    return PaymentService(
        PaymentRepository(session),
        OutboxRepository(session),
    )


def payment_processing_service(session: AsyncSession) -> PaymentProcessingService:
    """Фабрика для worker: обработка платежа через шлюз."""
    return PaymentProcessingService(
        PaymentRepository(session),
        gateway=payment_gateway(),
    )


def outbox_service(session: AsyncSession) -> OutboxService:
    """Фабрика для ``OutboxService``. Используется для публикации pending-событий в RabbitMQ (worker)."""
    return OutboxService(OutboxRepository(session))


@lru_cache
def webhook_client() -> WebhookClient:
    """Один httpx.AsyncClient на процесс worker."""
    return WebhookClient()


@lru_cache
def webhook_service() -> WebhookService:
    """Webhook-доставка (worker)."""
    return WebhookService(webhook_client())


def payment_message_service(
    session: AsyncSession,
    publish_to_dlq,
) -> PaymentMessageService:
    """Сценарий обработки сообщения из ``payments.new``."""
    return PaymentMessageService(
        payment_processing_service=payment_processing_service(session),
        webhook_service=webhook_service(),
        publish_to_dlq=publish_to_dlq,
    )
