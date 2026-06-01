import os
from collections.abc import AsyncGenerator, Generator
from urllib.parse import quote_plus

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from psycopg import sql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from src.api.main import app
from src.core.config import PostgresSettings, settings
from src.db.conn import get_db

TEST_DB_NAME = os.getenv("POSTGRES_TEST_DB", "payments_test")


def _postgres_settings() -> PostgresSettings:
    return PostgresSettings()


def _database_urls(db_name: str) -> tuple[str, str]:
    pg = _postgres_settings()
    user = quote_plus(pg.POSTGRES_USER)
    password = quote_plus(pg.POSTGRES_PASSWORD)
    host = pg.POSTGRES_HOST
    port = pg.POSTGRES_PORT
    sync = f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db_name}"
    async_ = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db_name}"
    return sync, async_


def _admin_dsn() -> str:
    pg = _postgres_settings()
    user = quote_plus(pg.POSTGRES_USER)
    password = quote_plus(pg.POSTGRES_PASSWORD)
    return f"postgresql://{user}:{password}@{pg.POSTGRES_HOST}:{pg.POSTGRES_PORT}/postgres"


def _recreate_test_database() -> None:
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        conn.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = %s AND pid <> pg_backend_pid()
            """,
            (TEST_DB_NAME,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(TEST_DB_NAME)))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEST_DB_NAME)))


def _drop_test_database() -> None:
    with psycopg.connect(_admin_dsn(), autocommit=True) as conn:
        conn.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = %s AND pid <> pg_backend_pid()
            """,
            (TEST_DB_NAME,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(TEST_DB_NAME)))


def _run_migrations(sync_url: str) -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", sync_url)
    command.upgrade(cfg, "head")
    dsn = sync_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as conn:
        missing = conn.execute(
            """
            SELECT unnest(ARRAY['payments', 'outbox']::text[])
            EXCEPT
            SELECT tablename::text FROM pg_tables WHERE schemaname = 'public'
            """
        ).fetchall()
    if missing:
        names = ", ".join(row[0] for row in missing)
        msg = f"После миграций в {TEST_DB_NAME} нет таблиц: {names}"
        raise RuntimeError(msg)


@pytest.fixture(scope="session")
def test_db_urls() -> Generator[dict[str, str], None, None]:
    try:
        _recreate_test_database()
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL недоступен ({exc}). Запустите: docker compose up -d postgres")

    sync_url, async_url = _database_urls(TEST_DB_NAME)
    try:
        _run_migrations(sync_url)
    except Exception as exc:
        _drop_test_database()
        pytest.fail(f"Не удалось применить миграции к {TEST_DB_NAME}: {exc}")

    yield {"sync": sync_url, "async": async_url}

    _drop_test_database()


@pytest.fixture(scope="session")
async def async_engine(test_db_urls: dict[str, str]):
    engine = create_async_engine(test_db_urls["async"], pool_pre_ping=True)
    yield engine
    await engine.dispose()


@pytest.fixture(scope="session")
def session_factory(async_engine):
    return async_sessionmaker(bind=async_engine, expire_on_commit=False)


def _is_e2e_test(request: pytest.FixtureRequest) -> bool:
    return request.node.get_closest_marker("e2e") is not None


@pytest.fixture(autouse=True)
def _truncate_tables(request: pytest.FixtureRequest) -> Generator[None, None, None]:
    # E2E ходит в docker compose (БД payments), не в payments_test.
    if _is_e2e_test(request):
        yield
        return
    test_db_urls = request.getfixturevalue("test_db_urls")
    dsn = test_db_urls["sync"].replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as conn:
        conn.execute("TRUNCATE payments, outbox RESTART IDENTITY CASCADE")
        conn.commit()
    yield


@pytest.fixture
async def db_session(session_factory) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def api_key() -> str:
    return settings.API_KEY


@pytest.fixture
def auth_headers(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key}


@pytest.fixture
def payment_payload() -> dict:
    return {
        "amount": "100.50",
        "currency": "USD",
        "description": "Test payment",
        "metadata": {"order_id": "42"},
        "webhook_url": "https://example.com/webhook",
    }


def count_rows(sync_url: str, query: str, *params) -> int:
    dsn = sync_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as conn:
        row = conn.execute(query, params).fetchone()
    assert row is not None
    return int(row[0])


@pytest.fixture
def db_sync_url(test_db_urls: dict[str, str]) -> str:
    return test_db_urls["sync"]
