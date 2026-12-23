from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config.settings import PROJECT_ROOT, get_settings

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "mycodeai.db"


def resolve_database_url(configured_url: str = "") -> str:
    """Resolve and validate the configured SQLite or PostgreSQL database URL."""
    raw = (configured_url or "").strip()
    if not raw:
        DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
    if raw.startswith("postgresql+psycopg://"):
        return raw
    if not raw.startswith("sqlite:///"):
        raise ValueError(
            "Unsupported DATABASE_URL scheme; use sqlite:/// or postgresql+psycopg://."
        )
    db_part = raw[len("sqlite:///"):]
    if db_part == ":memory:":
        return raw
    db_path = Path(db_part)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


DATABASE_URL = resolve_database_url(get_settings().database_url)

def configure_sqlite_pragmas(target_engine) -> None:
    """Attach SQLite reliability pragmas on connect.

    Note: PRAGMA foreign_keys is intentionally left OFF because existing data
    contains legacy FK violations; cascades are enforced manually in application
    cleanup (e.g., cleanup_user_account).
    """

    @event.listens_for(target_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


def create_dialect_engine(database_url: str):
    """Create a SQLAlchemy engine configured for SQLite or PostgreSQL."""
    if database_url.startswith("sqlite:///"):
        eng = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
        )
        configure_sqlite_pragmas(eng)
        return eng
    return create_engine(
        database_url,
        pool_size=3,
        max_overflow=5,
        pool_timeout=30,
        pool_recycle=1800,
        pool_pre_ping=True,
    )


engine = create_dialect_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Ensure the database schema is migrated to Alembic head."""
    from backend.app.database.migrate import ensure_migrated

    ensure_migrated(engine, auto_migrate=get_settings().auto_migrate)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
