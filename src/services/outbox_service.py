from collections.abc import Awaitable, Callable

from src.core.logging import get_logger
from src.db.repository.outbox import OutboxRepository

logger = get_logger(__name__)

PublishFn = Callable[[dict, str], Awaitable[None]]


class OutboxService:
    def __init__(self, outbox_repo: OutboxRepository) -> None:
        self._outbox = outbox_repo

    async def publish_pending(self, publish: PublishFn, batch: int) -> int:
        """Публикует до batch событий. При ошибке publish остальные в БД без изменений."""
        events = await self._outbox.fetch_pending(limit=batch)
        published = 0

        for event in events:
            try:
                await publish(payload=event.payload, routing_key=event.topic)
            except Exception:
                logger.exception(
                    "Failed to publish outbox event %s (topic=%s)",
                    event.id,
                    event.topic,
                )
                break

            await self._outbox.mark_published(event_id=event.id)
            published += 1
            logger.debug(
                "Outbox event published: id=%s aggregate_id=%s",
                event.id,
                event.aggregate_id,
            )

        return published
