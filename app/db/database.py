import logging

from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger("app.db")

settings = get_settings()

if settings.DB_HOST and settings.DB_USER:
    # Azure Database for PostgreSQL Flexible Server. Built programmatically
    # (rather than an f-string) so special characters like '@' in the
    # password don't get mis-parsed as part of the host.
    db_url = URL.create(
        drivername="postgresql+psycopg2",
        username=settings.DB_USER,
        password=settings.DB_PASSWORD,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
        query={"sslmode": settings.DB_SSLMODE} if settings.DB_SSLMODE else {},
    )
    engine = create_engine(db_url, pool_pre_ping=True)
    logger.info("Using Azure PostgreSQL: host=%s db=%s", settings.DB_HOST, settings.DB_NAME)
else:
    if settings.DB_HOST or settings.DB_USER:
        raise RuntimeError(
            "Partial DB configuration detected: both DB_HOST and DB_USER "
            f"must be set together. Got DB_HOST={settings.DB_HOST!r}, "
            f"DB_USER={settings.DB_USER!r}."
        )
    # Local / default dev database — plain SQLite file. Swap to Azure
    # Postgres in production simply by setting DB_HOST/DB_USER/DB_PASSWORD/
    # DB_NAME env vars — no code changes required.
    db_url = settings.DATABASE_URL or "sqlite:///./youtube_tool.db"
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args, pool_pre_ping=True)
    logger.info("Using local database: %s", db_url)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
