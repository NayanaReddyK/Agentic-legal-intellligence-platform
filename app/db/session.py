"""SQLAlchemy engine and session management.

Uses DATABASE_URL when configured (e.g., PostgreSQL from docker-compose.yml),
and falls back to a local SQLite database for zero-config local development
and automated tests when Docker/Postgres is not running.
"""

from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


DEFAULT_SQLITE_URL = "sqlite:///./nyaya_app.db"


def get_database_url() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL)


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, future=True)


engine = _make_engine(get_database_url())
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine=None) -> None:
    """Create all relational tables if they do not yet exist."""
    from app.db import models  # noqa: F401

    bind = target_engine or engine
    Base.metadata.create_all(bind=bind)
    _add_missing_columns(bind)


def _add_missing_columns(bind) -> None:
    """create_all does not alter existing tables; add the few columns introduced later."""
    from sqlalchemy import inspect, text

    additions = {
        "findings": {"validation_status": "VARCHAR(32) NOT NULL DEFAULT ''", "redraft_json": "JSON"},
        "reports": {"kind": "VARCHAR(32) NOT NULL DEFAULT 'review'"},
    }
    inspector = inspect(bind)
    with bind.begin() as conn:
        for table, columns in additions.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
