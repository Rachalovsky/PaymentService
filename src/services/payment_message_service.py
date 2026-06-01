from collections.abc import Awaitable, Callable

from src.core.logging import get_logger
from src.domain.enums import PaymentStatus
from src.domain.exceptions import PaymentNotFound, WebhookDeliveryExhausted
from src.domain.payment_message import PaymentMessage
from src.services.payment_processing_service import PaymentProcessingService
from src.services.webhook_service import WebhookService

logger = get_logger(__name__)


class PaymentMessageService:
    """Сценарий обработки сообщения из ``payments.new``: шлюз → webhook → DLQ."""

    def __init__(
        self,
        payment_processing_service: PaymentProcessingService,
        webhook_service: WebhookService,
        publish_to_dlq: Callable[[PaymentMessage], Awaitable[None]],
    ) -> None:
        self._payment_processing_service = payment_processing_service
        self._webhook_service = webhook_service
        self._publish_to_dlq = publish_to_dlq

    async def handle(self, msg: PaymentMessage) -> None:
        """
        Последовательность обработки:
          1. Обработка платежа (``process_payment``).
             - Если платёж не найден в БД — кладём сообщение в DLQ и выходим.
             - Если платёж найден — продолжаем.
          2. Webhook только для завершённого статуса (SUCCEEDED / FAILED).
             - Для processing / pending webhook не шлём.
          3. Доставка webhook через ``WebhookService.send_with_retry``; при исчерпании — DLQ.

        Гарантирует идемпотентность обработки, webhook только для terminal-статуса,
        защиту от бесконечных неудачных доставок через DLQ.
        """

        # 1. Обработка платежа (claim → шлюз → finalize). Идемпотентна:
        #    повторное сообщение для succeeded/failed не дергает шлюз повторно.
        try:
            payment = await self._payment_processing_service.process_payment(msg.payment_id)
        except PaymentNotFound:
            # Платёжа нет в БД — retry не поможет; сохраняем сообщение в DLQ для разбора.
            logger.exception("Payment not found for message payment_id=%s", msg.payment_id)
            await self._publish_to_dlq(msg)
            logger.error("Payment message moved to DLQ: payment_id=%s", msg.payment_id)
            return

        # 2. Webhook только для завершённого статуса.
        # processing — другой воркер ещё обрабатывает; pending здесь быть не должен.
        if payment.status not in (PaymentStatus.SUCCEEDED, PaymentStatus.FAILED):
            logger.info(
                "Payment not in terminal status, skip webhook: payment_id=%s status=%s",
                payment.id,
                payment.status.value,
            )
            return

        # 3. Webhook с retry (политика в WebhookService.send_with_retry); при исчерпании — DLQ.
        try:
            await self._webhook_service.send_with_retry(
                url=str(msg.webhook_url),
                payment=payment,
            )
        except WebhookDeliveryExhausted:
            await self._publish_to_dlq(msg)
            logger.error("Payment message moved to DLQ: payment_id=%s", msg.payment_id)
