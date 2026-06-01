from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from src.di.services import payment_processing_service, payment_service
from src.domain.enums import PaymentStatus
from src.domain.exceptions import PaymentNotFound

from tests.worker.helpers import seed_pending_payment


class TestProcessPayment:
    """Тесты PaymentProcessingService.process_payment."""

    @patch("src.integrations.payment_gateway.random.random", return_value=0.5)
    @patch("src.integrations.payment_gateway.asyncio.sleep", new_callable=AsyncMock)
    async def test_marks_payment_succeeded(
        self,
        _sleep: AsyncMock,
        _random: AsyncMock,
        session_factory,
    ) -> None:
        """Кейс: pending-платёж, mock random → succeeded.

        Ожидаем: status=succeeded, processed_at проставлен, sleep вызван.
        """
        payment_id = await seed_pending_payment(session_factory)

        async with session_factory() as session:
            result = await payment_processing_service(session).process_payment(payment_id)

        assert result.status == PaymentStatus.SUCCEEDED
        assert result.processed_at is not None
        _sleep.assert_awaited_once()

    @patch("src.integrations.payment_gateway.random.random", return_value=0.95)
    @patch("src.integrations.payment_gateway.asyncio.sleep", new_callable=AsyncMock)
    async def test_marks_payment_failed(
        self,
        _sleep: AsyncMock,
        _random: AsyncMock,
        session_factory,
    ) -> None:
        """Кейс: pending-платёж, mock random → failed (10% ветка).

        Ожидаем: status=failed.
        """
        payment_id = await seed_pending_payment(session_factory)

        async with session_factory() as session:
            result = await payment_processing_service(session).process_payment(payment_id)

        assert result.status == PaymentStatus.FAILED

    @patch("src.integrations.payment_gateway.random.random", return_value=0.5)
    @patch("src.integrations.payment_gateway.asyncio.sleep", new_callable=AsyncMock)
    async def test_skips_processing_when_not_pending(
        self,
        sleep: AsyncMock,
        _random: AsyncMock,
        session_factory,
    ) -> None:
        """Кейс: платёж уже succeeded.

        Ожидаем: статус не меняется, симуляция (sleep) не вызывается.
        """
        payment_id = await seed_pending_payment(session_factory)

        async with session_factory() as session:
            first = await payment_processing_service(session).process_payment(payment_id)

        sleep.reset_mock()

        async with session_factory() as session:
            second = await payment_processing_service(session).process_payment(payment_id)

        assert first.status == second.status
        sleep.assert_not_awaited()

    async def test_raises_when_payment_not_found(self, session_factory) -> None:
        """Кейс: несуществующий payment_id.

        Ожидаем: PaymentNotFound.
        """
        async with session_factory() as session:
            with pytest.raises(PaymentNotFound):
                await payment_processing_service(session).process_payment(uuid4())

    @patch("src.integrations.payment_gateway.asyncio.sleep", new_callable=AsyncMock)
    async def test_reverts_to_pending_when_gateway_fails(
        self,
        _sleep: AsyncMock,
        session_factory,
    ) -> None:
        """Кейс: шлюз упал после claim.

        Ожидаем: статус возвращается в pending для повторной обработки.
        """
        payment_id = await seed_pending_payment(session_factory)

        async with session_factory() as session:
            svc = payment_processing_service(session)
            svc._gateway.process = AsyncMock(side_effect=RuntimeError("gateway down"))

            with pytest.raises(RuntimeError, match="gateway down"):
                await svc.process_payment(payment_id)

        async with session_factory() as session:
            payment = await payment_service(session).get_payment(payment_id)

        assert payment.status == PaymentStatus.PENDING
        assert payment.processed_at is None
