"""Tests for backend/security/auth.py

Tests password hashing, session tokens, user creation, authentication,
token validation, token invalidation, expired session cleanup, and init.

Uses a temporary SQLite file via monkeypatching _resolve_db_path.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

# Ensure env vars are set before importing settings
os.environ.setdefault("SECRET_KEY", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "adminpass123")

sys.path.insert(0, "/Users/bipin/Desktop/Duplication")

from unittest.mock import patch

from backend.db.connection import _resolve_db_path


# ---------------------------------------------------------------------------
# Temp DB helpers
# ---------------------------------------------------------------------------

def get_temp_db():
    """Create a temp file and return its path."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


def init_temp_db(db_path):
    """Init schema on a specific DB path by patching _resolve_db_path."""
    import backend.db.connection as conn_mod

    conn_mod._schema_initialized = False

    def fake_resolve():
        from pathlib import Path
        return Path(db_path)

    with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
        conn_mod.init_db()


# ---------------------------------------------------------------------------
# Password helpers
# ---------------------------------------------------------------------------

def test_hash_password_returns_string():
    from backend.security.auth import hash_password
    result = hash_password("testpass")
    assert isinstance(result, str)
    assert len(result) > 0


def test_verify_password_correct():
    from backend.security.auth import hash_password, verify_password
    hashed = hash_password("mypassword")
    assert verify_password("mypassword", hashed) is True


def test_verify_password_wrong():
    from backend.security.auth import hash_password, verify_password
    hashed = hash_password("mypassword")
    assert verify_password("wrongpassword", hashed) is False


def test_hash_password_different_hashes_each_time():
    from backend.security.auth import hash_password
    h1 = hash_password("same")
    h2 = hash_password("same")
    assert h1 != h2  # different salts


def test_verify_password_different_hashes_same_password():
    from backend.security.auth import hash_password, verify_password
    h1 = hash_password("same")
    h2 = hash_password("same")
    assert verify_password("same", h1) is True
    assert verify_password("same", h2) is True


# ---------------------------------------------------------------------------
# Token helpers (private but testable)
# ---------------------------------------------------------------------------

def test_generate_token_returns_hex():
    from backend.security.auth import _generate_token
    token = _generate_token()
    assert isinstance(token, str)
    assert len(token) == 64  # 32 bytes = 64 hex chars
    int(token, 16)  # valid hex


def test_generate_tokens_are_unique():
    from backend.security.auth import _generate_token
    t1 = _generate_token()
    t2 = _generate_token()
    assert t1 != t2


def test_hmac_signature_is_consistent():
    from backend.security.auth import _hmac_signature
    sig1 = _hmac_signature("tokentest")
    sig2 = _hmac_signature("tokentest")
    assert sig1 == sig2


def test_hmac_signature_differs_with_different_token():
    from backend.security.auth import _hmac_signature
    sig1 = _hmac_signature("token1")
    sig2 = _hmac_signature("token2")
    assert sig1 != sig2


# ---------------------------------------------------------------------------
# create_user
# ---------------------------------------------------------------------------

def test_create_user_success():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid = create_user("newuser", "new@test.com", "pass123long")
            assert uid is not None
            assert isinstance(uid, int)
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_create_user_duplicate_username():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid1 = create_user("dupuser", None, "pass123long")
            uid2 = create_user("dupuser", None, "anotherpass123")
            assert uid1 is not None
            assert uid2 is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_create_user_short_password():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid = create_user("shortpw", None, "x")
            assert uid is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_create_user_empty_username():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid = create_user("", None, "pass123long")
            assert uid is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_create_user_empty_password():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid = create_user("someuser", None, "")
            assert uid is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_create_user_role_is_user():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user
            uid = create_user("roleuser", None, "pass123long")
            assert uid is not None
            conn = conn_mod.get_db()
            try:
                row = conn.execute("SELECT role FROM users WHERE id = ?", (uid,)).fetchone()
                assert row["role"] == "user"
            finally:
                conn_mod.close_db(conn)
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# authenticate
# ---------------------------------------------------------------------------

def test_authenticate_success():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user, authenticate
            create_user("authuser", None, "pass123long")
            result = authenticate("authuser", "pass123long")
            assert result is not None
            assert result["username"] == "authuser"
            assert "token" in result
            assert "expires_at" in result
            assert isinstance(result["token"], str)
            assert len(result["token"]) == 64
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_authenticate_wrong_password():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user, authenticate
            create_user("authuser2", None, "pass123long")
            result = authenticate("authuser2", "wrongpass123")
            assert result is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_authenticate_nonexistent_user():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import authenticate
            result = authenticate("noone", "pass123long")
            assert result is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# validate_token
# ---------------------------------------------------------------------------

def test_validate_token_valid():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user, authenticate, validate_token
            create_user("valuser", None, "pass123long")
            result = authenticate("valuser", "pass123long")
            token = result["token"]
            validated = validate_token(token)
            assert validated is not None
            assert validated["username"] == "valuser"
            assert "user_id" in validated
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_validate_token_wrong_signature():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user, authenticate, validate_token, _hmac_signature
            create_user("valuser2", None, "pass123long")
            result = authenticate("valuser2", "pass123long")
            # Manually corrupt the signature in the database
            conn = conn_mod.get_db()
            try:
                cur = conn.cursor()
                cur.execute("UPDATE sessions SET signature = 'corrupted' WHERE token = ?", (result["token"],))
                conn.commit()
            finally:
                conn_mod.close_db(conn)
            validated = validate_token(result["token"])
            assert validated is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_validate_token_empty_token():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import validate_token
            assert validate_token("") is None
            assert validate_token(None) is None
            assert validate_token("nonexistent") is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_validate_token_expired():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import _hmac_signature, validate_token
            from backend.security.auth import _generate_token
            # Insert an expired session directly
            conn = conn_mod.get_db()
            try:
                cur = conn.cursor()
                # First create a user
                cur.execute(
                    "INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
                    ("expuser", "$2b$12$dummy", "user")
                )
                conn.commit()
                uid = cur.lastrowid
                token = _generate_token()
                sig = _hmac_signature(token)
                # Insert session with past expiry
                past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
                cur.execute(
                    "INSERT INTO sessions (user_id, token, signature, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (uid, token, sig, past, past)
                )
                conn.commit()
            finally:
                conn_mod.close_db(conn)

            validated = validate_token(token)
            assert validated is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# invalidate_token
# ---------------------------------------------------------------------------

def test_invalidate_token_existing():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import create_user, authenticate, invalidate_token, validate_token
            create_user("invuser", None, "pass123long")
            result = authenticate("invuser", "pass123long")
            token = result["token"]
            # Token works before invalidation
            assert validate_token(token) is not None
            # Invalidate
            deleted = invalidate_token(token)
            assert deleted is True
            # Token no longer works
            assert validate_token(token) is None
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_invalidate_token_nonexistent():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import invalidate_token
            deleted = invalidate_token("nonexistenttoken")
            assert deleted is False
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# _cleanup_expired_sessions
# ---------------------------------------------------------------------------

def test_cleanup_expired_removes_old():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import _cleanup_expired_sessions
            from backend.security.auth import _generate_token, _hmac_signature
            conn = conn_mod.get_db()
            try:
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
                    ("cleanupuser", "$2b$12$dummy", "user")
                )
                conn.commit()
                uid = cur.lastrowid
                # Insert one expired, one valid
                token1 = _generate_token()
                sig1 = _hmac_signature(token1)
                past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
                cur.execute(
                    "INSERT INTO sessions (user_id, token, signature, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (uid, token1, sig1, past, past)
                )
                token2 = _generate_token()
                sig2 = _hmac_signature(token2)
                future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
                cur.execute(
                    "INSERT INTO sessions (user_id, token, signature, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (uid, token2, sig2, future, future)
                )
                conn.commit()
            finally:
                conn_mod.close_db(conn)

            removed = _cleanup_expired_sessions()
            assert removed == 1

            # Verify: only the valid session remains
            conn = conn_mod.get_db()
            try:
                count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
                assert count == 1
            finally:
                conn_mod.close_db(conn)
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# init_auth / _ensure_admin_user
# ---------------------------------------------------------------------------

def test_init_auth_creates_admin():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import init_auth
            admin_id = init_auth()
            assert admin_id is not None
            assert isinstance(admin_id, int)

            conn = conn_mod.get_db()
            try:
                row = conn.execute("SELECT username, role FROM users WHERE id = ?", (admin_id,)).fetchone()
                assert row["username"] == "admin"
                assert row["role"] == "admin"
            finally:
                conn_mod.close_db(conn)
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_ensure_admin_idempotent():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import _ensure_admin_user
            id1 = _ensure_admin_user()
            id2 = _ensure_admin_user()
            assert id1 == id2

            conn = conn_mod.get_db()
            try:
                count = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
                assert count == 1
            finally:
                conn_mod.close_db(conn)
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


def test_authenticate_admin():
    db_path = get_temp_db()
    try:
        init_temp_db(db_path)
        import backend.db.connection as conn_mod

        def fake_resolve():
            from pathlib import Path
            return Path(db_path)

        with patch.object(conn_mod, "_resolve_db_path", fake_resolve):
            from backend.security.auth import init_auth, authenticate, validate_token
            admin_id = init_auth()
            result = authenticate("admin", "adminpass123")
            assert result is not None
            assert result["username"] == "admin"
            assert result["role"] == "admin"
            assert result["user_id"] == admin_id

            # Validate token works
            validated = validate_token(result["token"])
            assert validated is not None
            assert validated["role"] == "admin"
    finally:
        if os.path.exists(db_path):
            os.unlink(db_path)


# ---------------------------------------------------------------------------
# Run all tests
# ---------------------------------------------------------------------------

def run_all():
    """Run all test functions and report results."""
    import types

    tests = [obj for name, obj in globals().items()
             if name.startswith("test_") and isinstance(obj, types.FunctionType)]

    passed = 0
    failed = 0
    errors = []

    for test_fn in tests:
        try:
            import backend.db.connection as conn_mod
            conn_mod._schema_initialized = False

            test_fn()
            passed += 1
            print(f"  PASS {test_fn.__name__}")
        except Exception as e:
            failed += 1
            errors.append((test_fn.__name__, e))
            print(f"  FAIL {test_fn.__name__}: {e}")

    print(f"\n{passed}/{passed + failed} tests passed")
    for name, err in errors:
        print(f"  {name}: {err}")

    return failed == 0


if __name__ == "__main__":
    success = run_all()
    sys.exit(0 if success else 1)
