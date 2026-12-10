from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DEFAULT_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "mycodeai.db"
DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    """Create all database tables and safely migrate missing columns."""
    from sqlalchemy import text
    from backend.app.database import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()
        }
        if "email" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(255)"))
        if "password_hash" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN password_hash TEXT DEFAULT '' NOT NULL"))
        if "role" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(32) DEFAULT 'user' NOT NULL"))
        if "is_active" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT 1 NOT NULL"))
        conv_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(conversations)")).fetchall()
        }
        if "pinned" not in conv_cols:
            conn.execute(
                text("ALTER TABLE conversations ADD COLUMN pinned BOOLEAN DEFAULT 0 NOT NULL")
            )
        msg_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(messages)")).fetchall()
        }
        if "sources_json" not in msg_cols:
            conn.execute(text("ALTER TABLE messages ADD COLUMN sources_json TEXT"))
        if "rag_used" not in msg_cols:
            conn.execute(text("ALTER TABLE messages ADD COLUMN rag_used BOOLEAN"))
        if "web_search_used" not in msg_cols:
            conn.execute(text("ALTER TABLE messages ADD COLUMN web_search_used BOOLEAN"))
        if "rag_mode" not in msg_cols:
            conn.execute(text("ALTER TABLE messages ADD COLUMN rag_mode VARCHAR(32)"))
        if "rating" not in msg_cols:
            conn.execute(text("ALTER TABLE messages ADD COLUMN rating VARCHAR(16)"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
