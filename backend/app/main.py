import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api.v1 import (agent, analytics, assistant, auth, calls, conversations, dev, escalations, health, incidents, kb, learn_tools, platform,
                        rtc, telemetry, tickets, voice)
from app.config import get_settings
from app.core.rate_limit import limiter
from app.monitoring import otel, sentry
from app.monitoring.backend import record_backend_requests, sweeper_loop

@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.rtc.hub import hub
    hub.loop = asyncio.get_running_loop()
    tasks = [asyncio.create_task(sweeper_loop()), asyncio.create_task(rtc.sweeper_loop())] if get_settings().environment != "test" else []
    yield
    for t in tasks:
        t.cancel()
    from app.avatar import service as avatar_svc      # a billed avatar session must never outlive the server
    await asyncio.get_running_loop().run_in_executor(None, avatar_svc.shutdown)


app = FastAPI(title="ResolveIQ API", version="0.2.0", lifespan=lifespan)
sentry.init()
otel.setup(app)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware, allow_origins=get_settings().cors_list, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


app.middleware("http")(record_backend_requests)


@app.exception_handler(RateLimitExceeded)
async def _rate_limited(request: Request, exc: RateLimitExceeded):
    return JSONResponse({"detail": "Too many requests. Please slow down."}, status_code=429)


app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(conversations.router, prefix="/api/v1")
app.include_router(escalations.router, prefix="/api/v1")
app.include_router(agent.router, prefix="/api/v1")
app.include_router(calls.router, prefix="/api/v1")
app.include_router(tickets.router, prefix="/api/v1")
app.include_router(analytics.router, prefix="/api/v1")
app.include_router(kb.router, prefix="/api/v1")
app.include_router(voice.router, prefix="/api/v1")
app.include_router(assistant.router, prefix="/api/v1")
app.include_router(platform.router, prefix="/api/v1")
app.include_router(learn_tools.router, prefix="/api/v1")
app.include_router(telemetry.router, prefix="/api/v1")
app.include_router(incidents.router, prefix="/api/v1")
app.include_router(dev.router, prefix="/api/v1")
app.include_router(rtc.router, prefix="/api/v1")
