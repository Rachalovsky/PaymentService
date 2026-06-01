from uuid import UUID


class PaymentNotFound(Exception):
    """Платёж с указанным id не найден."""

    def __init__(self, payment_id: UUID) -> None:
        self.payment_id = payment_id
        super().__init__(f"Payment {payment_id} not found")


class DuplicatePaymentError(Exception):
    """Конфликт идемпотентности: UNIQUE сработал, но повторный SELECT ничего не вернул."""

    def __init__(self, idempotency_key: str) -> None:
        self.idempotency_key = idempotency_key
        super().__init__(f"Payment with idempotency key {idempotency_key!r} already exists")


class IdempotencyKeyConflict(Exception):
    """Параллельный INSERT с одним idempotency_key (UNIQUE constraint)."""


class WebhookDeliveryError(Exception):
    """Не удалось доставить webhook (HTTP ошибка, таймаут, сеть)."""


class WebhookDeliveryExhausted(WebhookDeliveryError):
    """Webhook не доставлен после исчерпания всех попыток retry."""
