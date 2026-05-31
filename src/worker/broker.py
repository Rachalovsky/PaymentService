from faststream.rabbit import ExchangeType, RabbitBroker, RabbitExchange, RabbitQueue

from src.core.config import settings

rmq = settings.rabbitmq

broker = RabbitBroker(rmq.RABBITMQ_URL)

payments_exchange = RabbitExchange(rmq.EXCHANGE_PAYMENTS, type=ExchangeType.DIRECT, durable=True)

payments_new_queue = RabbitQueue(rmq.QUEUE_PAYMENTS_NEW, durable=True)
payments_dlq_queue = RabbitQueue(rmq.QUEUE_PAYMENTS_DLQ, durable=True)


async def declare_topology() -> None:
    """Один exchange payments: payment.new → new, payment.dead → dlq."""
    ex = await broker.declare_exchange(payments_exchange)

    new_q = await broker.declare_queue(payments_new_queue)
    await new_q.bind(ex, routing_key=rmq.ROUTING_PAYMENT_NEW)

    dlq_q = await broker.declare_queue(payments_dlq_queue)
    await dlq_q.bind(ex, routing_key=rmq.ROUTING_PAYMENT_DEAD)
