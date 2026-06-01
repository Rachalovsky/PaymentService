from src.db.conn import async_session_factory
from src.di.services import payment_message_service
from src.domain.payment_message import PaymentMessage
from src.worker.broker import broker, payments_new_queue
from src.worker.dlq import publish_to_dlq


@broker.subscriber(payments_new_queue)
async def handle_payment(msg: PaymentMessage) -> None:
    """FastStream subscriber: делегирует обработку ``PaymentMessageService``."""
    async with async_session_factory() as session:
        await payment_message_service(session, publish_to_dlq=publish_to_dlq).handle(msg)
