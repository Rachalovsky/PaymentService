from src.core.config import settings
from src.domain.payment_message import PaymentMessage
from src.worker.broker import broker


async def publish_to_dlq(msg: PaymentMessage) -> None:
    """Публикует копию сообщения в ``payments.dlq`` (routing_key ``payment.dead``)."""
    await broker.publish(
        msg.model_dump(mode="json"),
        exchange=settings.rabbitmq.EXCHANGE_PAYMENTS,
        routing_key=settings.rabbitmq.ROUTING_PAYMENT_DEAD,
    )
