"""Safe duplicate file removal engine.

This module provides the ``DuplicateRemover`` class which handles deleting
duplicate files with multiple safety checks:

* Never delete the "original" (first/newest file) unless explicitly requested.
* Verify file existence before attempting deletion.
* Check write permissions on the directory.
* Never delete directories – only files.
* Log every deletion with path, size, and timestamp.
* Handle permission and other errors gracefully without crashing.
* Support both local and cloud sources (cloud is a placeholder).

Only the Python standard library is used.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import List, Dict, Optional, Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Cloud Provider Interface
# ---------------------------------------------------------------------------

class CloudProvider:
    """Base class for cloud storage providers."""

    def delete_file(self, path: str) -> bool:
        """Delete a file from the cloud provider.

        Args:
            path: The file path or ID to delete.

        Returns:
            True if deletion succeeded, False otherwise.
        """
        raise NotImplementedError


# ---------------------------------------------------------------------------
# DuplicateRemover
# ---------------------------------------------------------------------------

class DuplicateRemover:
    """Safely remove duplicate files, with logging and cloud support.

    Usage
    -----
    >>> remover = DuplicateRemover()
    >>> result = remover.remove_file(entry)
    >>> # or remove an entire group
    >>> results = remover.remove_group(group)
    """

    # Sources supported by this engine
    LOCAL_SOURCE = "local"
    CLOUD_SOURCES = {"google_drive", "dropbox", "onedrive"}

    # System paths that should never be deleted (exact matches or immediate children)
    # These are the root-level system directories, not their entire subtrees
    UNSAFE_PATHS = (
        "/",
        "/etc",
        "/usr",
        "/bin",
        "/sbin",
        "/var",      # Only the root /var, not /var/folders (macOS temp)
        "/proc",
        "/sys",
        "/dev",
        "/lib",
        "/lib64",
    )

    # Specific unsafe subdirectories that should be blocked
    UNSAFE_SUBDIRS = (
        "/var/log",
        "/var/lib",
        "/var/run",
        "/var/spool",
    )

    def __init__(self) -> None:
        """Initialize the remover. No special setup required."""
        self._deletion_log: List[dict] = []
        self._cloud_providers: Dict[str, CloudProvider] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def register_cloud_provider(self, name: str, provider: CloudProvider) -> None:
        """Register a cloud provider for file deletion.

        Args:
            name: Provider name (e.g., "google_drive", "dropbox", "onedrive").
            provider: An instance of a CloudProvider subclass.
        """
        self._cloud_providers[name] = provider

    def remove_file(self, entry) -> dict:
        """Remove a single file and return the result.

        Parameters
        ----------
        entry : FileEntry
            The file entry to remove.

        Returns
        -------
        dict
            ``{"success": bool, "message": str, "path": str}``
        """
        self._log_attempt(entry, "single_remove")

        if not self._is_safe_to_delete(entry):
            return {"success": False, "message": "Unsafe path", "path": entry.path}

        if entry.source == self.LOCAL_SOURCE:
            return self._remove_local(entry.path)
        elif entry.source in self.CLOUD_SOURCES:
            return self._remove_cloud(entry)
        else:
            result = {
                "success": False,
                "message": f"Unknown source '{entry.source}'",
                "path": entry.path,
            }
            logger.warning("Unknown source %s for %s", entry.source, entry.path)
            return result

    def remove_group(
        self, group, keep_first: bool = True, keep_selected: bool = False
    ) -> List[dict]:
        """Remove all duplicates in a group, optionally keeping the first.

        Parameters
        ----------
        group : DuplicateGroup
            The group of duplicates.
        keep_first : bool
            If ``True`` (default), the first entry (original) is preserved.
        keep_selected : bool
            If ``True``, keeps files that are NOT marked for deletion.
            If ``False`` (default), removes files marked for deletion.

        Returns
        -------
        list[dict]
            One result dict per file in the group (including kept files),
            in the same order as group.file_entries.
        """
        if not group.file_entries:
            logger.info("Empty group – nothing to remove")
            return []

        if keep_selected:
            # Keep files that are NOT selected for delete
            # In this mode, user explicitly chose which files to delete,
            # so we allow deleting the original if selected
            remove_ids = {e.id for e in group.file_entries if e.is_selected_for_delete}
        else:
            # Standard mode: remove all except first (if keep_first)
            if keep_first:
                remove_ids = {e.id for e in group.file_entries[1:]}
            else:
                remove_ids = {e.id for e in group.file_entries}

        results: List[dict] = []

        # Process in original order to match test expectations
        for entry in group.file_entries:
            if entry.id in remove_ids:
                self._log_attempt(entry, "group_remove")
                result = self.remove_file(entry)
                # Include size in result for space_freed calculation
                if result.get("success"):
                    result["size"] = entry.size
                results.append(result)
            else:
                # Kept file
                results.append({
                    "success": False,
                    "message": "kept",
                    "path": entry.path,
                })

        success_count = sum(1 for r in results if r.get("success"))
        logger.info(
            "Group %s: removed %d/%d files",
            group.group_id,
            success_count,
            len(remove_ids),
        )
        return results

    def remove_selected(self, group) -> List[dict]:
        """Remove only files marked with ``is_selected_for_delete=True``.

        Parameters
        ----------
        group : DuplicateGroup
            The group of duplicates.

        Returns
        -------
        list[dict]
            One result dict per file in the group (including kept files),
            in the same order as group.file_entries.
        """
        if not group.file_entries:
            logger.info("Empty group – nothing to remove")
            return []

        selected_ids = {e.id for e in group.file_entries if e.is_selected_for_delete}

        if not selected_ids:
            logger.info("No files selected for deletion in group %s", group.group_id)
            # Return "kept" results for all files
            return [
                {"success": False, "message": "not selected", "path": e.path}
                for e in group.file_entries
            ]

        results: List[dict] = []

        # Process in original order to match test expectations
        for entry in group.file_entries:
            if entry.id in selected_ids:
                self._log_attempt(entry, "selected_remove")
                result = self.remove_file(entry)
                # Include size in result for space_freed calculation
                if result.get("success"):
                    result["size"] = entry.size
                results.append(result)
            else:
                results.append({
                    "success": False,
                    "message": "not selected",
                    "path": entry.path,
                })

        return results

    def preview_delete(
        self, group, keep_first: bool = True
    ) -> dict:
        """Show what *would* be deleted without actually deleting anything.

        Parameters
        ----------
        group : DuplicateGroup
            The group of duplicates.
        keep_first : bool
            If ``True``, the first entry would be kept.

        Returns
        -------
        dict
            Summary with would-be deletions, space saved, and warnings.
        """
        if not group.file_entries:
            return {
                "would_delete": [],
                "would_keep": [],
                "space_saved": 0,
                "warnings": [],
            }

        entries_to_delete = (
            group.file_entries if not keep_first else group.file_entries[1:]
        )
        entries_to_keep = (
            [group.file_entries[0]] if keep_first else []
        )

        warnings: List[str] = []
        for entry in entries_to_delete:
            if not os.path.isfile(entry.path):
                warnings.append(f"{entry.path} does not exist as a regular file")
            if entry.source == self.LOCAL_SOURCE:
                parent = os.path.dirname(entry.path)
                if not os.access(parent, os.W_OK):
                    warnings.append(
                        f"No write permission on directory: {parent}"
                    )

        would_delete = [
            {
                "id": e.id,
                "path": e.path,
                "name": e.name,
                "size": e.size,
                "source": e.source,
            }
            for e in entries_to_delete
        ]
        would_keep = [
            {
                "id": e.id,
                "path": e.path,
                "name": e.name,
                "size": e.size,
                "source": e.source,
            }
            for e in entries_to_keep
        ]

        space_saved = sum(e.size for e in entries_to_delete)

        return {
            "would_delete": would_delete,
            "would_keep": would_keep,
            "space_saved": space_saved,
            "warnings": warnings,
        }

    def delete_duplications(self, groups: List) -> dict:
        """Delete all duplicates across multiple groups.

        Parameters
        ----------
        groups : list[DuplicateGroup]
            List of duplicate groups to process.

        Returns
        -------
        dict
            Summary with deletion_log, errors, space_freed, groups_processed.
        """
        total_space_freed = 0
        all_errors = []
        groups_processed = 0

        for group in groups:
            if not group.file_entries:
                continue
            groups_processed += 1
            results = self.remove_group(group, keep_first=True)
            for result in results:
                if result.get("success"):
                    total_space_freed += result.get("size", 0)
                else:
                    all_errors.append(result.get("message", "Unknown error"))

        return {
            "deletion_log": self.get_deletion_log(),
            "errors": all_errors,
            "space_freed": total_space_freed,
            "groups_processed": groups_processed,
        }

    # ------------------------------------------------------------------
    # Safety checks
    # ------------------------------------------------------------------

    def _is_safe_to_delete(self, entry) -> bool:
        """Check if a file is safe to delete.

        Parameters
        ----------
        entry : FileEntry
            The file entry to check.

        Returns
        -------
        bool
            True if safe to delete, False otherwise.
        """
        # Cloud files need a registered provider
        if entry.source in self.CLOUD_SOURCES:
            return entry.source in self._cloud_providers

        # Local files: check against unsafe paths
        path = entry.path
        if not path:
            return False

        # Check if path is a directory
        if os.path.isdir(path):
            return False

        # Check against unsafe system paths (exact match or immediate child)
        for unsafe in self.UNSAFE_PATHS:
            if path == unsafe or path.startswith(unsafe + os.sep):
                # Allow /var/folders (macOS temp) and similar
                if unsafe == "/var" and path.startswith("/var/folders"):
                    continue
                return False

        # Check against specific unsafe subdirectories
        for unsafe in self.UNSAFE_SUBDIRS:
            if path == unsafe or path.startswith(unsafe + os.sep):
                return False

        # Check if file exists
        if not os.path.isfile(path):
            return False

        # Check write permission on parent directory
        parent = os.path.dirname(path) or "."
        if not os.access(parent, os.W_OK):
            return False

        return True

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _remove_local(self, path: str) -> dict:
        """Delete a local file using ``os.remove``.

        Performs safety checks before deletion:
        * The path must be a regular file (not a directory).
        * The file must exist.
        * The parent directory must be writable.

        Parameters
        ----------
        path : str
            Absolute path to the file.

        Returns
        -------
        dict
            ``{"success": bool, "message": str, "path": str}``
        """
        # Safety: never delete directories
        if os.path.isdir(path):
            msg = f"Refusing to delete directory: {path}"
            logger.warning(msg)
            return {"success": False, "message": msg, "path": path}

        # Verify file exists
        if not os.path.isfile(path):
            msg = f"File does not exist: {path}"
            logger.warning(msg)
            return {"success": False, "message": msg, "path": path}

        # Check write permission on parent directory
        parent = os.path.dirname(path) or "."
        if not os.access(parent, os.W_OK):
            msg = f"No write permission on directory: {parent}"
            logger.error(msg)
            return {"success": False, "message": msg, "path": path}

        try:
            file_size = os.path.getsize(path)
            os.remove(path)
            msg = f"Deleted {path} ({file_size} bytes)"
            logger.info(msg)
            self._record_deletion(path, file_size, True)
            return {"success": True, "message": msg, "path": path}
        except PermissionError as exc:
            msg = f"Permission denied deleting {path}: {exc}"
            logger.error(msg)
            self._record_deletion(path, 0, False, error=msg)
            return {"success": False, "message": msg, "path": path}
        except OSError as exc:
            msg = f"OS error deleting {path}: {exc}"
            logger.error(msg)
            self._record_deletion(path, 0, False, error=msg)
            return {"success": False, "message": msg, "path": path}

    def _remove_cloud(self, entry) -> dict:
        """Delete a file from a cloud provider.

        Parameters
        ----------
        entry : FileEntry
            The file entry describing the cloud file.

        Returns
        -------
        dict
            ``{"success": bool, "message": str, "path": str}``
        """
        provider = self._cloud_providers.get(entry.source)
        if not provider:
            msg = f"Cloud deletion not configured for source '{entry.source}'"
            logger.warning(msg)
            return {
                "success": False,
                "message": msg,
                "path": entry.path,
            }

        try:
            success = provider.delete_file(entry.path)
            if success:
                msg = f"Deleted {entry.path} from {entry.source}"
                logger.info(msg)
                self._record_deletion(entry.path, entry.size, True)
                return {"success": True, "message": msg, "path": entry.path}
            else:
                msg = f"Provider failed to delete {entry.path}"
                logger.error(msg)
                self._record_deletion(entry.path, 0, False, error=msg)
                return {"success": False, "message": msg, "path": entry.path}
        except Exception as exc:
            msg = f"Error deleting {entry.path} from {entry.source}: {exc}"
            logger.error(msg)
            self._record_deletion(entry.path, 0, False, error=msg)
            return {"success": False, "message": msg, "path": entry.path}

    def _log_attempt(self, entry, operation: str) -> None:
        """Log an attempt to delete a file (informational)."""
        logger.info(
            "Attempt %s for file: path=%s, name=%s, size=%d, source=%s",
            operation,
            entry.path,
            entry.name,
            entry.size,
            entry.source,
        )

    def _record_deletion(
        self,
        path: str,
        size: int,
        success: bool,
        error: Optional[str] = None,
    ) -> None:
        """Append a deletion record to the internal log."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "path": path,
            "size": size,
            "success": success,
        }
        if error:
            record["error"] = error
        self._deletion_log.append(record)

    # ------------------------------------------------------------------
    # Inspection
    # ------------------------------------------------------------------

    def get_deletion_log(self) -> List[dict]:
        """Return the full deletion log for auditing."""
        return list(self._deletion_log)

    def reset_log(self) -> None:
        """Clear the deletion log."""
        self._deletion_log.clear()