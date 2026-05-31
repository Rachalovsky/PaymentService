from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = ".env"
_settings_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")


class PostgresSettings(BaseSettings):
    model_config = _settings_config

    POSTGRES_USER: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str

    @property
    def DATABASE_URL_ASYNC(self) -> str:
        """Async URL for application (SQLAlchemy + asyncpg)."""
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    @property
    def DATABASE_URL_SYNC(self) -> str:
        """Sync URL for Alembic migrations (psycopg)."""
        return (
            f"postgresql+psycopg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


class RabbitMQSettings(BaseSettings):
    model_config = _settings_config

    RABBITMQ_USER: str
    RABBITMQ_PASSWORD: str
    RABBITMQ_HOST: str
    RABBITMQ_PORT: int

    EXCHANGE_PAYMENTS: str = "payments"
    QUEUE_PAYMENTS_NEW: str = "payments.new"
    QUEUE_PAYMENTS_DLQ: str = "payments.dlq"
    ROUTING_PAYMENT_NEW: str = "payment.new"
    ROUTING_PAYMENT_DEAD: str = "payment.dead"

    @property
    def RABBITMQ_URL(self) -> str:
        return f"amqp://{self.RABBITMQ_USER}:{self.RABBITMQ_PASSWORD}@{self.RABBITMQ_HOST}:{self.RABBITMQ_PORT}"


class Settings(BaseSettings):
    model_config = _settings_config

    API_KEY: str
    DEBUG: bool = False

    OUTBOX_POLL_INTERVAL_SEC: int = 1
    OUTBOX_BATCH_SIZE: int = 50
    WEBHOOK_TIMEOUT_SEC: int = 5
    MAX_RETRY_ATTEMPTS: int = 3
    RETRY_TTL_MS: int = 5000

    postgres: PostgresSettings = PostgresSettings()
    rabbitmq: RabbitMQSettings = RabbitMQSettings()


settings = Settings()
