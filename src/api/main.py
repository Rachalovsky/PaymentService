from fastapi import FastAPI

from src.api.api_errors import register_exception_handlers
from src.api.v1.routers.health import health_router
from src.api.v1.routers.payments import payments_router
from src.core.logging import setup_logging

setup_logging()

app = FastAPI(title="Payment Processing Service")

register_exception_handlers(app)

app.include_router(health_router)
app.include_router(payments_router)
