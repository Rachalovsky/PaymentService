import asyncio
import random

from src.domain.enums import PaymentStatus


class PaymentGateway:
    """Эмуляция внешнего платёжного шлюза: 2–5 с, ~90% succeeded / ~10% failed."""

    async def process(self) -> PaymentStatus:
        await asyncio.sleep(random.uniform(2, 5))
        return PaymentStatus.SUCCEEDED if random.random() < 0.9 else PaymentStatus.FAILED
