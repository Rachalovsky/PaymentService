from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from src.api.v1.schemas.payments import (
    PaymentCreateRequest,
    PaymentCreateResponse,
    PaymentReadResponse,
)
from src.core.security import verify_api_key
from src.di.api import get_payment_service
from src.domain.payment import PaymentCreate
from src.services.payment_service import PaymentService

payments_router = APIRouter(
    prefix="/api/v1/payments",
    tags=["payments"],
    dependencies=[Depends(verify_api_key)],
)


@payments_router.post("", status_code=202, response_model=PaymentCreateResponse)
async def create_payment(
    body: PaymentCreateRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    service: PaymentService = Depends(get_payment_service),
) -> PaymentCreateResponse:
    payment = await service.create_payment(
        dto=PaymentCreate(
            amount=body.amount,
            currency=body.currency,
            description=body.description,
            metadata=body.metadata,
            webhook_url=str(body.webhook_url),
        ),
        idempotency_key=idempotency_key,
    )
    return PaymentCreateResponse.from_payment(payment)


@payments_router.get("/{payment_id}", response_model=PaymentReadResponse)
async def get_payment(
    payment_id: UUID,
    service: PaymentService = Depends(get_payment_service),
) -> PaymentReadResponse:
    payment = await service.get_payment(payment_id)
    return PaymentReadResponse.from_payment(payment)
