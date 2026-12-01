"""
SQLite database layer for Duplication Finder.

Resolves the database path from ``backend.settings.cfg``, initialises
the schema, and provides connection helpers.

Usage
-----
    from backend.db import init_db, get_db, close_db

    conn = init_db()       # one-off, runs schema + migrations
    conn = get_db()        # per-request (new connection each call)
    close_db(conn)         # when you are done with a connection
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from backend.settings import cfg

# ---------------------------------------------------------------------------
# Internal state
# ---------------------------------------------------------------------------

_schema_initialized: bool = False

# ---------------------------------------------------------------------------
# Path resolution
# ---------------------------------------------------------------------------

def _resolve_db_path() -> Path:
    """Return the absolute path for the SQLite database file.

    * If ``cfg.db_path`` looks like an absolute path (contains ``/`` as the
      first character) it is used directly.
    * Otherwise it is resolved relative to the project root
      (two levels above this file: ``backend/db/`` → ``backend/`` → project).
    """
    db_path_str: str = cfg.db_path
    path = Path(db_path_str)

    if path.is_absolute():
        return path

    # Relative to project root (parent of backend/)
    project_root = Path(__file__).resolve().parent.parent.parent
    return project_root / path


# ---------------------------------------------------------------------------
# Schema loading
# ---------------------------------------------------------------------------

def _get_schema_sql() -> str:
    """Read and return the contents of ``schema.sql``."""
    schema_path = Path(__file__).resolve().parent / "schema.sql"
    with open(schema_path, encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------------------
# Migration support
# ---------------------------------------------------------------------------

# Current schema version — bump this every time schema.sql changes.
CURRENT_SCHEMA_VERSION: int = 2


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply any pending migrations (placeholder for future schema changes).

    Currently only marks version 1 as applied if it is not already present.
    """
    cursor = conn.cursor()

    # Check current version
    cursor.execute("SELECT MAX(version) FROM migrations")
    row = cursor.fetchone()
    current_version: int = row[0] if row[0] is not None else 0

    # Apply migrations from (current + 1) up to CURRENT_SCHEMA_VERSION
    version = current_version + 1
    while version <= CURRENT_SCHEMA_VERSION:
        if version == 2:
            # Add signature column to sessions table (auth rewrite)
            try:
                cursor.execute(
                    "ALTER TABLE sessions ADD COLUMN signature TEXT NOT NULL DEFAULT ''"
                )
            except sqlite3.OperationalError:
                pass  # Column already exists
        cursor.execute(
            "INSERT INTO migrations (version) VALUES (?)",
            (version,),
        )
        version += 1

    conn.commit()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def init_db() -> sqlite3.Connection:
    """Initialise the database: create directories, apply schema, run migrations.

    * Creates parent directories for the DB file if they do not exist.
    * Opens a SQLite connection with ``check_same_thread=False``.
    * Executes the schema from ``schema.sql``.
    * Checks and applies pending migrations.
    * Marks the current schema version as applied.
    * Sets ``row_factory = sqlite3.Row`` for dict-like row access.

    Returns
    -------
    sqlite3.Connection
        A configured connection ready for use.
    """
    global _schema_initialized

    db_path = _resolve_db_path()

    # Ensure parent directories exist
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row

    # Enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON")

    # Apply schema if not already done
    if not _schema_initialized:
        schema_sql = _get_schema_sql()
        conn.executescript(schema_sql)
        _schema_initialized = True

    # Apply pending migrations
    _apply_migrations(conn)

    return conn


def get_db() -> sqlite3.Connection:
    """Return a new database connection for the current request.

    Calls ``init_db()`` lazily on first use so the schema is guaranteed
    to exist before any query runs.

    Returns
    -------
    sqlite3.Connection
        A fresh connection with ``row_factory = sqlite3.Row`` and
        foreign keys enabled.
    """
    conn = init_db()
    return conn


def close_db(conn: sqlite3.Connection) -> None:
    """Close a database connection.

    Parameters
    ----------
    conn : sqlite3.Connection
        The connection to close.
    """
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
