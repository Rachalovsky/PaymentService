from uuid import UUID

from pydantic import BaseModel, HttpUrl


class PaymentMessage(BaseModel):
    """Payload события payment.new (outbox → RabbitMQ)."""

    payment_id: UUID
    idempotency_key: str
    amount: str
    currency: str
    webhook_url: HttpUrl
