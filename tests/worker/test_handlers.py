from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from src.core.webhook_client import WebhookClient
from src.db.models.payments import Payment
from src.domain.enums import Currency, PaymentStatus
from src.domain.exceptions import PaymentNotFound, WebhookDeliveryError
from src.domain.payment_message import PaymentMessage
from src.services.payment_message_service import PaymentMessageService
from src.services.webhook_service import WebhookService
from src.worker.handlers import handle_payment


def _payment(payment_id=None) -> Payment:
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
    return PaymentMessage(
        payment_id=payment.id,
        idempotency_key=payment.idempotency_key,
        amount=str(payment.amount),
        currency=payment.currency.value,
        webhook_url=payment.webhook_url,
    )


class TestWebhookService:
    async def test_send_calls_client_with_payload(self) -> None:
        """WebhookService формирует payload из Payment и вызывает client.post."""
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
                "currency": payment.currency.value,
                "idempotency_key": payment.idempotency_key,
            },
        }


class TestPaymentMessageService:
    async def test_delivers_webhook_on_success(self) -> None:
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

        webhook_svc.send.assert_awaited_once_with(
            url=str(payment.webhook_url),
            payment=payment,
        )
        publish_dlq.assert_not_awaited()

    @patch("src.services.payment_message_service.asyncio.sleep", new_callable=AsyncMock)
    async def test_moves_to_dlq_after_webhook_retries(
        self,
        _sleep: AsyncMock,
    ) -> None:
        payment = _payment()
        payment_svc = AsyncMock()
        payment_svc.process_payment.return_value = payment
        webhook_svc = AsyncMock()
        webhook_svc.send.side_effect = WebhookDeliveryError("fail")
        publish_dlq = AsyncMock()

        await PaymentMessageService(
            payment_svc,
            webhook_svc,
            publish_dlq,
        ).handle(_message(payment))

        assert webhook_svc.send.await_count == 3
        publish_dlq.assert_awaited_once()

    async def test_moves_to_dlq_when_payment_not_found(self) -> None:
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

        webhook_svc.send.assert_not_awaited()
        publish_dlq.assert_awaited_once_with(msg)

    async def test_skips_webhook_when_payment_still_processing(self) -> None:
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

        webhook_svc.send.assert_not_awaited()
        publish_dlq.assert_not_awaited()


class TestHandlePaymentWiring:
    @patch("src.worker.handlers.payment_message_service")
    async def test_delegates_to_payment_message_service(
        self,
        mock_factory: AsyncMock,
    ) -> None:
        """Handler создаёт сервис с сессией и делегирует handle()."""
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
