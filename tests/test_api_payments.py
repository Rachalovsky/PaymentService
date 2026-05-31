from uuid import uuid4

from httpx import AsyncClient

from tests.conftest import count_rows

PAYMENTS_URL = "/api/v1/payments"


class TestCreatePayment:
    """Интеграционные тесты POST /api/v1/payments."""

    async def test_unauthorized_no_key(
        self,
        client: AsyncClient,
        payment_payload: dict,
    ) -> None:
        """POST без заголовка X-API-Key возвращает 401."""
        response = await client.post(
            PAYMENTS_URL,
            json=payment_payload,
            headers={"Idempotency-Key": "key-no-auth"},
        )
        assert response.status_code == 401

    async def test_unauthorized_wrong_key(
        self,
        client: AsyncClient,
        payment_payload: dict,
    ) -> None:
        """POST с неверным X-API-Key возвращает 401."""
        response = await client.post(
            PAYMENTS_URL,
            json=payment_payload,
            headers={
                "X-API-Key": "wrong-key",
                "Idempotency-Key": "key-wrong-auth",
            },
        )
        assert response.status_code == 401

    async def test_validation_error(
        self,
        client: AsyncClient,
        auth_headers: dict[str, str],
    ) -> None:
        """POST с невалидным телом (отрицательная сумма) возвращает 422."""
        response = await client.post(
            PAYMENTS_URL,
            json={"amount": "-1", "currency": "USD"},
            headers={**auth_headers, "Idempotency-Key": "key-invalid-body"},
        )
        assert response.status_code == 422

    async def test_success(
        self,
        client: AsyncClient,
        auth_headers: dict[str, str],
        payment_payload: dict,
    ) -> None:
        """Успешный POST создаёт платёж и возвращает 202 с payment_id и status pending."""
        response = await client.post(
            PAYMENTS_URL,
            json=payment_payload,
            headers={**auth_headers, "Idempotency-Key": "key-create-1"},
        )
        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "pending"
        assert "payment_id" in body
        assert "created_at" in body

    async def test_idempotent(
        self,
        client: AsyncClient,
        auth_headers: dict[str, str],
        payment_payload: dict,
        db_sync_url: str,
    ) -> None:
        """Повторный POST с тем же Idempotency-Key возвращает тот же payment_id; в БД одна запись."""
        idempotency_key = "key-idempotent-1"
        headers = {**auth_headers, "Idempotency-Key": idempotency_key}

        first = await client.post(PAYMENTS_URL, json=payment_payload, headers=headers)
        second = await client.post(PAYMENTS_URL, json=payment_payload, headers=headers)

        assert first.status_code == 202
        assert second.status_code == 202
        assert first.json()["payment_id"] == second.json()["payment_id"]

        payment_count = count_rows(
            db_sync_url,
            "SELECT COUNT(*) FROM payments WHERE idempotency_key = %s",
            idempotency_key,
        )
        assert payment_count == 1

    async def test_writes_outbox(
        self,
        client: AsyncClient,
        auth_headers: dict[str, str],
        payment_payload: dict,
        db_sync_url: str,
    ) -> None:
        """После создания платежа в outbox появляется событие payment.new с aggregate_id = payment_id."""
        response = await client.post(
            PAYMENTS_URL,
            json=payment_payload,
            headers={**auth_headers, "Idempotency-Key": "key-outbox-1"},
        )
        assert response.status_code == 202
        payment_id = response.json()["payment_id"]

        outbox_count = count_rows(
            db_sync_url,
            "SELECT COUNT(*) FROM outbox WHERE aggregate_id = %s::uuid AND topic = %s",
            payment_id,
            "payment.new",
        )
        assert outbox_count == 1


class TestGetPayment:
    """Интеграционные тесты GET /api/v1/payments/{payment_id}."""

    async def test_success(
        self,
        client: AsyncClient,
        auth_headers: dict[str, str],
        payment_payload: dict,
    ) -> None:
        """GET по существующему payment_id возвращает 200 и данные созданного платежа."""
        create = await client.post(
            PAYMENTS_URL,
            json=payment_payload,
            headers={**auth_headers, "Idempotency-Key": "key-get-1"},
        )
        payment_id = create.json()["payment_id"]

        response = await client.get(f"{PAYMENTS_URL}/{payment_id}", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["payment_id"] == payment_id
        assert body["amount"] == payment_payload["amount"]
        assert body["currency"] == payment_payload["currency"]
        assert body["description"] == payment_payload["description"]
        assert body["idempotency_key"] == "key-get-1"

    async def test_not_found(self, client: AsyncClient, auth_headers: dict[str, str]) -> None:
        """GET по несуществующему UUID возвращает 404 с полем detail."""
        unknown_id = uuid4()
        response = await client.get(f"{PAYMENTS_URL}/{unknown_id}", headers=auth_headers)
        assert response.status_code == 404
        assert "detail" in response.json()
