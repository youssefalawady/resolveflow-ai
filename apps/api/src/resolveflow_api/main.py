from fastapi import FastAPI

from resolveflow_api.config import get_settings
from resolveflow_api.routes.accounts import router as accounts_router
from resolveflow_api.routes.calls import router as calls_router
from resolveflow_api.routes.complaints import router as complaints_router
from resolveflow_api.routes.demo import router as demo_router
from resolveflow_api.routes.desk import router as desk_router
from resolveflow_api.routes.health import router as health_router
from resolveflow_api.routes.staff import router as staff_router
from resolveflow_api.routes.voice_lab import router as voice_lab_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="Foundation API for the ResolveFlow AI complaint-resolution system.",
)
app.include_router(health_router)
app.include_router(voice_lab_router)
app.include_router(complaints_router)
app.include_router(staff_router)
app.include_router(demo_router)
app.include_router(accounts_router)
app.include_router(calls_router)
app.include_router(desk_router)


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "docs": "/docs",
        "health": "/health/ready",
    }
