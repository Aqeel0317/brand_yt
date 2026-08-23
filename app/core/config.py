from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Database ────────────────────────────────────────────────────────
    # Local dev / default: SQLite file (see db/database.py).
    # Production (Azure): set DB_HOST/DB_USER/DB_PASSWORD/DB_NAME and the
    # app automatically switches to Azure Database for PostgreSQL Flexible
    # Server. DATABASE_URL is an escape hatch if you'd rather pass a full
    # connection string directly.
    DATABASE_URL: str = ""
    DB_USER: str = ""
    DB_PASSWORD: str = ""
    DB_HOST: str = ""
    DB_PORT: int = 5432
    DB_NAME: str = ""
    DB_SSLMODE: str = "require"

    # ── Auth ────────────────────────────────────────────────────────────
    JWT_SECRET: str = "change-me-to-a-long-random-string"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    # ── Admin console ───────────────────────────────────────────────────
    ADMIN_EMAIL: str = "admin@brandselevates.online"
    ADMIN_PASSWORD: str = "Password@1122"

    # ── Azure OpenAI (text) — GPT-4.1-mini deployment ─────────────────
    AZURE_OPENAI_ENDPOINT: str = ""
    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_DEPLOYMENT: str = "gpt-4.1-mini"
    AZURE_OPENAI_API_VERSION: str = "2024-08-01-preview"

    # ── Azure AI Speech (voice) — Jarvis speech-to-text + text-to-speech ──
    AZURE_SPEECH_KEY: str = ""
    AZURE_SPEECH_REGION: str = ""
    AZURE_SPEECH_VOICE: str = "en-US-JennyNeural"
    AZURE_SPEECH_LANGUAGE: str = "en-US"

    # ── Trending topic search (DuckDuckGo — no API key required) ──────
    DDG_MAX_RESULTS: int = 8
    DDG_REGION: str = "wt-wt"

    # ── YouTube Data API ──────────────────────────────────────────────
    YOUTUBE_API_KEY: str = ""

    # ── Push notifications (Firebase Cloud Messaging) ──────────────────
    # Either set FCM_SERVICE_ACCOUNT_JSON (+ FCM_PROJECT_ID) to use the
    # HTTP v1 API, or fall back to the legacy FCM_SERVER_KEY header.
    FCM_SERVER_KEY: str = ""
    FCM_SERVICE_ACCOUNT_JSON: str = ""
    FCM_PROJECT_ID: str = ""
    FCM_VAPID_PUBLIC_KEY: str = ""
    REMINDER_SWEEP_INTERVAL_MINUTES: int = 15

    # ── App behavior ────────────────────────────────────────────────────
    ROADMAP_DAYS: int = 7
    CHANNEL_FETCH_TIMEOUT_SECONDS: float = 15.0

    # ── CORS ────────────────────────────────────────────────────────────
    ALLOWED_ORIGINS: str = "http://localhost:5173"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
