import asyncio

from src.core.logging import get_logger
from src.worker.broker import broker, declare_topology

logger = get_logger(__name__)


async def setup_topology() -> None:
    await broker.connect()
    try:
        await declare_topology()
        logger.info("RabbitMQ topology declared")
    finally:
        await broker.stop()


def main() -> None:
    asyncio.run(setup_topology())


if __name__ == "__main__":
    main()
