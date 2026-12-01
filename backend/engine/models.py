"""
Data models for the Duplicate File Finder engine.

All models use plain Python dataclasses — no external ORMs.
Each model provides a ``to_dict()`` method for JSON serialisation.
IDs are generated with ``uuid.uuid4()`` and timestamps with ``datetime.utcnow()``.
"""

import uuid
import datetime
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

# Use timezone-aware UTC for Python 3.11+
try:
    from datetime import UTC
except ImportError:
    UTC = datetime.timezone.utc


# ---------------------------------------------------------------------------
# FileEntry
# ---------------------------------------------------------------------------

@dataclass
class FileEntry:
    """Represents a single file discovered during scanning.

    Attributes:
        id: Unique identifier (UUID4).
        path: Absolute filesystem path to the file.
        name: Basename of the file.
        size: File size in bytes.
        mime_type: MIME type string (e.g. "image/png"). Empty if unknown.
        sha256: SHA-256 digest of the file contents (hex string). Empty until hashed.
        created_time: File creation time as ISO-8601 string (UTC).
        modified_time: File last-modified time as ISO-8601 string (UTC).
        source: Origin of the file ("local" | "google_drive" | "dropbox" | "onedrive").
        metadata: Arbitrary extra information (e.g. cloud parent_folder).
        is_selected_for_delete: Whether the user has marked this file for deletion.
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    path: str = ""
    name: str = ""
    size: int = 0
    mime_type: str = ""
    sha256: str = ""
    created_time: str = ""
    modified_time: str = ""
    source: str = "local"
    metadata: Dict[str, Any] = field(default_factory=dict)
    is_selected_for_delete: bool = False

    def __post_init__(self) -> None:
        """Ensure timestamps default to now if not set."""
        if not self.created_time:
            self.created_time = datetime.datetime.now(UTC).isoformat().replace("+00:00", "Z")
        if not self.modified_time:
            self.modified_time = datetime.datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serialisable dictionary representation.

        Returns:
            Dict with all fields, including nested ``metadata``.
        """
        return {
            "id": self.id,
            "path": self.path,
            "name": self.name,
            "size": self.size,
            "mime_type": self.mime_type,
            "sha256": self.sha256,
            "created_time": self.created_time,
            "modified_time": self.modified_time,
            "source": self.source,
            "metadata": dict(self.metadata),
            "is_selected_for_delete": self.is_selected_for_delete,
        }


# ---------------------------------------------------------------------------
# DuplicateGroup
# ---------------------------------------------------------------------------

@dataclass
class DuplicateGroup:
    """A group of files that are duplicates of one another (same SHA-256 hash).

    Attributes:
        group_id: Unique identifier for this group (UUID4).
        file_entries: List of FileEntry objects in this group.
        wasted_space: Bytes that could be freed by keeping only one copy.
                      Computed as the sum of all sizes minus the size of the
                      file the user would keep (default: first entry).
        source: Comma-separated list of distinct sources represented in the group.
    """

    group_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    file_entries: List[FileEntry] = field(default_factory=list)
    wasted_space: int = 0
    source: str = ""

    def add_entry(self, entry: FileEntry) -> None:
        """Add a file entry to this group and recalculate metrics."""
        self.file_entries.append(entry)
        self._recalculate()

    def remove_entry(self, entry_id: str) -> Optional[FileEntry]:
        """Remove a file entry by ID and recalculate metrics.

        Returns:
            The removed FileEntry, or None if not found.
        """
        for i, entry in enumerate(self.file_entries):
            if entry.id == entry_id:
                removed = self.file_entries.pop(i)
                self._recalculate()
                return removed
        return None

    def _recalculate(self) -> None:
        """Recalculate wasted_space and source from current entries."""
        if not self.file_entries:
            self.wasted_space = 0
            self.source = ""
            return

        sources = sorted({e.source for e in self.file_entries})
        self.source = ", ".join(sources)

        # Wasted space = total size of all copies beyond the first (kept) one
        total_size = sum(e.size for e in self.file_entries)
        keep_size = self.file_entries[0].size  # first entry is the "original"
        self.wasted_space = max(0, total_size - keep_size)

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serialisable dictionary representation.

        Returns:
            Dict with group metadata and the list of file entries.
        """
        return {
            "group_id": self.group_id,
            "file_count": len(self.file_entries),
            "file_entries": [e.to_dict() for e in self.file_entries],
            "wasted_space": self.wasted_space,
            "wasted_space_human": self._human_readable_size(self.wasted_space),
            "source": self.source,
        }

    @staticmethod
    def _human_readable_size(size_bytes: int) -> str:
        """Convert bytes to a human-readable string (e.g. '1.5 GB').

        Args:
            size_bytes: Size in bytes.

        Returns:
            A human-readable size string.
        """
        if size_bytes == 0:
            return "0 B"
        units = [("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)]
        for unit_name, unit_size in units:
            if size_bytes >= unit_size:
                value = size_bytes / unit_size
                return f"{value:.2f} {unit_name}"
        return f"{size_bytes} B"


# ---------------------------------------------------------------------------
# ScanResult
# ---------------------------------------------------------------------------

@dataclass
class ScanResult:
    """Result of a complete (or partial) scan operation.

    Attributes:
        scan_id: Unique identifier for this scan (UUID4).
        created_at: ISO-8601 timestamp when the scan was initiated.
        total_files: Number of files discovered across all sources.
        total_size: Aggregate size of all discovered files (bytes).
        duplicate_groups: List of DuplicateGroup objects.
        sources_scanned: List of source identifiers that were scanned.
        status: Current status ("pending" | "running" | "complete" | "error").
        error_message: Error description if status is "error".
    """

    scan_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=lambda: datetime.datetime.utcnow().isoformat() + "Z")
    total_files: int = 0
    total_size: int = 0
    duplicate_groups: List[DuplicateGroup] = field(default_factory=list)
    sources_scanned: List[str] = field(default_factory=list)
    status: str = "pending"
    error_message: str = ""

    VALID_STATUSES = {"pending", "running", "complete", "error"}

    def set_status(self, new_status: str, error_message: Optional[str] = None) -> None:
        """Change the scan status, validating against allowed values.

        Args:
            new_status: One of the valid status strings.
            error_message: Optional error message (used when status is "error").

        Raises:
            ValueError: If *new_status* is not a recognised status.
        """
        if new_status not in self.VALID_STATUSES:
            raise ValueError(
                f"Invalid scan status '{new_status}'. "
                f"Must be one of: {', '.join(sorted(self.VALID_STATUSES))}"
            )
        self.status = new_status
        self.error_message = error_message or ""

    def add_duplicate_group(self, group: DuplicateGroup) -> None:
        """Add a duplicate group to this scan result."""
        self.duplicate_groups.append(group)

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON-serialisable dictionary representation.

        Returns:
            Dict with all scan result fields, including nested groups.
        """
        return {
            "scan_id": self.scan_id,
            "created_at": self.created_at,
            "total_files": self.total_files,
            "total_size": self.total_size,
            "total_size_human": DuplicateGroup._human_readable_size(self.total_size),
            "duplicate_groups": [g.to_dict() for g in self.duplicate_groups],
            "duplicate_group_count": len(self.duplicate_groups),
            "sources_scanned": list(self.sources_scanned),
            "status": self.status,
            "error_message": self.error_message,
        }
