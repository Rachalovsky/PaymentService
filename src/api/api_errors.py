from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.domain.exceptions import DuplicatePaymentError, PaymentNotFound


async def payment_not_found_handler(_: Request, exc: PaymentNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


async def duplicate_payment_handler(_: Request, exc: DuplicatePaymentError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(PaymentNotFound, payment_not_found_handler)
    app.add_exception_handler(DuplicatePaymentError, duplicate_payment_handler)
