"""
Persistent storage for scan results and application settings using SQLite.
Uses parameterised queries throughout.
"""

import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

# Use timezone-aware UTC for Python 3.11+
try:
    from datetime import UTC
except ImportError:
    UTC = datetime.timezone.utc


@dataclass
class AppSetting:
    """Application setting stored in database."""
    key: str
    value: str
    description: str = ""
    is_secret: bool = False
    updated_at: str = ""


@dataclass
class CloudCredential:
    """Cloud storage connector credentials."""
    id: str
    provider: str  # google_drive, dropbox, onedrive
    name: str      # User-friendly name for this credential set
    credentials_json: str  # Encrypted JSON with provider-specific fields
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


@dataclass
class ScanRecord:
    scan_id: str
    created_at: str
    total_files: int
    total_size: int
    duplicate_count: int
    wasted_space: int
    sources_scanned: list[str]
    status: str  # "pending" | "running" | "complete" | "error"
    error_message: Optional[str]
    duplicate_groups_json: Optional[str]  # JSON-serialized DuplicateGroup list

    def to_dict(self) -> dict:
        groups = []
        if self.duplicate_groups_json:
            groups = json.loads(self.duplicate_groups_json)
        return {
            "scan_id": self.scan_id,
            "created_at": self.created_at,
            "total_files": self.total_files,
            "total_size": self.total_size,
            "duplicate_count": self.duplicate_count,
            "wasted_space": self.wasted_space,
            "sources_scanned": self.sources_scanned,
            "status": self.status,
            "error_message": self.error_message,
            "duplicate_groups": groups,
        }


class ScanStorage:
    """SQLite-backed storage for scan results."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self):
        conn = self._get_conn()
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS scans (
                    scan_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    total_files INTEGER NOT NULL DEFAULT 0,
                    total_size INTEGER NOT NULL DEFAULT 0,
                    duplicate_count INTEGER NOT NULL DEFAULT 0,
                    wasted_space INTEGER NOT NULL DEFAULT 0,
                    sources_scanned TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_message TEXT,
                    duplicate_groups_json TEXT,
                    updated_at TEXT NOT NULL
                )
            """)
            # Application settings table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    is_secret BOOLEAN DEFAULT FALSE,
                    updated_at TEXT NOT NULL
                )
            """)
            # Cloud connector credentials table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS cloud_credentials (
                    id TEXT PRIMARY KEY,
                    provider TEXT NOT NULL,
                    name TEXT NOT NULL,
                    credentials_json TEXT NOT NULL,
                    is_active BOOLEAN DEFAULT TRUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(provider, name)
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def create_scan(self, sources: list[str], status: str = "running") -> str:
        scan_id = str(uuid4())
        created = datetime.now(UTC).isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                """
                INSERT INTO scans (scan_id, created_at, total_files, total_size,
                                   duplicate_count, wasted_space, sources_scanned,
                                   status, error_message, duplicate_groups_json, updated_at)
                VALUES (?, ?, 0, 0, 0, 0, ?, ?, NULL, NULL, ?)
                """,
                (scan_id, created, json.dumps(sources), status, created)
            )
            conn.commit()
        finally:
            conn.close()
        return scan_id

    def update_scan(
        self,
        scan_id: str,
        total_files: int = 0,
        total_size: int = 0,
        duplicate_count: int = 0,
        wasted_space: int = 0,
        status: str = "running",
        error_message: Optional[str] = None,
        duplicate_groups_json: Optional[str] = None,
    ):
        updated = datetime.now(UTC).isoformat()
        conn = self._get_conn()
        try:
            conn.execute(
                """
                UPDATE scans SET total_files=?, total_size=?, duplicate_count=?,
                    wasted_space=?, status=?, error_message=?,
                    duplicate_groups_json=?, updated_at=?
                WHERE scan_id=?
                """,
                (
                    total_files, total_size, duplicate_count, wasted_space,
                    status, error_message, duplicate_groups_json, updated, scan_id
                )
            )
            conn.commit()
        finally:
            conn.close()

    def get_scan(self, scan_id: str) -> Optional[ScanRecord]:
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT * FROM scans WHERE scan_id=?", (scan_id,)).fetchone()
            if not row:
                return None
            return ScanRecord(
                scan_id=row["scan_id"],
                created_at=row["created_at"],
                total_files=row["total_files"],
                total_size=row["total_size"],
                duplicate_count=row["duplicate_count"],
                wasted_space=row["wasted_space"],
                sources_scanned=json.loads(row["sources_scanned"]),
                status=row["status"],
                error_message=row["error_message"],
                duplicate_groups_json=row["duplicate_groups_json"],
            )
        finally:
            conn.close()

    def list_scans(self, limit: int = 20) -> list[ScanRecord]:
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM scans ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [
                ScanRecord(
                    scan_id=r["scan_id"],
                    created_at=r["created_at"],
                    total_files=r["total_files"],
                    total_size=r["total_size"],
                    duplicate_count=r["duplicate_count"],
                    wasted_space=r["wasted_space"],
                    sources_scanned=json.loads(r["sources_scanned"]),
                    status=r["status"],
                    error_message=r["error_message"],
                    duplicate_groups_json=r["duplicate_groups_json"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def delete_scan(self, scan_id: str) -> bool:
        conn = self._get_conn()
        try:
            cursor = conn.execute("DELETE FROM scans WHERE scan_id=?", (scan_id,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Application Settings
    # ------------------------------------------------------------------

    def get_setting(self, key: str) -> Optional[AppSetting]:
        """Get a single setting by key."""
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT * FROM app_settings WHERE key=?", (key,)).fetchone()
            if not row:
                return None
            return AppSetting(
                key=row["key"],
                value=row["value"],
                description=row["description"],
                is_secret=bool(row["is_secret"]),
                updated_at=row["updated_at"],
            )
        finally:
            conn.close()

    def get_all_settings(self) -> list[AppSetting]:
        """Get all settings."""
        conn = self._get_conn()
        try:
            rows = conn.execute("SELECT * FROM app_settings ORDER BY key").fetchall()
            return [
                AppSetting(
                    key=r["key"],
                    value=r["value"],
                    description=r["description"],
                    is_secret=bool(r["is_secret"]),
                    updated_at=r["updated_at"],
                )
                for r in rows
            ]
        finally:
            conn.close()

    def set_setting(self, key: str, value: str, description: str = "", is_secret: bool = False) -> AppSetting:
        """Set a setting value (upsert)."""
        updated = datetime.now(UTC).isoformat()
        conn = self._get_conn()
        try:
            conn.execute("""
                INSERT INTO app_settings (key, value, description, is_secret, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value=excluded.value,
                    description=excluded.description,
                    is_secret=excluded.is_secret,
                    updated_at=excluded.updated_at
            """, (key, value, description, is_secret, updated))
            conn.commit()
            return AppSetting(key=key, value=value, description=description, is_secret=is_secret, updated_at=updated)
        finally:
            conn.close()

    def delete_setting(self, key: str) -> bool:
        """Delete a setting."""
        conn = self._get_conn()
        try:
            cursor = conn.execute("DELETE FROM app_settings WHERE key=?", (key,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Cloud Connector Credentials
    # ------------------------------------------------------------------

    def add_cloud_credential(self, provider: str, name: str, credentials: dict[str, Any]) -> CloudCredential:
        """Add or update cloud connector credentials."""
        from uuid import uuid4
        cred_id = str(uuid4())
        created = datetime.now(UTC).isoformat()
        updated = created
        creds_json = json.dumps(credentials)
        conn = self._get_conn()
        try:
            conn.execute("""
                INSERT INTO cloud_credentials (id, provider, name, credentials_json, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, TRUE, ?, ?)
                ON CONFLICT(provider, name) DO UPDATE SET
                    credentials_json=excluded.credentials_json,
                    is_active=TRUE,
                    updated_at=excluded.updated_at
            """, (cred_id, provider, name, creds_json, created, updated))
            conn.commit()
            return CloudCredential(
                id=cred_id, provider=provider, name=name,
                credentials_json=creds_json, is_active=True,
                created_at=created, updated_at=updated
            )
        finally:
            conn.close()

    def get_cloud_credential(self, provider: str, name: str) -> Optional[CloudCredential]:
        """Get cloud credentials by provider and name."""
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM cloud_credentials WHERE provider=? AND name=?",
                (provider, name)
            ).fetchone()
            if not row:
                return None
            return CloudCredential(
                id=row["id"], provider=row["provider"], name=row["name"],
                credentials_json=row["credentials_json"],
                is_active=bool(row["is_active"]),
                created_at=row["created_at"], updated_at=row["updated_at"]
            )
        finally:
            conn.close()

    def list_cloud_credentials(self, provider: Optional[str] = None) -> list[CloudCredential]:
        """List all cloud credentials, optionally filtered by provider."""
        conn = self._get_conn()
        try:
            if provider:
                rows = conn.execute(
                    "SELECT * FROM cloud_credentials WHERE provider=? ORDER BY created_at DESC",
                    (provider,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM cloud_credentials ORDER BY created_at DESC"
                ).fetchall()
            return [
                CloudCredential(
                    id=r["id"], provider=r["provider"], name=r["name"],
                    credentials_json=r["credentials_json"],
                    is_active=bool(r["is_active"]),
                    created_at=r["created_at"], updated_at=r["updated_at"]
                )
                for r in rows
            ]
        finally:
            conn.close()

    def delete_cloud_credential(self, provider: str, name: str) -> bool:
        """Delete cloud credentials."""
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                "DELETE FROM cloud_credentials WHERE provider=? AND name=?",
                (provider, name)
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()

    def set_cloud_credential_active(self, provider: str, name: str, active: bool) -> bool:
        """Activate/deactivate a cloud credential."""
        updated = datetime.now(UTC).isoformat()
        conn = self._get_conn()
        try:
            cursor = conn.execute("""
                UPDATE cloud_credentials SET is_active=?, updated_at=?
                WHERE provider=? AND name=?
            """, (active, updated, provider, name))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()
