from fastapi import FastAPI

from src.api.v1.routers.health import router as health_router
from src.api.v1.routers.payments import router as payments_router

app = FastAPI(title="Payment Processing Service")
app.include_router(health_router)
app.include_router(payments_router)
