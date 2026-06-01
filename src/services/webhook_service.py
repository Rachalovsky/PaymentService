from src.core.webhook_client import WebhookClient
from src.db.models.payments import Payment


class WebhookService:
    def __init__(self, client: WebhookClient) -> None:
        self._client = client

    async def send(self, url: str, payment: Payment) -> None:
        payload = {
            "payment_id": str(payment.id),
            "status": payment.status.value,
            "amount": str(payment.amount),
            "currency": payment.currency.value,
            "idempotency_key": payment.idempotency_key,
        }
        await self._client.post(url=url, payload=payload)
