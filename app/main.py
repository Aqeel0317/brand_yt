import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, auth, channel, competitor, jarvis, lessons, notifications, onboarding, roadmap
from app.core.config import get_settings
from app.db.database import Base, engine

logger = logging.getLogger("app.startup")
settings = get_settings()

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
app.include_router(jarvis.router)
app.include_router(admin.router)
