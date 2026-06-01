import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from src.core.config import settings
from src.worker.publisher import run_outbox_publisher

from tests.worker.helpers import TOPIC, count_published_for, seed_outbox_event


class TestOutboxPublisher:
    """Интеграционные тесты run_outbox_publisher (склейка DI, транзакции и mock-брокера)."""

    async def test_one_tick_publishes_and_marks_outbox(
        self,
        session_factory,
        db_sync_url: str,
    ) -> None:
        """Кейс: одно pending-событие в outbox; broker — AsyncMock; sleep прерывает цикл
        после первого тика (CancelledError).

        Ожидаем: broker.publish вызван один раз с payload из outbox,
        exchange=settings.rabbitmq.EXCHANGE_PAYMENTS и routing_key=payment.new;
        в БД у события проставлен published_at.
        """
        aggregate_id, payload = await seed_outbox_event(session_factory)
        broker = AsyncMock()

        with patch(
            "src.worker.publisher.asyncio.sleep",
            new_callable=AsyncMock,
            side_effect=asyncio.CancelledError,
        ):
            with pytest.raises(asyncio.CancelledError):
                await run_outbox_publisher(session_factory=session_factory, broker=broker)

        broker.publish.assert_awaited_once_with(
            payload,
            exchange=settings.rabbitmq.EXCHANGE_PAYMENTS,
            routing_key=TOPIC,
        )
        assert count_published_for(db_sync_url, aggregate_id) == 1
