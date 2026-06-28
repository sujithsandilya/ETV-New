"""SQLAlchemy engine and session for ETV (ASR + TTS history, shared users)."""
import logging
import os

from dotenv import load_dotenv
from fastapi import HTTPException
from sqlalchemy.orm import declarative_base

from app.config import BACKEND_ROOT

load_dotenv(BACKEND_ROOT / ".env")

logger = logging.getLogger("ASR")
Base = declarative_base()

engine = None
SessionLocal = None
DATABASE_URL = ""


def resolve_database_url() -> str:
    explicit = os.getenv("DATABASE_URL", "").strip()
    if not explicit:
        logger.error(
            "DATABASE_URL is not set. Create database 'ETV' in pgAdmin and set "
            "DATABASE_URL=postgresql+psycopg2://USER:PASSWORD@localhost:5432/ETV"
        )
        return ""
    if not explicit.startswith("postgresql"):
        logger.error("DATABASE_URL must use PostgreSQL (postgresql+psycopg2://...)")
        return ""
    return explicit


def _create_engine(url: str):
    from sqlalchemy import create_engine

    kwargs = {"pool_pre_ping": True}
    if url.startswith("postgresql"):
        kwargs["connect_args"] = {"connect_timeout": 5}
    return create_engine(url, **kwargs)


def _ensure_engine() -> None:
    global engine, SessionLocal, DATABASE_URL
    if engine is not None and SessionLocal is not None:
        return
    if not DATABASE_URL:
        DATABASE_URL = resolve_database_url()
    if not DATABASE_URL:
        logger.warning("No database URL — auth/history return 503 until DATABASE_URL is set")
        return
    try:
        from sqlalchemy.orm import sessionmaker

        engine = _create_engine(DATABASE_URL)
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        logger.info("ETV database: PostgreSQL")
    except Exception as exc:
        logger.error("Failed to create database engine: %s", exc)
        engine = None
        SessionLocal = None


def init_db() -> None:
    _ensure_engine()
    if engine is None:
        return
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from app.models.asr_history import AsrHistoryEntry  # noqa: F401
    from app.models.password_reset import PasswordResetOtp  # noqa: F401
    from app.models.tts_history import TtsHistoryEntry  # noqa: F401
    from app.models.user import User  # noqa: F401

    try:
        Base.metadata.create_all(bind=engine, checkfirst=True)
        logger.info("Database tables ensured (create_all)")
    except OperationalError as exc:
        logger.warning(
            "PostgreSQL not reachable at startup (auth/history return 503 until DB is up): %s",
            exc,
        )
        return
    except Exception as exc:
        logger.error("create_all failed: %s", exc)

    try:
        _migrate_history_user_id("asr_history")
        _migrate_history_user_id("tts_history")
    except Exception as exc:
        logger.warning("History user_id migration skipped or failed: %s", exc)


def _migrate_history_user_id(table: str) -> None:
    if engine is None:
        return
    from sqlalchemy import text

    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    f"ALTER TABLE {table} "
                    "ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id)"
                )
            )
    except Exception as exc:
        logger.warning("%s user_id column migration skipped or failed: %s", table, exc)


def get_db():
    _ensure_engine()
    if SessionLocal is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "PostgreSQL not configured. Set DATABASE_URL in back_end/.env "
                "(database 'ETV' in pgAdmin) and ensure the server is running."
            ),
        )
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
