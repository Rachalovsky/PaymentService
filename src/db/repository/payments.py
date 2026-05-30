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

    async def get(self, payment_id: UUID) -> Payment | None:
        result = await self._session.execute(select(Payment).where(Payment.id == payment_id))
        return result.scalar_one_or_none()

    async def add(self, payment: Payment) -> None:
        self._session.add(payment)

    async def update_status(
        self,
        payment_id: UUID,
        status: PaymentStatus,
        processed_at: datetime | None,
    ) -> None:
        await self._session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .values(status=status, processed_at=processed_at)
        )

    async def mark_processed(
        self,
        payment_id: UUID,
        status: PaymentStatus,
        processed_at: datetime,
    ) -> bool:
        """Идемпотентная смена статуса: только если payment ещё pending."""
        result = await self._session.execute(
            update(Payment)
            .where(
                Payment.id == payment_id,
                Payment.status == PaymentStatus.PENDING,
            )
            .values(status=status, processed_at=processed_at)
        )
        return result.rowcount == 1
