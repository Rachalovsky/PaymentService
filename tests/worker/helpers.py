from collections.abc import Awaitable, Callable
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker
from src.db.models.outbox import OutboxEvent
from src.db.models.payments import Payment
from src.di.services import outbox_service
from src.domain.enums import Currency, PaymentStatus

from tests.conftest import count_rows

TOPIC = "payment.new"

PublishFn = Callable[..., Awaitable[None]]


class PublishRecorder:
    """Mock publish: записывает вызовы; опционально падает на N-м вызове."""

    def __init__(self, *, fail_on: int | None = None) -> None:
        self.calls: list[tuple[dict, str]] = []
        self._fail_on = fail_on

    async def __call__(self, payload: dict, routing_key: str) -> None:
        self.calls.append((payload, routing_key))
        if self._fail_on is not None and len(self.calls) == self._fail_on:
            msg = "broker unavailable"
            raise ConnectionError(msg)


async def seed_outbox_events(
    session_factory: async_sessionmaker,
    count: int,
    *,
    topic: str = TOPIC,
) -> list[UUID]:
    """Создаёт count unpublished-событий outbox и возвращает их aggregate_id."""
    aggregate_ids: list[UUID] = []

    async with session_factory() as session, session.begin():
        for _ in range(count):
            aggregate_id = uuid4()
            aggregate_ids.append(aggregate_id)
            session.add(
                OutboxEvent(
                    aggregate_id=aggregate_id,
                    topic=topic,
                    payload={"payment_id": str(aggregate_id)},
                )
            )

    return aggregate_ids


async def seed_outbox_event(
    session_factory: async_sessionmaker,
    *,
    payload: dict | None = None,
    topic: str = TOPIC,
) -> tuple[UUID, dict]:
    """Создаёт одно unpublished-событие и возвращает (aggregate_id, payload)."""
    aggregate_id = uuid4()
    event_payload = payload or {"payment_id": str(aggregate_id)}

    async with session_factory() as session, session.begin():
        session.add(
            OutboxEvent(
                aggregate_id=aggregate_id,
                topic=topic,
                payload=event_payload,
            )
        )

    return aggregate_id, event_payload


async def seed_pending_payment(
    session_factory: async_sessionmaker,
    idempotency_key: str | None = None,
    webhook_url: str = "https://example.com/webhook",
) -> UUID:
    """Создаёт платёж в статусе pending и возвращает payment_id."""
    async with session_factory() as session, session.begin():
        payment = Payment(
            idempotency_key=idempotency_key or f"key-{uuid4()}",
            amount=Decimal("100.50"),
            currency=Currency.USD,
            description="Test payment",
            metadata_={"order_id": "1"},
            status=PaymentStatus.PENDING,
            webhook_url=webhook_url,
        )
        session.add(payment)
        await session.flush()
        return payment.id


async def run_publish_pending(
    session_factory: async_sessionmaker,
    publish: PublishFn,
    batch: int,
) -> int:
    """Вызывает OutboxService.publish_pending в транзакции, как worker."""
    async with session_factory() as session, session.begin():
        return await outbox_service(session).publish_pending(publish=publish, batch=batch)


def count_published(db_sync_url: str) -> int:
    return count_rows(db_sync_url, "SELECT COUNT(*) FROM outbox WHERE published_at IS NOT NULL")


def count_unpublished(db_sync_url: str) -> int:
    return count_rows(db_sync_url, "SELECT COUNT(*) FROM outbox WHERE published_at IS NULL")


def count_published_for(db_sync_url: str, aggregate_id: UUID) -> int:
    return count_rows(
        db_sync_url,
        "SELECT COUNT(*) FROM outbox WHERE aggregate_id = %s::uuid AND published_at IS NOT NULL",
        str(aggregate_id),
    )


def assert_all_published(db_sync_url: str, aggregate_ids: list[UUID]) -> None:
    for aggregate_id in aggregate_ids:
        assert count_published_for(db_sync_url, aggregate_id) == 1
