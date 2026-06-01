from uuid import UUID

from src.core.config import settings
from src.db.models.outbox import OutboxEvent
from src.db.models.payments import Payment
from src.db.repository.outbox import OutboxRepository
from src.db.repository.payments import PaymentRepository
from src.domain.enums import PaymentStatus
from src.domain.exceptions import DuplicatePaymentError, IdempotencyKeyConflict, PaymentNotFound
from src.domain.payment import PaymentCreate


class PaymentService:
    """Создание и чтение платежей (API)."""

    def __init__(
        self,
        payment_repo: PaymentRepository,
        outbox_repo: OutboxRepository,
    ) -> None:
        self._payment_repo = payment_repo
        self._outbox_repo = outbox_repo

    async def create_payment(self, dto: PaymentCreate, idempotency_key: str) -> Payment:
        try:
            return await self._create_payment_in_transaction(
                dto=dto,
                idempotency_key=idempotency_key,
            )
        except IdempotencyKeyConflict:
            return await self._get_existing_by_idempotency_key(idempotency_key)

    async def get_payment(self, payment_id: UUID) -> Payment:
        payment = await self._payment_repo.get(payment_id)
        if payment is None:
            raise PaymentNotFound(payment_id)
        return payment

    async def _create_payment_in_transaction(
        self,
        dto: PaymentCreate,
        idempotency_key: str,
    ) -> Payment:
        async with self._payment_repo.transaction():
            existing = await self._payment_repo.find_by_idempotency_key(
                key=idempotency_key,
                for_update=True,
            )
            if existing is not None:
                return existing

            payment = Payment(
                idempotency_key=idempotency_key,
                amount=dto.amount,
                currency=dto.currency,
                description=dto.description,
                metadata_=dto.metadata,
                status=PaymentStatus.PENDING,
                webhook_url=dto.webhook_url,
            )
            await self._payment_repo.add(payment)
            await self._payment_repo.flush()

            await self._outbox_repo.add(
                OutboxEvent(
                    aggregate_id=payment.id,
                    topic=settings.rabbitmq.ROUTING_PAYMENT_NEW,
                    payload={
                        "payment_id": str(payment.id),
                        "idempotency_key": idempotency_key,
                        "amount": str(dto.amount),
                        "currency": dto.currency.value,
                        "webhook_url": dto.webhook_url,
                    },
                )
            )
            return payment

    async def _get_existing_by_idempotency_key(self, idempotency_key: str) -> Payment:
        async with self._payment_repo.transaction():
            existing = await self._payment_repo.find_by_idempotency_key(
                key=idempotency_key,
                for_update=True,
            )
            if existing is None:
                raise DuplicatePaymentError(idempotency_key)
            return existing
