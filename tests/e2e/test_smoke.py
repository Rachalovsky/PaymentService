"""E2E smoke против поднятого docker compose (реальные postgres, rabbitmq, worker)."""

from uuid import uuid4

import httpx
import pytest

from tests.e2e.conftest import (
    PAYMENTS_PATH,
    E2EConfig,
    PaymentPayloadFactory,
    get_dlq_message_count,
    wait_for_dlq_growth,
    wait_for_terminal_status,
)

pytestmark = pytest.mark.e2e


class TestE2ESmoke:
    """Сквозные сценарии: HTTP API → outbox → RabbitMQ → worker → terminal status."""

    async def test_health(self, e2e_client: httpx.AsyncClient) -> None:
        """Кейс: стек поднят.

        Ожидаем: GET /health → 200.
        """
        response = await e2e_client.get("/health")
        assert response.status_code == 200

    async def test_payment_reaches_terminal_status(
        self,
        e2e_client: httpx.AsyncClient,
        e2e_stack: E2EConfig,
        e2e_auth_headers: dict[str, str],
        e2e_payment_payload_factory: PaymentPayloadFactory,
    ) -> None:
        """Кейс: POST платежа с рабочим webhook_url (httpbin по умолчанию).

        Ожидаем: 202 pending → через outbox/worker GET → succeeded или failed.
        """
        payload = e2e_payment_payload_factory()
        idem_key = f"e2e-happy-{uuid4()}"
        create = await e2e_client.post(
            PAYMENTS_PATH,
            json=payload,
            headers={**e2e_auth_headers, "Idempotency-Key": idem_key},
        )
        assert create.status_code == 202, create.text
        body = create.json()
        assert body["status"] == "pending"
        payment_id = body["payment_id"]

        terminal = await wait_for_terminal_status(
            e2e_client,
            payment_id,
            headers=e2e_auth_headers,
            timeout_sec=e2e_stack.poll_timeout_sec,
            poll_interval_sec=e2e_stack.poll_interval_sec,
        )
        assert terminal["status"] in ("succeeded", "failed")
        assert terminal["processed_at"] is not None
        assert terminal["amount"] == payload["amount"]
        assert terminal["currency"] == payload["currency"]

    async def test_idempotency_returns_same_payment(
        self,
        e2e_client: httpx.AsyncClient,
        e2e_auth_headers: dict[str, str],
        e2e_payment_payload_factory: PaymentPayloadFactory,
    ) -> None:
        """Кейс: два POST с одним Idempotency-Key.

        Ожидаем: один и тот же payment_id в обоих ответах 202.
        """
        payload = e2e_payment_payload_factory()
        idem_key = f"e2e-idem-{uuid4()}"
        headers = {**e2e_auth_headers, "Idempotency-Key": idem_key}

        first = await e2e_client.post(PAYMENTS_PATH, json=payload, headers=headers)
        second = await e2e_client.post(PAYMENTS_PATH, json=payload, headers=headers)

        assert first.status_code == 202, first.text
        assert second.status_code == 202, second.text
        assert first.json()["payment_id"] == second.json()["payment_id"]

    async def test_payment_moves_to_dlq_on_bad_webhook(
        self,
        e2e_client: httpx.AsyncClient,
        e2e_stack: E2EConfig,
        e2e_auth_headers: dict[str, str],
        e2e_payment_payload_factory: PaymentPayloadFactory,
    ) -> None:
        """Кейс: POST с недоступным webhook_url (из worker-контейнера).

        Ожидаем: платёж в terminal в БД, в RabbitMQ DLQ +1 сообщение после 3 retry webhook.
        """
        dlq_before = await get_dlq_message_count(e2e_stack)
        payload = e2e_payment_payload_factory(webhook_url=e2e_stack.bad_webhook_url)
        idem_key = f"e2e-dlq-{uuid4()}"

        create = await e2e_client.post(
            PAYMENTS_PATH,
            json=payload,
            headers={**e2e_auth_headers, "Idempotency-Key": idem_key},
        )
        assert create.status_code == 202, create.text
        payment_id = create.json()["payment_id"]

        terminal = await wait_for_terminal_status(
            e2e_client,
            payment_id,
            headers=e2e_auth_headers,
            timeout_sec=e2e_stack.poll_timeout_sec,
            poll_interval_sec=e2e_stack.poll_interval_sec,
        )
        assert terminal["status"] in ("succeeded", "failed")
        assert terminal["processed_at"] is not None

        dlq_after = await wait_for_dlq_growth(e2e_stack, dlq_before, delta=1)
        assert dlq_after == dlq_before + 1
