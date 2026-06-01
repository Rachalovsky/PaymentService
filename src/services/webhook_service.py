import asyncio

from src.core.config import settings
from src.core.logging import get_logger
from src.integrations.webhook_client import WebhookClient
from src.db.models.payments import Payment
from src.domain.exceptions import WebhookDeliveryError, WebhookDeliveryExhausted

logger = get_logger(__name__)


class WebhookService:
    def __init__(self, client: WebhookClient) -> None:
        self._client = client

    async def send(self, url: str, payment: Payment) -> None:
        """Одна попытка доставки webhook."""
        payload = {
            "payment_id": str(payment.id),
            "status": str(payment.status),
            "amount": str(payment.amount),
            "currency": str(payment.currency),
            "idempotency_key": payment.idempotency_key,
        }
        await self._client.post(url=url, payload=payload)

    async def send_with_retry(self, url: str, payment: Payment) -> None:
        """До MAX_RETRY_ATTEMPTS попыток с экспоненциальной паузой (RETRY_TTL_MS × 2^(attempt-1)).

        Raises:
            WebhookDeliveryExhausted: все попытки исчерпаны.
        """
        for attempt in range(1, settings.MAX_RETRY_ATTEMPTS + 1):
            try:
                await self.send(url=url, payment=payment)
                logger.info(
                    "Webhook delivered: payment_id=%s status=%s attempt=%s",
                    payment.id,
                    str(payment.status),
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
                    msg = f"Webhook delivery exhausted for payment_id={payment.id}"
                    raise WebhookDeliveryExhausted(msg) from None
                delay = settings.RETRY_TTL_MS / 1000 * (2 ** (attempt - 1))
                await asyncio.sleep(delay)
