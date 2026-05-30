from dataclasses import dataclass
from decimal import Decimal

from src.domain.enums import Currency


@dataclass(frozen=True, slots=True)
class PaymentCreate:
    amount: Decimal
    currency: Currency
    description: str
    metadata: dict
    webhook_url: str
