from collections.abc import Generator
from os import environ

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


engine = None
SessionLocal = None


def _current_database_url() -> str:
    return environ.get("DATABASE_URL") or get_settings().database_url


def _engine_kwargs_for(database_url: str) -> dict:
    kwargs: dict = {}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    if database_url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True
    return kwargs


def _build_engine(database_url: str):
    return create_engine(database_url, future=True, **_engine_kwargs_for(database_url))


def _build_session_factory(bind_engine):
    return sessionmaker(bind=bind_engine, autocommit=False, autoflush=False, expire_on_commit=False)


def _ensure_database_initialized() -> None:
    global engine, SessionLocal

    current_url = _current_database_url()
    if engine is not None and SessionLocal is not None and str(engine.url) == current_url:
        return

    if engine is not None:
        try:
            engine.dispose()
        except Exception:
            pass

    engine = _build_engine(current_url)
    SessionLocal = _build_session_factory(engine)


def get_engine():
    _ensure_database_initialized()
    return engine


def configure_database(database_url: str) -> None:
    global engine, SessionLocal

    environ["DATABASE_URL"] = database_url

    if engine is not None:
        try:
            engine.dispose()
        except Exception:
            pass

    engine = _build_engine(database_url)
    SessionLocal = _build_session_factory(engine)


def get_db() -> Generator[Session, None, None]:
    _ensure_database_initialized()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def initialize_database(metadata) -> None:
    _ensure_database_initialized()
    settings = get_settings()
    database_url = str(engine.url)
    if database_url.startswith("postgresql") and settings.database_enable_pgvector:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    metadata.create_all(bind=engine)

    # Schema migration: add new columns if they don't exist
    with engine.begin() as _conn:
        for _col, _typedef in [
            ("solutions", "TEXT DEFAULT ''"),
            ("trouble_shooting", "TEXT DEFAULT ''"),
            ("heat_score_override", "FLOAT DEFAULT NULL"),
        ]:
            try:
                _conn.execute(text(f"ALTER TABLE memory_item ADD COLUMN {_col} {_typedef}"))
            except Exception:
                pass
