from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.api.v1.routers.health import health_router
from src.api.v1.routers.payments import payments_router
from src.domain.exceptions import DuplicatePaymentError, PaymentNotFound

app = FastAPI(title="Payment Processing Service")
app.include_router(health_router)
app.include_router(payments_router)


@app.exception_handler(PaymentNotFound)
async def payment_not_found_handler(_: Request, exc: PaymentNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(DuplicatePaymentError)
async def duplicate_payment_handler(_: Request, exc: DuplicatePaymentError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})
