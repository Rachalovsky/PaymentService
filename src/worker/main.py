import asyncio

from src.core.logging import get_logger
from src.db.conn import async_session_factory
from src.worker import handlers  # noqa: F401
from src.worker.broker import broker, declare_topology
from src.worker.publisher import run_outbox_publisher

logger = get_logger(__name__)


async def run_worker() -> None:
    await broker.connect()
    try:
        await declare_topology()
        logger.info("RabbitMQ topology declared")
        await broker.start()
        logger.info("Payment handler started")
        await run_outbox_publisher(session_factory=async_session_factory, broker=broker)
    finally:
        await broker.stop()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
