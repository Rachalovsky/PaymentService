import asyncio

from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import settings
from src.core.logging import get_logger
from src.di.services import outbox_service

logger = get_logger(__name__)


async def run_outbox_publisher(
    session_factory: async_sessionmaker[AsyncSession],
    broker: RabbitBroker,
) -> None:
    """Фоновый poll outbox → RabbitMQ (retry при сбое — на следующем тике)."""

    async def publish(payload: dict, routing_key: str) -> None:
        await broker.publish(
            payload,
            exchange=settings.rabbitmq.EXCHANGE_PAYMENTS,
            routing_key=routing_key,
        )

    logger.info(
        "Outbox publisher started (interval=%ss, batch=%s)",
        settings.OUTBOX_POLL_INTERVAL_SEC,
        settings.OUTBOX_BATCH_SIZE,
    )

    while True:
        try:
            async with session_factory() as session, session.begin():
                service = outbox_service(session)
                count = await service.publish_pending(
                    publish=publish,
                    batch=settings.OUTBOX_BATCH_SIZE,
                )
                if count:
                    logger.debug("Published %s outbox event(s) this tick", count)
        except asyncio.CancelledError:
            logger.info("Outbox publisher stopped")
            raise
        except Exception:
            logger.exception("Outbox publisher tick failed")

        await asyncio.sleep(settings.OUTBOX_POLL_INTERVAL_SEC)
