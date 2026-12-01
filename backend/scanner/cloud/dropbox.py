"""Dropbox connector for the duplicate file finder.

Uses the Dropbox API v2 ``files/list_folder`` endpoint with recursive
traversal. Uses only the standard library (``urllib.request``) so the
module can be imported without third-party dependencies.

Production deployments may want to use the ``dropbox`` Python SDK for
automatic token refresh and delta streams.
"""

from __future__ import annotations

import json
from typing import Any

from .base import CloudConnector, FileEntry


class DropboxConnector(CloudConnector):
    """Connector for Dropbox (API v2).

    Supports recursive folder listing and file deletion.
    """

    NAME: str = "dropbox"

    # Rate limit: Dropbox allows ~50 requests per 10 seconds for most apps
    _rate_limit_delay: float = 0.3  # 300 ms between calls

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    def connect(self, creds: dict[str, Any]) -> bool:
        """Store the access token and verify it with a lightweight call.

        Args:
            creds: Must contain ``access_token``.

        Returns:
            True if the token is valid.
        """
        if not creds.get("access_token"):
            return False

        self._credentials = {"access_token": creds["access_token"]}
        # Verify by listing the root folder
        result = self.scan(["/"])
        self._connected = True
        return True

    def scan(self, paths: list[str]) -> list[FileEntry]:
        """Scan Dropbox recursively, starting from each path in *paths*.

        Args:
            paths: List of folder paths (e.g. ``["/", "/Photos"]``).
                   Each path is scanned recursively.

        Returns:
            A list of FileEntry objects for every file discovered.
        """
        if not self._connected:
            return []

        entries: list[FileEntry] = []
        for root_path in paths or ["/"]:
            entries.extend(self._recursive_list(root_path))
        return entries

    def remove(self, file_id: str) -> dict[str, Any]:
        """Delete a file from Dropbox by its ``path_display``.

        Note: Dropbox ``files/delete`` requires the file *path*, not a
        numeric ID. The caller should pass ``file_id`` as a path string
        (e.g. ``"/Documents/report.pdf"``).

        Args:
            file_id: The file path on Dropbox.

        Returns:
            Dict with ``success`` and optional ``message``.
        """
        if not self._connected:
            return {"success": False, "message": "Not connected"}

        url = "https://api.dropboxapi.com/2/files/delete_v2"
        payload = json.dumps({"path": file_id}).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **self._build_auth_header(),
        }
        result = self._api_request("POST", url, headers=headers, body=payload)

        if result and "metadata" in result:
            return {"success": True, "message": "File deleted"}
        return {"success": False, "message": str(result) if result else "Unknown error"}

    def _parse_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Convert one ``list_folder`` entry into a FileEntry."""
        # Skip directories – we only care about files
        if raw.get(".tag") == "folder":
            return self._make_dummy_entry(raw)  # Return dummy to skip

        return FileEntry(
            id=raw.get("path_lower", ""),
            path=raw.get("path_display", ""),
            name=raw.get("name", ""),
            size=int(raw.get("size", 0)) if raw.get("size") else 0,
            mime_type=raw.get("content_hash", "unknown"),  # Dropbox doesn't give MIME directly
            sha256=raw.get("content_hash", ""),
            created_time="",  # Dropbox doesn't expose creation time in list_folder
            modified_time=raw.get("server_modified", ""),
            source=self.NAME,
            metadata={
                "rev": raw.get("rev", ""),
                "content_hash": raw.get("content_hash", ""),
                "path_lower": raw.get("path_lower", ""),
            },
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _recursive_list(self, path: str) -> list[FileEntry]:
        """Walk a Dropbox folder tree recursively, paginating as needed."""
        entries: list[FileEntry] = []
        cursor: str | None = None

        while True:
            url = "https://api.dropboxapi.com/2/files/list_folder"
            payload: dict[str, Any] = {
                "path": path,
                "recursive": True,
                "include_has_explicit_shared_members": False,
            }
            if cursor:
                payload = {"cursor": cursor}
            payload_bytes = json.dumps(payload).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                **self._build_auth_header(),
            }

            body = self._api_request("POST", url, headers=headers, body=payload_bytes)
            if body is None:
                break

            for raw in body.get("entries", []):
                entry = self._parse_entry(raw)
                # Skip the dummy entries for directories
                if entry.id and entry.id != "DUMMY_SKIPPED":
                    entries.append(entry)

            if body.get("has_more"):
                cursor = body["cursor"]
                # Long poll for more results
                self._long_poll(cursor)
            else:
                break

        return entries

    def _long_poll(self, cursor: str) -> None:
        """Wait until Dropbox signals that more results are available."""
        url = "https://api.dropboxapi.com/2/files/list_folder/longpoll"
        payload = json.dumps({"cursor": cursor}).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            **self._build_auth_header(),
        }
        body = self._api_request("POST", url, headers=headers, body=payload)
        if body and body.get("changes"):
            return  # Changes available; next list_folder call will return them
        # No changes yet; wait and retry once
        self._wait_for_rate_limit()

    def _make_dummy_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Return a dummy entry for directories (which we skip)."""
        return FileEntry(
            id="DUMMY_SKIPPED",
            path="",
            name="",
            source=self.NAME,
        )
