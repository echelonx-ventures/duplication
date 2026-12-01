"""Tests for settings module."""
import os
import pytest
from backend.settings import AppSettings, _load_dotenv, reset_settings


def _clear_app_env(monkeypatch):
    """Remove all app-related env vars."""
    for key in list(os.environ.keys()):
        if key.startswith(("APP_", "DB_", "SECRET_", "ADMIN_", "SESSION_",
                           "LOG_", "ALLOWED_", "PASSWORD_MIN_", "DEBUG",
                           "RATE_", "MAX_", "GOOGLE_", "DROPBOX_", "ONEDRIVE_")):
            monkeypatch.delenv(key, raising=False)


def test_default_settings(monkeypatch):
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("SECRET_KEY", "test_key")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    settings = AppSettings.from_env()
    assert settings.app_name == "Duplication Finder"
    assert settings.app_version == "0.1.0"
    assert settings.app_host == "0.0.0.0"
    assert settings.app_port == 8000
    assert settings.db_path == "data/app.db"
    assert settings.secret_key == "test_key"
    assert settings.admin_username == "admin"
    assert settings.admin_password == "admin123"
    assert settings.session_max_age == 3600
    assert settings.log_level == "INFO"
    assert "http://localhost:5173" in settings.allowed_origins


def test_custom_settings(monkeypatch):
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setenv("APP_NAME", "TestApp")
    monkeypatch.setenv("APP_PORT", "9000")
    monkeypatch.setenv("DB_PATH", "/tmp/test.db")
    monkeypatch.setenv("SECRET_KEY", "custom_key")
    monkeypatch.setenv("ADMIN_USERNAME", "testuser")
    monkeypatch.setenv("ADMIN_PASSWORD", "testpass")
    settings = AppSettings.from_env()
    assert settings.app_name == "TestApp"
    assert settings.app_port == 9000
    assert settings.db_path == "/tmp/test.db"
    assert settings.secret_key == "custom_key"
    assert settings.admin_username == "testuser"
    assert settings.admin_password == "testpass"


def test_missing_secret_key(monkeypatch):
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setattr("backend.settings._load_dotenv", lambda: None)
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        AppSettings.from_env()


def test_missing_admin_password(monkeypatch):
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setattr("backend.settings._load_dotenv", lambda: None)
    monkeypatch.setenv("SECRET_KEY", "test_key")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    with pytest.raises(RuntimeError, match="ADMIN"):
        AppSettings.from_env()


def test_missing_admin_username(monkeypatch):
    _clear_app_env(monkeypatch)
    reset_settings()
    monkeypatch.setattr("backend.settings._load_dotenv", lambda: None)
    monkeypatch.setenv("SECRET_KEY", "test_key")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin123")
    with pytest.raises(RuntimeError, match="ADMIN"):
        AppSettings.from_env()


def test_load_dotenv_returns_none_or_path():
    reset_settings()
    result = _load_dotenv()
    assert result is None or hasattr(result, "is_file")