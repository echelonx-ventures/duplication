"""Tests for comprehensive settings update through UI - all fields configurable."""
import os
import sys
import pytest

sys.path.insert(0, "/Users/bipin/Desktop/Duplication")

from backend.settings import AppSettings, _load_dotenv


def _clear_app_env(monkeypatch):
    """Clear all app-related env vars that may be set in the local environment."""
    for key in [
        "APP_NAME", "APP_VERSION", "APP_HOST", "APP_PORT", "DEBUG",
        "DB_PATH", "DB_TYPE", "SECRET_KEY", "ADMIN_USERNAME",
        "ADMIN_PASSWORD", "SESSION_MAX_AGE", "LOG_LEVEL", "LOG_FORMAT",
        "SCAN_PATHS", "EXCLUDE_DIRS", "FILE_TYPES", "MIN_FILE_SIZE",
        "GOOGLE_DRIVE_CREDENTIALS_PATH", "DROPBOX_CREDENTIALS_PATH",
        "ONEDRIVE_CREDENTIALS_PATH", "RATE_LIMIT_MAX_REQUESTS",
        "RATE_LIMIT_WINDOW_SECONDS", "ALLOWED_ORIGINS", "PASSWORD_MIN_LENGTH",
    ]:
        monkeypatch.delenv(key, raising=False)


def reset_settings():
    """Reset the module-level cached settings for tests."""
    import importlib
    import backend.settings as mod
    if hasattr(mod, "_cached_default_settings") and mod._cached_default_settings is not None:
        mod._cached_default_settings = None
    importlib.reload(mod)


@pytest.mark.asyncio
async def test_update_all_settings_fields(monkeypatch):
    """Test that update_settings handles all fields from the UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    # Update with all fields that UI sends
    payload = {
        "scan_settings": {
            "scan_paths": "/home/user,/data",
            "exclude_dirs": ".git,node_modules",
            "file_types": "jpg,png,mp4",
            "min_file_size": 0,
            "max_scan_depth": 10,
            "max_file_size_mb": 500,
            "scan_timeout": 3600,
            "hash_algorithm": "sha256",
            "dedup_strategy": "size+hash",
            "max_scan_results": 10000,
            "scan_concurrent_files": 10,
            "exclude_hidden": True,
            "include_hidden": False,
            "follow_symlinks": False,
        },
        "system_settings": {
            "app_host": "0.0.0.0",
            "app_port": 8000,
            "debug": False,
            "log_level": "info",
            "log_format": "json",
            "session_timeout": 3600,
            "max_file_size_mb": 500,
        },
        "database_settings": {
            "db_path": "data/dupfinder.db",
            "db_type": "sqlite",
        },
        "cloud_settings": {
            "google_drive_credentials_path": "/home/user/.gdrive.json",
            "dropbox_credentials_path": "/home/user/.dropbox.json",
            "onedrive_credentials_path": "/home/user/.onedrive.json",
        },
        "security_settings": {
            "admin_password": "newsecurepass999",
            "password_min_length": 8,
            "rate_limit_max_requests": 100,
            "rate_limit_window_seconds": 60,
            "allowed_origins": "http://localhost:5173",
        },
    }
    result = settings.update_settings(payload)
    assert result.get("message") == "Settings updated successfully"

    # Verify they persist
    config = settings.get_all_settings()
    assert config["scan_paths"] == "/home/user,/data"
    assert config["exclude_dirs"] == ".git,node_modules"
    assert config["file_types"] == "jpg,png,mp4"
    assert config["log_level"] == "info"
    assert config["password_min_length"] == 8
    assert config["admin_password"] == "newsecurepass999"


@pytest.mark.asyncio
async def test_update_admin_password_via_ui(monkeypatch):
    """Test changing admin password through the settings endpoint."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    current_pw = settings.admin_password
    resp = settings.update_settings({"admin_password": "newsecurepass999"})
    assert resp.get("message") == "Settings updated successfully"
    assert settings.admin_password == "newsecurepass999"

    # Reset
    settings.update_settings({"admin_password": current_pw})
    assert settings.admin_password == current_pw


@pytest.mark.asyncio
async def test_settings_edge_cases(monkeypatch):
    """Test boundary and empty values."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    # Empty scan paths
    resp = settings.update_settings({"scan_paths": ""})
    assert resp.get("message") == "Settings updated successfully"

    # Very large max_scan_depth
    resp = settings.update_settings({"max_scan_depth": 50})
    assert resp.get("message") == "Settings updated successfully"

    # Zero min_file_size
    resp = settings.update_settings({"min_file_size": 0})
    assert resp.get("message") == "Settings updated successfully"

    # Large max_file_size_mb
    resp = settings.update_settings({"max_file_size_mb": 10000})
    assert resp.get("message") == "Settings updated successfully"

    # Very short session timeout
    resp = settings.update_settings({"session_timeout": 60})
    assert resp.get("message") == "Settings updated successfully"


@pytest.mark.asyncio
async def test_settings_cloud_credentials_paths(monkeypatch):
    """Test that cloud credential paths can be configured through UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "google_drive_credentials_path": "/custom/path/gdrive.json",
        "dropbox_credentials_path": "/custom/path/dropbox.json",
        "onedrive_credentials_path": "/custom/path/onedrive.json",
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["google_drive_credentials_path"] == "/custom/path/gdrive.json"
    assert config["dropbox_credentials_path"] == "/custom/path/dropbox.json"
    assert config["onedrive_credentials_path"] == "/custom/path/onedrive.json"


@pytest.mark.asyncio
async def test_settings_rate_limiting_config(monkeypatch):
    """Test rate limiting settings are configurable through UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "rate_limit_max_requests": 50,
        "rate_limit_window_seconds": 30,
        "allowed_origins": "http://localhost:3000,http://localhost:5173",
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["rate_limit_max_requests"] == 50
    assert config["rate_limit_window_seconds"] == 30


@pytest.mark.asyncio
async def test_settings_database_config(monkeypatch):
    """Test database settings are configurable through UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "db_path": "/custom/data/app.db",
        "db_type": "sqlite",
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["db_path"] == "/custom/data/app.db"


@pytest.mark.asyncio
async def test_settings_logging_config(monkeypatch):
    """Test logging settings are configurable through UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "log_level": "debug",
        "log_format": "text",
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["log_level"] == "debug"
    assert config["log_format"] == "text"


@pytest.mark.asyncio
async def test_settings_system_config(monkeypatch):
    """Test system settings (host/port/debug) are configurable."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "app_host": "127.0.0.1",
        "app_port": 9000,
        "debug": True,
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["app_host"] == "127.0.0.1"
    assert config["app_port"] == 9000
    assert config["debug"] is True


@pytest.mark.asyncio
async def test_settings_security_config(monkeypatch):
    """Test security settings are configurable through UI."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "password_min_length": 12,
        "allowed_origins": "http://localhost:5173,http://localhost:3000",
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["password_min_length"] == 12


@pytest.mark.asyncio
async def test_settings_partial_update(monkeypatch):
    """Test that updating one field does not reset others."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    # Set multiple fields
    settings.update_settings({
        "scan_paths": "/data",
        "log_level": "debug",
        "app_port": 9000,
    })

    # Update only one
    settings.update_settings({"scan_paths": "/new/data"})

    config = settings.get_all_settings()
    assert config["scan_paths"] == "/new/data"
    assert config["log_level"] == "debug"
    assert config["app_port"] == 9000


@pytest.mark.asyncio
async def test_settings_scan_advanced_options(monkeypatch):
    """Test advanced scan options: hash_algorithm, dedup_strategy, etc."""
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "adminpass123")
    settings = AppSettings.from_env()

    resp = settings.update_settings({
        "hash_algorithm": "md5",
        "dedup_strategy": "size_only",
        "max_scan_results": 5000,
        "scan_concurrent_files": 5,
        "scan_timeout": 1800,
    })
    assert resp.get("message") == "Settings updated successfully"

    config = settings.get_all_settings()
    assert config["hash_algorithm"] == "md5"
    assert config["dedup_strategy"] == "size_only"
    assert config["max_scan_results"] == 5000
    assert config["scan_concurrent_files"] == 5
    assert config["scan_timeout"] == 1800


if __name__ == "__main__":
    pytest.main([__file__, "-v"])