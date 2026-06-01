from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from src.integrations.webhook_client import WebhookClient
from src.db.models.payments import Payment
from src.domain.enums import Currency, PaymentStatus
from src.domain.exceptions import PaymentNotFound, WebhookDeliveryError, WebhookDeliveryExhausted
from src.domain.payment_message import PaymentMessage
from src.services.payment_message_service import PaymentMessageService
from src.services.webhook_service import WebhookService
from src.worker.handlers import handle_payment


def _payment(payment_id=None) -> Payment:
    """Тестовый платёж в статусе succeeded."""
    return Payment(
        id=payment_id or uuid4(),
        idempotency_key="key-1",
        amount=Decimal("10.00"),
        currency=Currency.USD,
        description="test",
        metadata_={},
        status=PaymentStatus.SUCCEEDED,
        webhook_url="https://example.com/webhook",
    )


def _message(payment: Payment) -> PaymentMessage:
    """Сообщение очереди payments.new для данного платежа."""
    return PaymentMessage(
        payment_id=payment.id,
        idempotency_key=payment.idempotency_key,
        amount=str(payment.amount),
        currency=payment.currency.value,
        webhook_url=payment.webhook_url,
    )


class TestWebhookService:
    """Тесты WebhookService: одна попытка и send_with_retry."""

    async def test_send_calls_client_with_payload(self) -> None:
        """Кейс: payment с полями StrEnum (как в unit-тестах без БД).

        Ожидаем: send один раз вызывает client.post с корректным payload.
        """
        client = AsyncMock(spec=WebhookClient)
        service = WebhookService(client)
        payment = _payment()

        await service.send(url="https://example.com/hook", payment=payment)

        client.post.assert_awaited_once()
        assert client.post.await_args.kwargs == {
            "url": "https://example.com/hook",
            "payload": {
                "payment_id": str(payment.id),
                "status": "succeeded",
                "amount": str(payment.amount),
                "currency": "USD",
                "idempotency_key": payment.idempotency_key,
            },
        }

    async def test_send_accepts_orm_string_fields(self) -> None:
        """Кейс: payment после SELECT из БД — status и currency как str, не StrEnum.

        Ожидаем: send формирует payload без ошибки, status и currency совпадают со строками из БД.
        """
        client = AsyncMock(spec=WebhookClient)
        service = WebhookService(client)
        payment = _payment()
        payment.status = "succeeded"
        payment.currency = "USD"

        await service.send(url="https://example.com/hook", payment=payment)

        assert client.post.await_args.kwargs["payload"]["status"] == "succeeded"
        assert client.post.await_args.kwargs["payload"]["currency"] == "USD"

    @patch("src.services.webhook_service.asyncio.sleep", new_callable=AsyncMock)
    async def test_send_with_retry_succeeds_on_second_attempt(
        self,
        _sleep: AsyncMock,
    ) -> None:
        """Кейс: первая попытка send падает, вторая успешна.

        Ожидаем: два вызова client.post, одна пауза между попытками.
        """
        client = AsyncMock(spec=WebhookClient)
        client.post.side_effect = [WebhookDeliveryError("fail"), None]
        service = WebhookService(client)
        payment = _payment()

        await service.send_with_retry(url="https://example.com/hook", payment=payment)

        assert client.post.await_count == 2
        _sleep.assert_awaited_once()

    @patch("src.services.webhook_service.asyncio.sleep", new_callable=AsyncMock)
    async def test_send_with_retry_raises_exhausted(
        self,
        _sleep: AsyncMock,
    ) -> None:
        """Кейс: все попытки send_with_retry падают с WebhookDeliveryError.

        Ожидаем: WebhookDeliveryExhausted, 3 вызова post, 2 паузы (между 1–2 и 2–3).
        """
        client = AsyncMock(spec=WebhookClient)
        client.post.side_effect = WebhookDeliveryError("fail")
        service = WebhookService(client)
        payment = _payment()

        with pytest.raises(WebhookDeliveryExhausted):
            await service.send_with_retry(url="https://example.com/hook", payment=payment)

        assert client.post.await_count == 3
        assert _sleep.await_count == 2


class TestPaymentMessageService:
    """Тесты сценария обработки сообщения из payments.new."""

    async def test_delivers_webhook_on_success(self) -> None:
        """Кейс: process_payment вернул terminal-платёж, webhook без ошибок.

        Ожидаем: send_with_retry вызван один раз, в DLQ не публикуем.
        """
        payment = _payment()
        payment_svc = AsyncMock()
        payment_svc.process_payment.return_value = payment
        webhook_svc = AsyncMock()
        publish_dlq = AsyncMock()

        await PaymentMessageService(
            payment_svc,
            webhook_svc,
            publish_dlq,
        ).handle(_message(payment))

        webhook_svc.send_with_retry.assert_awaited_once_with(
            url=str(payment.webhook_url),
            payment=payment,
        )
        publish_dlq.assert_not_awaited()

    async def test_moves_to_dlq_after_webhook_retries(self) -> None:
        """Кейс: send_with_retry исчерпал все попытки (WebhookDeliveryExhausted).

        Ожидаем: сообщение уходит в DLQ.
        """
        payment = _payment()
        payment_svc = AsyncMock()
        payment_svc.process_payment.return_value = payment
        webhook_svc = AsyncMock()
        webhook_svc.send_with_retry.side_effect = WebhookDeliveryExhausted("exhausted")
        publish_dlq = AsyncMock()

        await PaymentMessageService(
            payment_svc,
            webhook_svc,
            publish_dlq,
        ).handle(_message(payment))

        webhook_svc.send_with_retry.assert_awaited_once()
        publish_dlq.assert_awaited_once()

    async def test_moves_to_dlq_when_payment_not_found(self) -> None:
        """Кейс: process_payment бросает PaymentNotFound.

        Ожидаем: webhook не вызывается, сообщение в DLQ.
        """
        payment_svc = AsyncMock()
        payment_svc.process_payment.side_effect = PaymentNotFound(uuid4())
        webhook_svc = AsyncMock()
        publish_dlq = AsyncMock()

        msg = PaymentMessage(
            payment_id=uuid4(),
            idempotency_key="key-1",
            amount="10.00",
            currency="USD",
            webhook_url="https://example.com/webhook",
        )

        await PaymentMessageService(
            payment_svc,
            webhook_svc,
            publish_dlq,
        ).handle(msg)

        webhook_svc.send_with_retry.assert_not_awaited()
        publish_dlq.assert_awaited_once_with(msg)

    async def test_skips_webhook_when_payment_still_processing(self) -> None:
        """Кейс: платёж в статусе processing (обрабатывает другой воркер).

        Ожидаем: send_with_retry и DLQ не вызываются.
        """
        payment = _payment()
        payment.status = PaymentStatus.PROCESSING
        payment_svc = AsyncMock()
        payment_svc.process_payment.return_value = payment
        webhook_svc = AsyncMock()
        publish_dlq = AsyncMock()

        await PaymentMessageService(
            payment_svc,
            webhook_svc,
            publish_dlq,
        ).handle(_message(payment))

        webhook_svc.send_with_retry.assert_not_awaited()
        publish_dlq.assert_not_awaited()


class TestHandlePaymentWiring:
    """Тесты тонкого FastStream-handler (делегирование в сервис)."""

    @patch("src.worker.handlers.payment_message_service")
    async def test_delegates_to_payment_message_service(
        self,
        mock_factory: AsyncMock,
    ) -> None:
        """Кейс: handler создаёт сервис с сессией и делегирует handle().

        Ожидаем: mock_factory вызван один раз, handle вызван один раз с правильными аргументами.
        """
        svc = AsyncMock()
        mock_factory.return_value = svc

        msg = PaymentMessage(
            payment_id=uuid4(),
            idempotency_key="key-1",
            amount="10.00",
            currency="USD",
            webhook_url="https://example.com/webhook",
        )

        await handle_payment(msg)

        mock_factory.assert_called_once()
        _, kwargs = mock_factory.call_args
        assert kwargs["publish_to_dlq"].__name__ == "publish_to_dlq"
        svc.handle.assert_awaited_once_with(msg)
