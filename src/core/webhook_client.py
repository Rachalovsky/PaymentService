import httpx

from src.core.config import settings
from src.domain.exceptions import WebhookDeliveryError


class WebhookClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient()

    async def post(self, url: str, payload: dict) -> None:
        try:
            response = await self._client.post(
                url,
                json=payload,
                timeout=settings.WEBHOOK_TIMEOUT_SEC,
            )
            if response.status_code >= 500:
                msg = f"Webhook server error: {response.status_code}"
                raise WebhookDeliveryError(msg)
        except httpx.HTTPError as exc:
            msg = "Webhook request failed"
            raise WebhookDeliveryError(msg) from exc
