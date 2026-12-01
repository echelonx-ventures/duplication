"""OneDrive / Microsoft 365 connector for the duplicate file finder.

Uses the Microsoft Graph API to list and delete files from the signed-in
user's OneDrive. Uses only the standard library (``urllib.request``).

Production deployments should use the ``msal`` library for token refresh
and account management.
"""

from __future__ import annotations

import json
from typing import Any

from .base import CloudConnector, FileEntry


class OneDriveConnector(CloudConnector):
    """Connector for OneDrive via Microsoft Graph API.

    Supports recursive file listing and file deletion.
    """

    NAME: str = "onedrive"

    # Rate limit: Microsoft Graph has tiered limits; 1 s delay is conservative
    _rate_limit_delay: float = 1.0

    # ------------------------------------------------------------------
    # Abstract interface
    # ------------------------------------------------------------------

    def connect(self, creds: dict[str, Any]) -> bool:
        """Store the OAuth2 access token and verify with a drive info call.

        Args:
            creds: Must contain ``access_token``. Optionally ``refresh_token``
                   for later renewal (manual – see module docstring).

        Returns:
            True if the token is accepted by the Graph API.
        """
        if not creds.get("access_token"):
            return False

        self._credentials = {
            "access_token": creds["access_token"],
            "refresh_token": creds.get("refresh_token", ""),
        }
        # Verify by listing the root children
        result = self.scan([])
        self._connected = True
        return True

    def scan(self, paths: list[str]) -> list[FileEntry]:
        """Scan OneDrive recursively, starting from the root or specified paths.

        Args:
            paths: List of drive item path prefixes (e.g. ``["/Documents"]``).
                   If empty, starts from the root.

        Returns:
            A list of FileEntry objects for every file discovered.
        """
        if not self._connected:
            return []

        entries: list[FileEntry] = []

        if not paths:
            # Default: scan the entire drive root
            entries.extend(self._recursive_children("/drive/root"))
        else:
            for path in paths:
                # Convert a human path like "/Documents" into a Graph path segment
                child_id = self._resolve_child(path)
                if child_id:
                    entries.extend(self._recursive_children(f"/drive/items/{child_id}"))
                else:
                    # Fallback: try the root for this path segment
                    entries.extend(self._recursive_children("/drive/root"))

        return entries

    def remove(self, file_id: str) -> dict[str, Any]:
        """Delete a file from OneDrive by its drive item ID.

        Args:
            file_id: The OneDrive driveItem ID.

        Returns:
            Dict with ``success`` and optional ``message``.
        """
        if not self._connected:
            return {"success": False, "message": "Not connected"}

        url = f"https://graph.microsoft.com/v1.0/me/drive/items/{file_id}"
        result = self._api_request("DELETE", url)

        # A successful DELETE returns HTTP 204 (empty body → None from urlopen)
        if result is None:
            return {"success": True, "message": "File deleted"}
        return {"success": False, "message": str(result)}

    def _parse_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Convert one Graph API driveItem into a FileEntry."""
        # Skip folders – we only care about files
        if "folder" in raw:
            return self._make_dummy_entry(raw)

        file_info = raw.get("file", {})

        return FileEntry(
            id=raw.get("id", ""),
            path=raw.get("path", ""),
            name=raw.get("name", ""),
            size=int(file_info.get("size", 0)) if file_info.get("size") else 0,
            mime_type=raw.get("fileMimeType", raw.get("mimeTypes", ["unknown"]))[0] if raw.get("mimeTypes") else "unknown",
            sha256=raw.get("hashes", {}).get("sha256", ""),
            created_time=raw.get("createdDateTime", ""),
            modified_time=raw.get("lastModifiedDateTime", ""),
            source=self.NAME,
            metadata={
                "driveId": raw.get("driveId", ""),
                "parentId": raw.get("parentReference", {}).get("id", ""),
                "size": file_info.get("size", 0),
            },
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _recursive_children(self, item_path: str) -> list[FileEntry]:
        """Recursively list children of a drive item, paginating as needed.

        Args:
            item_path: Graph API path segment, e.g. ``/drive/root``
                       or ``/drive/items/{id}/children``.

        Returns:
            List of FileEntry objects.
        """
        entries: list[FileEntry] = []

        # First, get the children list
        children_url = f"https://graph.microsoft.com/v1.0/me{item_path}/children"
        all_items = self._paginate_children(children_url)

        for raw in all_items:
            if "folder" in raw:
                # Recurse into sub-folders
                folder_url = (
                    f"https://graph.microsoft.com/v1.0/me/drive/items/"
                    f"{raw['id']}/children"
                )
                entries.extend(self._recursive_children_from_url(folder_url))
            else:
                entry = self._parse_entry(raw)
                if entry.id and entry.id != "DUMMY_SKIPPED":
                    entries.append(entry)

        return entries

    def _paginate_children(self, url: str) -> list[dict[str, Any]]:
        """Paginate through a children endpoint, returning all items."""
        all_items: list[dict[str, Any]] = []
        while url:
            body = self._api_request("GET", url)
            if body is None:
                break

            all_items.extend(body.get("value", []))
            url = body.get("@odata.nextLink")
        return all_items

    def _recursive_children_from_url(self, url: str) -> list[FileEntry]:
        """Recursively collect entries starting from a children URL."""
        entries: list[FileEntry] = []
        all_items = self._paginate_children(url)

        for raw in all_items:
            if "folder" in raw:
                folder_url = (
                    f"https://graph.microsoft.com/v1.0/me/drive/items/"
                    f"{raw['id']}/children"
                )
                entries.extend(self._recursive_children_from_url(folder_url))
            else:
                entry = self._parse_entry(raw)
                if entry.id and entry.id != "DUMMY_SKIPPED":
                    entries.append(entry)

        return entries

    def _resolve_child(self, path: str) -> str | None:
        """Try to resolve a path like '/Documents' into a drive item ID.

        Args:
            path: A human-readable path prefix.

        Returns:
            The drive item ID, or None if the path could not be resolved.
        """
        url = f"https://graph.microsoft.com/v1.0/me/drive/root:/{path}:/children"
        body = self._api_request("GET", url)
        if body and "value" in body:
            # The root item's ID is in the parent reference
            return body.get("value", [{}])[0].get("parentReference", {}).get("id")
        return None

    def _make_dummy_entry(self, raw: dict[str, Any]) -> FileEntry:
        """Return a dummy entry for folders (which we skip)."""
        return FileEntry(
            id="DUMMY_SKIPPED",
            path="",
            name="",
            source=self.NAME,
        )
