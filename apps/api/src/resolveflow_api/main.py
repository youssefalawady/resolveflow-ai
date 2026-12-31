import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI
from sqlalchemy import select, update

from resolveflow_api import conversation_memory
from resolveflow_api.config import get_settings
from resolveflow_api.models import Conversation
from resolveflow_api.routes import complaints
from resolveflow_api.routes.accounts import authorize
from resolveflow_api.routes.accounts import router as accounts_router
from resolveflow_api.routes.calls import router as calls_router
from resolveflow_api.routes.complaints import router as complaints_router
from resolveflow_api.routes.demo import router as demo_router
from resolveflow_api.routes.desk import router as desk_router
from resolveflow_api.routes.health import router as health_router
from resolveflow_api.routes.staff import router as staff_router
from resolveflow_api.routes.voice_lab import router as voice_lab_router

settings = get_settings()


async def maintenance() -> None:
    while True:
        await asyncio.sleep(60)
        try:
            now = datetime.now(UTC)
            async with complaints.sessions.begin() as session:
                await conversation_memory.expire(session, now)
                pending = list(
                    await session.scalars(
                        select(Conversation.pending_review)
                        .where(
                            Conversation.pending_review.is_not(None),
                            Conversation.expires
                            < now + timedelta(hours=settings.conversation_hours, minutes=-10),
                        )
                        .limit(5)
                    )
                )
            agents = complaints.agent_workflow() if pending else None
            if agents:
                for case_id in pending:
                    if case_id:
                        # One recovery attempt per interrupted dispatch, even across workers.
                        async with complaints.sessions.begin() as session:
                            claimed = await session.scalar(
                                update(Conversation)
                                .where(Conversation.pending_review == case_id)
                                .values(pending_review=None)
                                .returning(Conversation.id)
                            )
                        if claimed:
                            await complaints.review_in_background(agents, case_id)
        except Exception as exc:
            logging.getLogger(__name__).warning("Memory maintenance failed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        complaints.agent_workflow()  # loads the model's library now, not during the first call
    except Exception as exc:
        logging.getLogger(__name__).warning("Agents are not ready: %s", type(exc).__name__)
    job = asyncio.create_task(maintenance())
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version="0.1.0",
    description="Foundation API for the ResolveFlow AI complaint-resolution system.",
)
app.include_router(health_router)
app.include_router(voice_lab_router)
app.include_router(complaints_router, dependencies=[Depends(authorize)])
app.include_router(staff_router)
app.include_router(demo_router, dependencies=[Depends(authorize)])
app.include_router(accounts_router)
app.include_router(calls_router, dependencies=[Depends(authorize)])
app.include_router(desk_router, dependencies=[Depends(authorize)])


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {
        "service": settings.app_name,
        "docs": "/docs",
        "health": "/health/ready",
    }
