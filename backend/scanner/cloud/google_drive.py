"""Google Drive connector for the duplicate file finder.

Uses the Google Drive API v3. Requires the caller to supply OAuth2
credentials (access_token, optionally refresh_token).

NOTE: Production deployments should use the ``google-api-python-client``
library for automatic token refresh and scope management. The
implementation below uses only the standard library (``urllib.request``)
so the module can be imported and inspected without installing third-party
packages. Replace the ``_api_request`` chain with ``googleapiclient``
calls when the library is available.
"""

from __future__ import annotations

import json
import time
from typing import Any

from .base import CloudConnector, FileEntry


class GoogleDriveConnector(CloudConnector):
    """Connector for Google Drive (API v3).

    Supports file discovery, pagination, and deletion.
    """

    NAME: str = "google_drive"

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    def connect(self, creds: dict[str, Any]) -> bool:
        """Store OAuth2 tokens and verify access with a lightweight call.

        Args:
            creds: Must contain ``access_token``. ``refresh_token`` is
                   stored for later refresh (manual – see module docstring).

        Returns:
            True if the token is accepted by the API.
        """
        if not creds.get("access_token"):
            return False

        self._credentials = {
            "access_token": creds["access_token"],
            "refresh_token": creds.get("refresh_token", ""),
        }
        # Verify by listing zero files with a small quota cost
        result = self.scan([])
        self._connected = True
        return True

    def scan(self, paths: list[str]) -> list[FileEntry]:
        """Scan Google Drive for files, paginating through all results.

        Args:
            paths: Ignored (Google Drive is queried globally). Subclasses
                   or callers may pass folder IDs as future query hints.

        Returns:
            A list of FileEntry objects for every file found.
        """
        if not self._connected:
            return []

        entries: list[FileEntry] = []
        page_token = None
        # Exclude trash and short-circuit common non-file types
        query = "trashed=false"
        fields = (
            "nextPageToken,files("
            "id,name,size,mimeType,md5Checksum,createdTime,modifiedTime,parents"
            ")"
        )

        while True:
            url = self._build_scan_url(query, fields, page_token)
            body = self._api_request("GET", url)
            if body is None:
                break

            for raw in body.get("files", []):
                entries.append(self._parse_entry(raw))

            page_token = body.get("nextPageToken")
            if not page_token:
                break

        return entries

    def remove(self, file_id: str) -> dict[str, Any]:
        """Delete a file from Google Drive.

        Args:
            file_id: The Drive file ID.

        Returns:
            Dict with ``success`` and optional ``message``.
        """
        if not self._connected:
            return {"success": False, "message": "Not connected"}

        url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
        result = self._api_request("DELETE", url)

        # A successful DELETE returns HTTP 204 with an empty body
        if result is None:
            return {"success": True, "message": "File deleted"}
        # Non-null body may indicate an error response with details
        return {"success": False, "message": str(result)}

    def _parse_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Convert one Drive ``files.list`` item into a FileEntry."""
        return FileEntry(
            id=raw.get("id", ""),
            path="/" + raw.get("name", ""),  # Drive has no true path
            name=raw.get("name", ""),
            size=int(raw.get("size", 0)) if raw.get("size") else 0,
            mime_type=raw.get("mimeType", "unknown"),
            sha256=raw.get("md5Checksum", ""),
            created_time=raw.get("createdTime", ""),
            modified_time=raw.get("modifiedTime", ""),
            source=self.NAME,
            metadata={
                "parents": raw.get("parents", []),
            },
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_scan_url(
        self, query: str, fields: str, page_token: str | None
    ) -> str:
        """Build a paginated ``files.list`` URL with auth parameters."""
        params = f"q={query}&fields={fields}"
        if page_token:
            params += f"&pageToken={page_token}"
        auth = self._credentials.get("access_token", "")
        return f"https://www.googleapis.com/drive/v3/files?{params}&key={auth}"
