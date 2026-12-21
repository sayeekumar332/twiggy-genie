import os
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker



def normalize_database_url(url: str) -> str:
    """Hosted Postgres (Neon, Render, Supabase) hands out postgres:// or postgresql://
    URLs; SQLAlchemy needs the psycopg 3 driver named explicitly."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = normalize_database_url(os.environ.get("DATABASE_URL", "sqlite:///./twiggy.db"))

# pool_pre_ping: serverless Postgres closes idle connections; reconnect instead of failing
engine = create_engine(DATABASE_URL, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def utcnow() -> datetime:
    """Naive UTC, so SQLite and Postgres behave the same."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_session() -> Session:
    return SessionLocal()


def get_db(request: Request):
    """FastAPI dependency: one session per request, from the app's session factory."""
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()
