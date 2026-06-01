from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models.payments import Payment
from src.domain.enums import PaymentStatus
from src.domain.exceptions import IdempotencyKeyConflict


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @asynccontextmanager
    async def transaction(self):
        try:
            async with self._session.begin():
                yield
        except IntegrityError as exc:
            raise IdempotencyKeyConflict() from exc

    async def flush(self) -> None:
        await self._session.flush()

    async def find_by_idempotency_key(
        self,
        key: str,
        for_update: bool = False,
    ) -> Payment | None:
        stmt = select(Payment).where(Payment.idempotency_key == key)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get(self, payment_id: UUID, *, for_update: bool = False) -> Payment | None:
        stmt = select(Payment).where(Payment.id == payment_id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_for_update(self, payment_id: UUID) -> Payment | None:
        """Строка платежа с блокировкой до конца текущей транзакции."""
        return await self.get(payment_id, for_update=True)

    async def add(self, payment: Payment) -> None:
        self._session.add(payment)

    async def mark_processing(self, payment_id: UUID) -> None:
        """pending → processing. Вызывать под ``FOR UPDATE`` блокировкой строки."""
        await self._session.execute(
            update(Payment)
            .where(
                Payment.id == payment_id,
                Payment.status == PaymentStatus.PENDING,
            )
            .values(status=PaymentStatus.PROCESSING)
        )

    async def finalize_processing(
        self,
        payment_id: UUID,
        status: PaymentStatus,
        processed_at: datetime,
    ) -> Payment | None:
        """processing → succeeded|failed. Возвращает строку или ``None``, если платёж не найден."""
        result = await self._session.execute(
            update(Payment)
            .where(
                Payment.id == payment_id,
                Payment.status == PaymentStatus.PROCESSING,
            )
            .values(status=status, processed_at=processed_at)
            .returning(Payment)
        )
        payment = result.scalar_one_or_none()
        if payment is not None:
            return payment
        return await self.get(payment_id)

    async def revert_processing(self, payment_id: UUID) -> bool:
        """Откат processing → pending при ошибке шлюза."""
        result = await self._session.execute(
            update(Payment)
            .where(
                Payment.id == payment_id,
                Payment.status == PaymentStatus.PROCESSING,
            )
            .values(status=PaymentStatus.PENDING)
        )
        return result.rowcount == 1
