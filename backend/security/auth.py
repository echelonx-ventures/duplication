"""Authentication module — bcrypt passwords, DB-backed sessions.

All credentials come from .env (via settings.py). Admin user is auto-created
on first start if ADMIN_USERNAME / ADMIN_PASSWORD are set.
"""

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt

from backend.db.connection import close_db, get_db
from backend.settings import cfg


# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    """Hash *password* with bcrypt and return the salted hash as a string."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    """Constant-time check of *password* against a bcrypt *hashed* value."""
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))


# ---------------------------------------------------------------------------
# Session token helpers
# ---------------------------------------------------------------------------

def _generate_token() -> str:
    """Return a cryptographically random hex token (32 bytes = 64 hex chars)."""
    return secrets.token_hex(32)


def _hmac_signature(token: str) -> str:
    """Create an HMAC-SHA256 signature for *token* using SECRET_KEY.

    The signature is stored alongside the token to detect tampering.
    """
    key = cfg.secret_key.encode("utf-8")
    return hmac.new(key, token.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# Database-backed session/user operations
# ---------------------------------------------------------------------------

def _ensure_admin_user() -> int:
    """Create the admin user on first run if ADMIN_USERNAME/PASSWORD are set.

    Returns the admin user id.
    """
    conn = get_db()
    try:
        cur = conn.cursor()

        # Check if admin already exists
        cur.execute("SELECT id FROM users WHERE username = ? AND role = 'admin'",
                     (cfg.admin_username,))
        row = cur.fetchone()
        if row:
            return row["id"]

        # Create admin user
        hashed = hash_password(cfg.admin_password)
        cur.execute(
            "INSERT INTO users (username, email, hashed_password, role) VALUES (?, ?, ?, ?)",
            (cfg.admin_username, None, hashed, "admin")
        )
        conn.commit()
        return cur.lastrowid
    finally:
        close_db(conn)


def create_user(username: str, email: Optional[str], password: str) -> Optional[int]:
    """Register a new user. Returns the user id or None if username taken.

    Validates password length against cfg.password_min_length.
    """
    if not username or not password:
        return None

    if len(password) < cfg.password_min_length:
        return None

    conn = get_db()
    try:
        cur = conn.cursor()

        # Check uniqueness
        cur.execute("SELECT id FROM users WHERE username = ?", (username,))
        if cur.fetchone():
            return None

        hashed = hash_password(password)
        now = datetime.now(timezone.utc).isoformat()
        cur.execute(
            "INSERT INTO users (username, email, hashed_password, role, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (username, email, hashed, "user", now)
        )
        conn.commit()
        return cur.lastrowid
    except sqlite3.IntegrityError:
        return None
    finally:
        close_db(conn)


def authenticate(username: str, password: str) -> Optional[dict]:
    """Authenticate a user by username and plaintext password.

    Returns a dict with user info and a session token on success, None otherwise.
    """
    conn = get_db()
    try:
        cur = conn.cursor()

        cur.execute("SELECT id, username, role FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        if not user:
            return None

        # Verify password
        cur.execute("SELECT hashed_password FROM users WHERE id = ?", (user["id"],))
        hashed_row = cur.fetchone()
        if not verify_password(password, hashed_row["hashed_password"]):
            return None

        # Create session
        token = _generate_token()
        signature = _hmac_signature(token)
        expires = datetime.now(timezone.utc) + timedelta(seconds=cfg.session_max_age)

        cur.execute(
            "INSERT INTO sessions (user_id, token, signature, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user["id"], token, signature, expires.isoformat(), datetime.now(timezone.utc).isoformat())
        )
        conn.commit()

        return {
            "user_id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "token": token,
            "expires_at": expires.isoformat(),
        }
    finally:
        close_db(conn)


def validate_token(token: str) -> Optional[dict]:
    """Validate a session token and return user info if valid.

    Returns None if token is missing, expired, or tampered with.
    """
    if not token:
        return None

    conn = get_db()
    try:
        cur = conn.cursor()
        # Get session with signature and user info
        cur.execute(
            "SELECT s.user_id, s.expires_at, s.signature, u.username, u.role "
            "FROM sessions s JOIN users u ON s.user_id = u.id "
            "WHERE s.token = ? AND s.expires_at > ?",
            (token, datetime.now(timezone.utc).isoformat())
        )
        row = cur.fetchone()
        if not row:
            return None

        # Verify HMAC signature (constant-time)
        expected_sig = _hmac_signature(token)
        if not hmac.compare_digest(expected_sig, row["signature"]):
            return None

        return {
            "user_id": row["user_id"],
            "username": row["username"],
            "role": row["role"],
        }
    finally:
        close_db(conn)


def invalidate_token(token: str) -> bool:
    """Delete a session token. Returns True if it existed."""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        close_db(conn)


def _cleanup_expired_sessions() -> int:
    """Delete all expired sessions. Returns number of removed sessions."""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM sessions WHERE expires_at < ?",
            (datetime.now(timezone.utc).isoformat(),)
        )
        conn.commit()
        return cur.rowcount
    finally:
        close_db(conn)


# ---------------------------------------------------------------------------
# Startup hook
# ---------------------------------------------------------------------------

def init_auth() -> int:
    """Initialize auth: ensure admin user exists, clean old sessions.

    Returns the admin user id. Call this once at app startup.
    """
    admin_id = _ensure_admin_user()
    _cleanup_expired_sessions()
    return admin_id
