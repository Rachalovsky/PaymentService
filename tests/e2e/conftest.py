"""Фикстуры e2e: живой стек docker compose (api + worker + postgres + rabbitmq)."""

import asyncio
import os
import random
import time
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from urllib.parse import quote

import httpx
import pytest

from src.domain.enums import Currency

PAYMENTS_PATH = "/api/v1/payments"
TERMINAL_STATUSES = frozenset({"succeeded", "failed"})
RABBITMQ_VHOST = "%2F"


@dataclass(frozen=True)
class E2EConfig:
    base_url: str
    api_key: str
    webhook_url: str
    bad_webhook_url: str
    poll_timeout_sec: float
    poll_interval_sec: float
    rabbitmq_mgmt_url: str
    rabbitmq_user: str
    rabbitmq_password: str
    dlq_queue: str
    dlq_poll_timeout_sec: float


def _e2e_config() -> E2EConfig:
    return E2EConfig(
        base_url=os.getenv("E2E_BASE_URL", "http://localhost:8000").rstrip("/"),
        api_key=os.getenv("E2E_API_KEY", "dev-secret"),
        webhook_url=os.getenv("E2E_WEBHOOK_URL", "https://httpbin.org/post"),
        bad_webhook_url=os.getenv("E2E_BAD_WEBHOOK_URL", "http://localhost:9999/webhook"),
        poll_timeout_sec=float(os.getenv("E2E_POLL_TIMEOUT_SEC", "60")),
        poll_interval_sec=float(os.getenv("E2E_POLL_INTERVAL_SEC", "0.5")),
        rabbitmq_mgmt_url=os.getenv("E2E_RABBITMQ_MGMT_URL", "http://localhost:15672").rstrip("/"),
        rabbitmq_user=os.getenv("RABBITMQ_USER", "rbmq_user"),
        rabbitmq_password=os.getenv("RABBITMQ_PASSWORD", "rbmq_secret_password"),
        dlq_queue=os.getenv("QUEUE_PAYMENTS_DLQ", "payments.dlq"),
        dlq_poll_timeout_sec=float(os.getenv("E2E_DLQ_POLL_TIMEOUT_SEC", "90")),
    )


@pytest.fixture(scope="session")
def e2e_config() -> E2EConfig:
    return _e2e_config()


@pytest.fixture(scope="session")
async def e2e_stack(e2e_config: E2EConfig) -> E2EConfig:
    """Проверяет, что API доступен (значит поднят docker compose)."""
    try:
        async with httpx.AsyncClient(
            base_url=e2e_config.base_url,
            timeout=httpx.Timeout(5.0),
        ) as client:
            response = await client.get("/health")
    except httpx.HTTPError as exc:
        pytest.skip(
            f"E2E: API недоступен по {e2e_config.base_url} ({exc}). "
            "Запустите: docker compose up -d"
        )

    if response.status_code != 200:
        pytest.skip(
            f"E2E: GET /health → {response.status_code}. "
            "Запустите: docker compose up -d"
        )

    try:
        await get_dlq_message_count(e2e_config)
    except httpx.HTTPError as exc:
        pytest.skip(
            f"E2E: RabbitMQ Management API недоступен ({exc}). "
            "Нужен rabbitmq из docker compose (порт 15672)."
        )

    return e2e_config


@pytest.fixture
async def e2e_client(e2e_stack: E2EConfig) -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(
        base_url=e2e_stack.base_url,
        timeout=httpx.Timeout(30.0),
    ) as client:
        yield client


@pytest.fixture
def e2e_auth_headers(e2e_stack: E2EConfig) -> dict[str, str]:
    return {"X-API-Key": e2e_stack.api_key}


_CURRENCIES: tuple[str, ...] = tuple(c.value for c in Currency)

PaymentPayloadFactory = Callable[..., dict]


def _random_payment_amount() -> str:
    return f"{random.uniform(1.0, 9999.99):.2f}"


@pytest.fixture
def e2e_payment_payload_factory(e2e_stack: E2EConfig) -> PaymentPayloadFactory:
    """Фабрика тела POST: каждый вызов lambda — новые ``amount`` и ``currency``."""
    return lambda *, webhook_url=None, description="e2e smoke payment": {
        "amount": _random_payment_amount(),
        "currency": random.choice(_CURRENCIES),
        "description": description,
        "metadata": {"source": "e2e"},
        "webhook_url": webhook_url if webhook_url is not None else e2e_stack.webhook_url,
    }


async def wait_for_terminal_status(
    client: httpx.AsyncClient,
    payment_id: str,
    *,
    headers: dict[str, str],
    timeout_sec: float,
    poll_interval_sec: float,
) -> dict:
    """Опрашивает GET /payments/{id} до succeeded или failed."""
    deadline = time.monotonic() + timeout_sec
    last_body: dict | None = None
    last_status: int | None = None

    while time.monotonic() < deadline:
        response = await client.get(
            f"{PAYMENTS_PATH}/{payment_id}",
            headers=headers,
        )
        last_status = response.status_code
        if response.status_code == 200:
            body = response.json()
            last_body = body
            if body.get("status") in TERMINAL_STATUSES:
                return body
        await asyncio.sleep(poll_interval_sec)

    hint = f"last GET status={last_status}, body={last_body!r}"
    msg = (
        f"Платёж {payment_id} не перешёл в terminal за {timeout_sec}s ({hint}). "
        "Проверьте контейнер worker и RabbitMQ."
    )
    pytest.fail(msg)


async def get_dlq_message_count(config: E2EConfig) -> int:
    """Число сообщений в DLQ (RabbitMQ Management HTTP API)."""
    queue = quote(config.dlq_queue, safe="")
    url = f"{config.rabbitmq_mgmt_url}/api/queues/{RABBITMQ_VHOST}/{queue}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as client:
        response = await client.get(
            url,
            auth=(config.rabbitmq_user, config.rabbitmq_password),
        )
        response.raise_for_status()
        return int(response.json()["messages"])


async def wait_for_dlq_growth(
    config: E2EConfig,
    baseline: int,
    *,
    delta: int = 1,
    poll_interval_sec: float | None = None,
) -> int:
    """Ждёт, пока в DLQ станет не меньше ``baseline + delta`` сообщений."""
    interval = poll_interval_sec if poll_interval_sec is not None else config.poll_interval_sec
    deadline = time.monotonic() + config.dlq_poll_timeout_sec
    last_count = baseline

    while time.monotonic() < deadline:
        last_count = await get_dlq_message_count(config)
        if last_count >= baseline + delta:
            return last_count
        await asyncio.sleep(interval)

    msg = (
        f"DLQ '{config.dlq_queue}' не вырос на {delta} за {config.dlq_poll_timeout_sec}s "
        f"(было {baseline}, сейчас {last_count}). "
        "Проверьте worker и webhook retry."
    )
    pytest.fail(msg)
