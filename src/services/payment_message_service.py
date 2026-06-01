import asyncio
from collections.abc import Awaitable, Callable

from src.core.config import settings
from src.core.logging import get_logger
from src.domain.enums import PaymentStatus
from src.domain.exceptions import PaymentNotFound, WebhookDeliveryError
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
          3. Доставка webhook с retry (до MAX_RETRY_ATTEMPTS) и экспоненциальной паузой.
             - После исчерпания попыток — сообщение в DLQ.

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

        # 3. Доставка webhook: до MAX_RETRY_ATTEMPTS попыток (settings, по умолчанию 3)
        #    с экспоненциальной паузой in-process (RETRY_TTL_MS × 2^(attempt-1)).
        #    DLQ также при PaymentNotFound (шаг 1) и здесь — после исчерпания retry webhook.
        webhook_url = str(msg.webhook_url)

        for attempt in range(1, settings.MAX_RETRY_ATTEMPTS + 1):
            try:
                await self._webhook_service.send(url=webhook_url, payment=payment)
                logger.info(
                    "Webhook delivered: payment_id=%s status=%s attempt=%s",
                    payment.id,
                    payment.status.value,
                    attempt,
                )
                return
            except WebhookDeliveryError:
                logger.warning(
                    "Webhook delivery failed: payment_id=%s attempt=%s/%s",
                    payment.id,
                    attempt,
                    settings.MAX_RETRY_ATTEMPTS,
                )
                if attempt >= settings.MAX_RETRY_ATTEMPTS:
                    # Платёж в БД уже succeeded/failed; в DLQ — копия PaymentMessage для ручной обработки.
                    await self._publish_to_dlq(msg)
                    logger.error("Payment message moved to DLQ: payment_id=%s", msg.payment_id)
                    return
                # Экспоненциальная пауза между попытками
                delay = settings.RETRY_TTL_MS / 1000 * (2 ** (attempt - 1))
                await asyncio.sleep(delay)
