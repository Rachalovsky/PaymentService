from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Index, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.models.base import Base, TimestampMixin, UUIDPkMixin
from src.domain.enums import Currency, PaymentStatus


class Payment(Base, UUIDPkMixin, TimestampMixin):
    __tablename__ = "payments"
    __table_args__ = (Index("_idx_payments_idempotency_key", "idempotency_key", unique=True),)

    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)

    amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    currency: Mapped[Currency] = mapped_column(String(3), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    metadata_: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    # Явно String — как currency: autogenerate не создаст PG ENUM с именами PENDING/...
    # (значения enum — lowercase: pending/succeeded/failed)
    status: Mapped[PaymentStatus] = mapped_column(
        String(20),
        nullable=False,
        default=PaymentStatus.PENDING,
        server_default=PaymentStatus.PENDING.value,
    )

    webhook_url: Mapped[str] = mapped_column(Text, nullable=False)

    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
