from datetime import UTC, datetime
from uuid import UUID

from src.db.models.payments import Payment
from src.db.repository.payments import PaymentRepository
from src.domain.enums import PaymentStatus
from src.domain.exceptions import PaymentNotFound
from src.integrations.payment_gateway import PaymentGateway


class PaymentProcessingService:
    """Обработка платежа через внешний шлюз (worker)."""

    def __init__(
        self,
        payment_repo: PaymentRepository,
        gateway: PaymentGateway,
    ) -> None:
        self._payment_repo = payment_repo
        self._gateway = gateway

    async def process_payment(self, payment_id: UUID) -> Payment:
        """Обрабатывает платёж через шлюз и переводит его в succeeded/failed.

        Идемпотентен: повторный вызов для завершённого платежа не обращается к шлюзу.

        Происходит в три этапа:
        1. короткая транзакция: claim ``pending → processing``
        2. вызов шлюза вне транзакции
        3. короткая транзакция: finalize в succeeded/failed

        Raises:
            PaymentNotFound: платёж не найден.
        """
        async with self._payment_repo.transaction():
            payment = await self._payment_repo.get_for_update(payment_id)
            if payment is None:
                raise PaymentNotFound(payment_id)
            if payment.status != PaymentStatus.PENDING:
                return payment
            await self._payment_repo.mark_processing(payment_id)

        try:
            processing_status: PaymentStatus = await self._gateway.process()
        except Exception:
            async with self._payment_repo.transaction():
                await self._payment_repo.revert_processing(payment_id=payment_id)
            raise

        async with self._payment_repo.transaction():
            payment = await self._payment_repo.finalize_processing(
                payment_id=payment_id,
                status=processing_status,
                processed_at=datetime.now(UTC),
            )
            if payment is None:
                raise PaymentNotFound(payment_id)
            return payment
