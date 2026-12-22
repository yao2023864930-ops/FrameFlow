from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from frameflow.db.models import Base


LOGGER = logging.getLogger("frameflow.db")


class Database:
    """SQLite access with WAL and serialized writes.

    Each worker thread gets its own SQLAlchemy session/connection; write
    transactions are serialized with a process-local lock to avoid
    `database is locked` storms under thumbnail/scan concurrency.
    """

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{path.resolve().as_posix()}"
        self.engine = create_engine(
            url,
            connect_args={"timeout": 10, "check_same_thread": False},
            pool_pre_ping=True,
            future=True,
        )
        self._write_lock = threading.RLock()
        self._session_factory = sessionmaker(
            bind=self.engine, expire_on_commit=False, autoflush=False, future=True
        )

        @event.listens_for(self.engine, "connect")
        def _set_pragmas(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA busy_timeout=5000")
            finally:
                cursor.close()

    def create_schema(self) -> None:
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as connection:
            current = connection.execute(text("PRAGMA user_version")).scalar_one()
            if current < 1:
                connection.execute(text("PRAGMA user_version=1"))
        LOGGER.info("database ready: %s", self.path)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @contextmanager
    def write_session(self) -> Iterator[Session]:
        with self._write_lock:
            session = self._session_factory()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

    def dispose(self) -> None:
        self.engine.dispose()
