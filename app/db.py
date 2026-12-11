"""Database repository supporting PostgreSQL (production) and SQLite (local/tests)."""

from datetime import datetime, timezone
import os
import sqlite3
import threading
from typing import Any
from urllib.parse import urlparse


class DatabaseError(Exception):
    """Raised when a database operation fails."""


class BaseRepository:
    """Interface for storing and querying operational notes."""

    def initialize(self) -> None:
        raise NotImplementedError

    def ping(self) -> bool:
        raise NotImplementedError

    def list_notes(self, limit: int = 50) -> list[dict[str, Any]]:
        raise NotImplementedError

    def create_note(self, title: str, status: str = "open") -> dict[str, Any]:
        raise NotImplementedError

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def close(self) -> None:
        pass


class SqliteRepository(BaseRepository):
    """SQLite-backed repository for local development and unit tests."""

    def __init__(self, database_url: str) -> None:
        parsed = urlparse(database_url)
        raw_path = database_url.removeprefix("sqlite:///") if database_url.startswith("sqlite:///") else parsed.path
        if raw_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(raw_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(raw_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()

    def initialize(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def ping(self) -> bool:
        try:
            with self._lock:
                self._conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    def list_notes(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, status, created_at FROM notes ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_note(self, title: str, status: str = "open") -> dict[str, Any]:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO notes (title, status, created_at) VALUES (?, ?, ?)",
                (title, status, created_at),
            )
            self._conn.commit()
            note_id = int(cursor.lastrowid)
        return {
            "id": note_id,
            "title": title,
            "status": status,
            "created_at": created_at,
        }

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, title, status, created_at FROM notes WHERE id = ?",
                (note_id,),
            ).fetchone()
        return dict(row) if row else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class PostgresRepository(BaseRepository):
    """PostgreSQL-backed repository using psycopg connection pooling."""

    def __init__(self, database_url: str) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise DatabaseError("psycopg is required for PostgreSQL URLs") from exc

        self._psycopg = psycopg
        self._dict_row = dict_row
        self._database_url = database_url

    def _connect(self):
        return self._psycopg.connect(
            self._database_url,
            connect_timeout=5,
            row_factory=self._dict_row,
        )

    def initialize(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS notes (
                        id SERIAL PRIMARY KEY,
                        title TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
            conn.commit()

    def ping(self) -> bool:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            return True
        except Exception:
            return False

    def list_notes(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, status, created_at FROM notes ORDER BY id DESC LIMIT %s",
                    (limit,),
                )
                rows = cur.fetchall()
        for row in rows:
            if hasattr(row["created_at"], "isoformat"):
                row["created_at"] = row["created_at"].isoformat()
        return list(rows)

    def create_note(self, title: str, status: str = "open") -> dict[str, Any]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO notes (title, status)
                    VALUES (%s, %s)
                    RETURNING id, title, status, created_at
                    """,
                    (title, status),
                )
                row = cur.fetchone()
            conn.commit()
        if row and hasattr(row["created_at"], "isoformat"):
            row["created_at"] = row["created_at"].isoformat()
        return dict(row)

    def get_note(self, note_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, title, status, created_at FROM notes WHERE id = %s",
                    (note_id,),
                )
                row = cur.fetchone()
        if row and hasattr(row["created_at"], "isoformat"):
            row["created_at"] = row["created_at"].isoformat()
        return dict(row) if row else None


def create_repository(database_url: str) -> BaseRepository:
    """Instantiate the appropriate repository implementation for database_url."""
    if database_url.startswith("postgres://") or database_url.startswith("postgresql://"):
        return PostgresRepository(database_url)
    if database_url.startswith("sqlite:///"):
        return SqliteRepository(database_url)
    raise ValueError(f"Unsupported DATABASE_URL scheme: {database_url}")
