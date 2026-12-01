"""
Configuration loader — all settings from environment variables.

Every value is read from environment variables or a `.env` file.
No hardcoded secrets, credentials or paths.

Usage:
    from settings import cfg
    print(cfg.app_name)
    print(cfg.db_path)
"""

from __future__ import annotations

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
# .env loading — try project root, then parent dir
# ---------------------------------------------------------------------------

_dotenv_loaded: bool = False
_dotenv_path: Path | None = None


def _load_dotenv(force: bool = False) -> Path | None:
    """Locate and load a .env file. Returns the path, or None.

    By default, only loads once. Pass force=True to reload (useful for testing).
    """
    global _dotenv_loaded, _dotenv_path
    if _dotenv_loaded and not force:
        return _dotenv_path

    candidates = [
        Path(__file__).resolve().parent / ".env",
        Path(__file__).resolve().parent.parent / ".env",
    ]
    for candidate in candidates:
        if candidate.is_file():
            _parse_env_file(candidate)
            _dotenv_path = candidate
            _dotenv_loaded = True
            return candidate
    _dotenv_loaded = True
    return None


def _parse_env_file(path: Path) -> None:
    """Parse a .env file into os.environ (skip comments and blanks).

    Does not override existing environment variables.
    """
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("\"'")
            if key and key not in os.environ:
                os.environ[key] = value


def reset_settings() -> None:
    """Reset the settings module state for testing.

    Clears the loaded .env flag and the singleton instance.
    """
    global _dotenv_loaded, _dotenv_path, cfg
    _dotenv_loaded = False
    _dotenv_path = None
    # Note: cfg is a frozen dataclass instance, can't truly reset it.
    # Tests should create new AppSettings instances directly.

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _env(key: str, default: str = "") -> str:
    """Read an env var, returning the default if missing or empty."""
    return os.environ.get(key, default)


def _env_bool(key: str, default: bool = False) -> bool:
    """Read a boolean env var (accepts 1/0, true/false, yes/no)."""
    raw = _env(key, "").lower()
    if raw in {"1", "true", "yes"}:
        return True
    if raw in {"0", "false", "no", ""}:
        return default
    return default


def _env_int(key: str, default: int = 0) -> int:
    """Read an integer env var."""
    raw = _env(key, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(key: str, default: float = 0.0) -> float:
    """Read a float env var."""
    raw = _env(key, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_list(key: str, default: list[str] | None = None) -> list[str]:
    """Read a comma-separated env var into a list of stripped, non-empty strings."""
    raw = _env(key, "")
    if not raw:
        return default or []
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Settings dataclass — mirrors the old Settings class but 100% env-driven
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AppSettings:
    """Immutable snapshot of all application settings, read from env."""

    # -- Application --------------------------------------------------------
    app_name: str = "Duplication Finder"
    app_version: str = "0.1.0"
    debug: bool = False
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # -- Database -----------------------------------------------------------
    # Relative path resolved against the project root (parent of backend/)
    db_path: str = "data/app.db"

    # -- Security -----------------------------------------------------------
    secret_key: str = ""
    admin_username: str = ""
    admin_password: str = ""
    session_max_age: int = 3600  # seconds
    password_min_length: int = 8

    # -- CORS ---------------------------------------------------------------
    allowed_origins: list[str] = field(default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"])

    # -- Logging ------------------------------------------------------------
    log_level: str = "INFO"
    log_format: str = "standard"

    # -- Scanning -----------------------------------------------------------
    max_scan_depth: int = 20
    max_file_size: int = 104857600  # 100 MB — files larger than this are skipped
    max_scan_results: int = 10000

    # -- Cloud connectors (optional — disabled if credentials missing) ------
    # Google Drive
    google_drive_credentials_path: str = ""
    # Dropbox
    dropbox_token: str = ""
    # OneDrive
    onedrive_tenant_id: str = ""
    onedrive_client_id: str = ""
    onedrive_client_secret: str = ""

    # -- Rate limiting ------------------------------------------------------
    rate_limit_enabled: bool = True
    rate_limit_max_requests: int = 20
    rate_limit_window_seconds: int = 60

    # -- Data directory (absolute path, resolved at load time) --------------
    data_dir: str = ""
    logs_dir: str = ""

    # -----------------------------------------------------------------------
    # Validation — called on construction
    # -----------------------------------------------------------------------

    def __post_init__(self) -> None:
        # Derive absolute data/logs dirs from project root
        project_root = Path(__file__).resolve().parent.parent  # /Users/.../Duplication
        data = str(project_root / self.db_path if "/" not in self.db_path else Path(self.db_path))
        logs = str(project_root / "data" / "logs")

        object.__setattr__(self, "data_dir", str(project_root / "data"))
        object.__setattr__(self, "logs_dir", logs)

        # Ensure data & logs directories exist
        Path(project_root / "data").mkdir(parents=True, exist_ok=True)
        Path(logs).mkdir(parents=True, exist_ok=True)

        # Validate required security values
        if not self.secret_key:
            raise RuntimeError(
                "SECRET_KEY is not set. Generate one: openssl rand -hex 32"
            )
        if not self.admin_username or not self.admin_password:
            raise RuntimeError(
                "ADMIN_USERNAME and ADMIN_PASSWORD must be set in .env"
            )
        if self.password_min_length < 8:
            raise RuntimeError("PASSWORD_MIN_LENGTH must be at least 8")

    @classmethod
    def from_env(cls) -> "AppSettings":
        """Create an AppSettings instance from environment variables.

        This is the primary way to create settings in production.
        Tests can monkeypatch os.environ before calling this.
        """
        _load_dotenv()
        return cls(
            app_name=_env("APP_NAME", "Duplication Finder"),
            app_version=_env("APP_VERSION", "0.1.0"),
            debug=_env_bool("DEBUG", False),
            app_host=_env("APP_HOST", "0.0.0.0"),
            app_port=_env_int("APP_PORT", 8000),
            db_path=_env("DB_PATH", "data/app.db"),
            secret_key=_env("SECRET_KEY", ""),
            admin_username=_env("ADMIN_USERNAME", ""),
            admin_password=_env("ADMIN_PASSWORD", ""),
            session_max_age=_env_int("SESSION_MAX_AGE", 3600),
            password_min_length=_env_int("PASSWORD_MIN_LENGTH", 8),
            allowed_origins=_env_list("ALLOWED_ORIGINS", ["http://localhost:5173", "http://localhost:3000"]),
            log_level=_env("LOG_LEVEL", "INFO"),
            log_format=_env("LOG_FORMAT", "standard"),
            max_scan_depth=_env_int("MAX_SCAN_DEPTH", 20),
            max_file_size=_env_int("MAX_FILE_SIZE", 104857600),
            max_scan_results=_env_int("MAX_SCAN_RESULTS", 10000),
            google_drive_credentials_path=_env("GOOGLE_DRIVE_CREDENTIALS_PATH", ""),
            dropbox_token=_env("DROPBOX_TOKEN", ""),
            onedrive_tenant_id=_env("ONEDRIVE_TENANT_ID", ""),
            onedrive_client_id=_env("ONEDRIVE_CLIENT_ID", ""),
            onedrive_client_secret=_env("ONEDRIVE_CLIENT_SECRET", ""),
            rate_limit_enabled=_env_bool("RATE_LIMIT_ENABLED", True),
            rate_limit_max_requests=_env_int("RATE_LIMIT_MAX_REQUESTS", 20),
            rate_limit_window_seconds=_env_int("RATE_LIMIT_WINDOW_SECONDS", 60),
        )


# ---------------------------------------------------------------------------
# Singleton — the one object every module imports (lazy-loaded)
# ---------------------------------------------------------------------------

_cfg_instance: AppSettings | None = None


def get_cfg() -> AppSettings:
    """Get the global settings instance, creating it on first access.

    This allows tests to monkeypatch environment variables before
    the settings are loaded.
    """
    global _cfg_instance
    if _cfg_instance is None:
        _load_dotenv()
        _cfg_instance = AppSettings(
            app_name=_env("APP_NAME", "Duplication Finder"),
            app_version=_env("APP_VERSION", "0.1.0"),
            debug=_env_bool("DEBUG", False),
            app_host=_env("APP_HOST", "0.0.0.0"),
            app_port=_env_int("APP_PORT", 8000),

            db_path=_env("DB_PATH", "data/app.db"),

            secret_key=_env("SECRET_KEY", ""),
            admin_username=_env("ADMIN_USERNAME", ""),
            admin_password=_env("ADMIN_PASSWORD", ""),
            session_max_age=_env_int("SESSION_MAX_AGE", 3600),
            password_min_length=_env_int("PASSWORD_MIN_LENGTH", 8),

            allowed_origins=_env_list("ALLOWED_ORIGINS", ["http://localhost:5173", "http://localhost:3000"]),

            log_level=_env("LOG_LEVEL", "INFO"),
            log_format=_env("LOG_FORMAT", "standard"),

            max_scan_depth=_env_int("MAX_SCAN_DEPTH", 20),
            max_file_size=_env_int("MAX_FILE_SIZE", 104857600),
            max_scan_results=_env_int("MAX_SCAN_RESULTS", 10000),

            google_drive_credentials_path=_env("GOOGLE_DRIVE_CREDENTIALS_PATH", ""),
            dropbox_token=_env("DROPBOX_TOKEN", ""),
            onedrive_tenant_id=_env("ONEDRIVE_TENANT_ID", ""),
            onedrive_client_id=_env("ONEDRIVE_CLIENT_ID", ""),
            onedrive_client_secret=_env("ONEDRIVE_CLIENT_SECRET", ""),

            rate_limit_enabled=_env_bool("RATE_LIMIT_ENABLED", True),
            rate_limit_max_requests=_env_int("RATE_LIMIT_MAX_REQUESTS", 20),
            rate_limit_window_seconds=_env_int("RATE_LIMIT_WINDOW_SECONDS", 60),
        )
    return _cfg_instance


# Backward compatibility: cfg is a property-like object that delegates to get_cfg()
class _CfgProxy:
    """Proxy that delegates attribute access to the lazy-loaded cfg instance."""

    def __getattr__(self, name: str):
        return getattr(get_cfg(), name)

    def __setattr__(self, name: str, value):
        if name == "_CfgProxy__dict__":
            super().__setattr__(name, value)
        else:
            raise AttributeError("cfg is read-only; use get_cfg() to get a new instance")

    def __dir__(self):
        return dir(get_cfg())


cfg = _CfgProxy()
