import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, auth, channel, competitor, lessons, notifications, onboarding, roadmap
from app.core.config import get_settings
from app.db.database import Base, engine
from app.services.reminder_scheduler import run_reminder_sweep

logger = logging.getLogger("app.startup")
settings = get_settings()
scheduler = AsyncIOScheduler()

app = FastAPI(
    title="YouTube Growth Copilot API",
    description=(
        "Backend for the YouTube channel growth tool — auth, onboarding "
        "quiz + AI niche suggestions, channel linking/analysis, and "
        "AI-generated weekly content roadmaps (video ideas, thumbnail "
        "prompts, captions, hashtags, posting times), grounded in live "
        "DuckDuckGo trending search results and powered by GPT-4.1-mini "
        "via Azure OpenAI."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    # create_all() is fine here: it only creates missing tables, it never
    # ALTERs existing ones. For a running deployment where the schema
    # changes later, prefer real Alembic migrations instead.
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables ensured.")

    async def _sweep_job():
        try:
            result = await run_reminder_sweep()
            logger.info("Reminder sweep: %s", result)
        except Exception:
            logger.exception("Reminder sweep failed")

    scheduler.add_job(
        _sweep_job,
        "interval",
        minutes=settings.REMINDER_SWEEP_INTERVAL_MINUTES,
        id="reminder_sweep",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Reminder scheduler started (every %s min).", settings.REMINDER_SWEEP_INTERVAL_MINUTES
    )


@app.on_event("shutdown")
def on_shutdown():
    scheduler.shutdown(wait=False)


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(onboarding.router)
app.include_router(channel.router)
app.include_router(competitor.router)
app.include_router(roadmap.router)
app.include_router(lessons.router)
app.include_router(notifications.router)
app.include_router(admin.router)



