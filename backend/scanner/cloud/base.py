"""Abstract base connector for cloud storage integrations.

Provides the interface that all cloud storage connectors must implement,
along with the shared FileEntry data class used to represent discovered files.

Standard library only.
"""

from __future__ import annotations

import abc
import json
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from typing import Any


@dataclass
class FileEntry:
    """Represents a single file found during cloud or local scanning.

    Attributes:
        id: Unique identifier for the file (cloud ID or local hash key).
        path: Full path or resource URL of the file.
        name: Human-readable file name (may include extension).
        size: File size in bytes. Use 0 if unknown.
        mime_type: MIME type string, e.g. 'image/png'. 'unknown' if unavailable.
        sha256: SHA-256 hex digest of file contents. Empty string if not yet computed.
        created_time: ISO 8601 creation timestamp. Empty string if unavailable.
        modified_time: ISO 8601 last-modified timestamp. Empty string if unavailable.
        source: Provider name that discovered the file, e.g. 'google_drive'.
        metadata: Arbitrary key-value pairs from the provider API.
        is_selected_for_delete: Whether the user has marked this file for deletion.
    """

    id: str
    path: str
    name: str
    size: int = 0
    mime_type: str = "unknown"
    sha256: str = ""
    created_time: str = ""
    modified_time: str = ""
    source: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    is_selected_for_delete: bool = False

    def __str__(self) -> str:
        return f"FileEntry(name={self.name!r}, id={self.id!r}, source={self.source!r})"


class CloudConnector(abc.ABC):
    """Abstract base class for cloud storage connectors.

    Every concrete connector must implement the abstract methods below.
    The base class provides shared HTTP helpers and rate-limit tracking.
    """

    NAME: str = "generic"  # Override in subclass, e.g. "google_drive"

    def __init__(self) -> None:
        """Initialise the connector with empty credentials."""
        self._credentials: dict[str, Any] = {}
        self._connected: bool = False
        self._last_request_time: float = 0.0
        self._rate_limit_delay: float = 1.0  # seconds between API calls

    # ------------------------------------------------------------------
    # Abstract interface – must be implemented by every subclass
    # ------------------------------------------------------------------

    @abc.abstractmethod
    def connect(self, creds: dict[str, Any]) -> bool:
        """Connect to the cloud service using the provided credentials.

        Args:
            creds: Provider-specific credential dictionary. At minimum must
                   contain an ``access_token`` key. Other keys depend on the
                   provider (e.g. ``refresh_token``, ``client_id``).

        Returns:
            True if the connection succeeded, False otherwise.
        """
        ...  # pragma: no cover

    @abc.abstractmethod
    def scan(self, paths: list[str]) -> list[FileEntry]:
        """Scan the cloud storage for files.

        Args:
            paths: List of folder paths or query filters to scan.
                   Subclasses may interpret these differently
                   (e.g. Google Drive query strings, Dropbox paths).

        Returns:
            List of FileEntry objects representing discovered files.
        """
        ...  # pragma: no cover

    @abc.abstractmethod
    def remove(self, file_id: str) -> dict[str, Any]:
        """Remove a file from cloud storage by its provider-specific ID.

        Args:
            file_id: The unique identifier of the file within the provider.

        Returns:
            A dict with at least a ``success`` boolean and optionally a
            ``message`` key describing the outcome.
        """
        ...  # pragma: no cover

    @abc.abstractmethod
    def _parse_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Parse a raw API response dict into a FileEntry.

        Args:
            raw: One item from the provider's list/search response.

        Returns:
            A populated FileEntry instance.
        """
        ...  # pragma: no cover

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        """Whether the connector has an active session."""
        return self._connected

    def _wait_for_rate_limit(self) -> None:
        """Sleep if needed to stay within the configured rate limit."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < self._rate_limit_delay:
            time.sleep(self._rate_limit_delay - elapsed)
        self._last_request_time = time.monotonic()

    def _api_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> dict[str, Any] | list[Any] | None:
        """Make an HTTP request to a REST API with rate-limiting and error handling.

        Args:
            method: HTTP method ('GET', 'POST', 'DELETE').
            url: Full URL of the endpoint.
            headers: Extra HTTP headers. The connector may add auth headers.
            body: Request body bytes (for POST/DELETE).

        Returns:
            The parsed JSON response (dict or list), or None on error.
        """
        self._wait_for_rate_limit()
        req = urllib.request.Request(url, method=method, data=body)
        if headers:
            for key, value in headers.items():
                req.add_header(key, value)

        try:
            with urllib.request.urlopen(req) as response:  # noqa: SIM117
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            status = exc.code
            if status == 401:
                self._connected = False
            elif status == 429:
                # Retry after delay specified by Retry-After header, or a default
                retry_after = exc.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else 30
                time.sleep(delay)
                return self._api_request(method, url, headers, body)
            # Silently swallow other HTTP errors and return None
            return None
        except (urllib.error.URLError, OSError):
            return None

    def _build_auth_header(self) -> dict[str, str]:
        """Build an OAuth2 Bearer header from stored credentials."""
        token = self._credentials.get("access_token", "")
        if not token:
            return {}
        return {"Authorization": f"Bearer {token}"}
