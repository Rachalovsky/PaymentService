from fastapi import APIRouter

health_router = APIRouter(prefix="/health", tags=["health"])


@health_router.get("", status_code=200)
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}
