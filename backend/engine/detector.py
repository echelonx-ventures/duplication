"""Duplicate detection engine for the duplicate file finder platform.

This module provides the `DuplicateDetector` class and supporting data classes
used to identify duplicate and near-duplicate files across multiple sources
(local and cloud).

Algorithm overview
------------------
1. Group files by size – files with a unique size cannot be duplicates.
2. For size-groups with 2+ files, compute / use SHA-256 hash.
3. Re-group by hash to find true content duplicates.
4. Sort each group by `modified_time` (newest first); the first entry is the
   "original" to keep.
5. Calculate `wasted_space` (sum of all sizes minus the original).
6. Also detect "near-duplicates": same name (case-insensitive) but different hash.
7. Cross-source detection works transparently because source is stored per entry
   and grouping does not filter on it.

Only the Python standard library is used.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FileEntry:
    """Represents a single file discovered by the scanner."""

    id: str
    path: str
    name: str
    size: int
    mime_type: str
    sha256: str
    created_time: str  # ISO-8601 timestamp
    modified_time: str  # ISO-8601 timestamp
    source: str  # "local", "google_drive", "dropbox", "onedrive"
    metadata: dict = field(default_factory=dict)
    is_selected_for_delete: bool = False

    @property
    def extension(self) -> str:
        """File extension with leading dot, or empty string."""
        dot_idx = self.name.rfind(".")
        return self.name[dot_idx:] if dot_idx != -1 else ""

    @property
    def stem(self) -> str:
        """File name without the extension."""
        dot_idx = self.name.rfind(".")
        return self.name[:dot_idx] if dot_idx != -1 else self.name


@dataclass
class DuplicateGroup:
    """A group of files that are duplicates (or near-duplicates) of each other."""

    group_id: str
    file_entries: List[FileEntry]
    wasted_space: int = 0
    group_type: str = "content"  # "content" or "name"

    @property
    def total_files(self) -> int:
        return len(self.file_entries)

    @property
    def original(self) -> Optional[FileEntry]:
        """The file entry marked as the original (newest, kept by default)."""
        return self.file_entries[0] if self.file_entries else None

    @property
    def duplicates(self) -> List[FileEntry]:
        """All entries except the original."""
        return self.file_entries[1:] if len(self.file_entries) > 1 else []

    @property
    def selected_for_delete(self) -> List[FileEntry]:
        """Entries explicitly marked for deletion."""
        return [f for f in self.file_entries if f.is_selected_for_delete]

    @property
    def sources(self) -> List[str]:
        """Unique sources represented in this group."""
        return list({f.source for f in self.file_entries})

    @property
    def is_cross_source(self) -> bool:
        """True if duplicates span more than one source."""
        return len(self.sources) > 1


# ---------------------------------------------------------------------------
# Detection engine
# ---------------------------------------------------------------------------

class DuplicateDetector:
    """Detect duplicate and near-duplicate files across multiple sources.

    Usage
    -----
    >>> detector = DuplicateDetector()
    >>> groups = detector.find_duplicates(file_entries)
    >>> for group in groups:
    ...     print(f"Group {group.group_id}: {group.total_files} files, "
    ...           f"{group.wasted_space} bytes wasted")

    The algorithm uses a two-phase approach:
    1. Fast pre-filter by file size.
    2. Content verification via SHA-256 hash.
    3. Near-duplicate detection by filename similarity.
    """

    def __init__(self) -> None:
        """Initialize the detector. No special setup required."""
        pass

    def find_duplicates(
        self, file_entries: List[FileEntry]
    ) -> List[DuplicateGroup]:
        """Find duplicate and near-duplicate groups among the given files.

        Parameters
        ----------
        file_entries : list[FileEntry]
            All files discovered by the scanner.

        Returns
        -------
        list[DuplicateGroup]
            Groups of duplicate or near-duplicate files. Content-duplicate
            groups come first, followed by near-duplicate groups. Each group
            is sorted by ``modified_time`` descending (newest first).
        """
        if not file_entries:
            return []

        content_groups = self._find_content_duplicates(file_entries)
        name_groups = self._find_name_duplicates(file_entries, content_groups)

        # Mark the "original" (newest) in each group so UI can show it
        for group in content_groups + name_groups:
            self._mark_original(group)

        # Calculate wasted space
        for group in content_groups + name_groups:
            group.wasted_space = self._calculate_wasted_space(group)

        logger.info(
            "Detection complete: %d content groups, %d near-duplicate groups",
            len(content_groups),
            len(name_groups),
        )
        return content_groups + name_groups

    # ------------------------------------------------------------------
    # Content duplicates (same hash)
    # ------------------------------------------------------------------

    def _find_content_duplicates(
        self, file_entries: List[FileEntry]
    ) -> List[DuplicateGroup]:
        """Group files that share identical content (same SHA-256 hash)."""
        # Phase 1: pre-filter by size – files with a unique size cannot be
        # duplicates. This avoids hashing files we know are unique.
        size_map = self._group_by_size(file_entries)

        # Phase 2: for size groups with 2+ files, group by hash
        candidates = [
            entries for entries in size_map.values() if len(entries) >= 2
        ]

        content_groups: List[DuplicateGroup] = []
        seen_hashes: set[str] = set()

        for candidate_group in candidates:
            hash_map: Dict[str, List[FileEntry]] = {}
            for entry in candidate_group:
                h = entry.sha256
                if not h:
                    logger.warning(
                        "File %s has no SHA-256 hash; skipping", entry.path
                    )
                    continue
                hash_map.setdefault(h, []).append(entry)

            for sha, entries in hash_map.items():
                if len(entries) < 2:
                    continue
                if sha in seen_hashes:
                    continue
                seen_hashes.add(sha)

                group = DuplicateGroup(
                    group_id=uuid.uuid4().hex[:16],
                    file_entries=sorted(
                        entries,
                        key=lambda e: e.modified_time,
                        reverse=True,
                    ),
                    group_type="content",
                )
                content_groups.append(group)

        return content_groups

    # ------------------------------------------------------------------
    # Near-duplicates (same name, different content)
    # ------------------------------------------------------------------

    def _find_name_duplicates(
        self,
        file_entries: List[FileEntry],
        content_groups: List[DuplicateGroup],
    ) -> List[DuplicateGroup]:
        """Find files with the same name but different content.

        Near-duplicates are files that share a stem (filename without
        extension) but have different SHA-256 hashes.  Files already in a
        content-duplicate group are excluded to avoid double-reporting.
        """
        # Collect IDs already in a content group
        in_content: set[str] = set()
        for group in content_groups:
            for entry in group.file_entries:
                in_content.add(entry.id)

        # Group by (stem, extension) – case-insensitive stem
        name_map: Dict[str, List[FileEntry]] = {}
        for entry in file_entries:
            if entry.id in in_content:
                continue
            key = f"{entry.stem.lower()}{entry.extension}"
            name_map.setdefault(key, []).append(entry)

        name_groups: List[DuplicateGroup] = []
        for key, entries in name_map.items():
            if len(entries) < 2:
                continue

            # Only consider it a near-duplicate if hashes differ
            hashes = {e.sha256 for e in entries if e.sha256}
            if len(hashes) < 2:
                continue

            group = DuplicateGroup(
                group_id=uuid.uuid4().hex[:16],
                file_entries=sorted(
                    entries,
                    key=lambda e: e.modified_time,
                    reverse=True,
                ),
                group_type="name",
            )
            name_groups.append(group)

        return name_groups

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _group_by_size(
        self, file_entries: List[FileEntry]
    ) -> Dict[int, List[FileEntry]]:
        """Group files by their size in bytes."""
        size_map: Dict[int, List[FileEntry]] = {}
        for entry in file_entries:
            size_map.setdefault(entry.size, []).append(entry)
        return size_map

    @staticmethod
    def _mark_original(group: DuplicateGroup) -> None:
        """Sort the group by modified_time descending and mark the newest as
        the original (the one to keep)."""
        group.file_entries.sort(
            key=lambda e: e.modified_time, reverse=True
        )
        # The first (newest) entry is the "original"
        if group.file_entries:
            group.file_entries[0].is_selected_for_delete = False
            # Mark all others as candidates
            for entry in group.file_entries[1:]:
                entry.is_selected_for_delete = True

    @staticmethod
    def _calculate_wasted_space(group: DuplicateGroup) -> int:
        """Calculate the total wasted space for this group.

        Wasted space = sum of all file sizes - size of the original (kept copy).
        """
        if not group.file_entries:
            return 0
        total = sum(e.size for e in group.file_entries)
        original_size = group.file_entries[0].size
        return total - original_size

    # ------------------------------------------------------------------
    # Cross-source utilities
    # ------------------------------------------------------------------

    @staticmethod
    def get_cross_source_groups(
        groups: List[DuplicateGroup],
    ) -> List[DuplicateGroup]:
        """Return only the groups that span multiple sources.

        This is a convenience filter for UI components that want to
        highlight cross-platform duplicates.
        """
        return [g for g in groups if g.is_cross_source]

    @staticmethod
    def get_group_summary(group: DuplicateGroup) -> dict:
        """Return a summary dict suitable for API responses."""
        return {
            "group_id": group.group_id,
            "group_type": group.group_type,
            "total_files": group.total_files,
            "wasted_space": group.wasted_space,
            "original": group.original.path if group.original else None,
            "duplicate_count": len(group.duplicates),
            "sources": group.sources,
            "is_cross_source": group.is_cross_source,
            "selected_for_delete": [
                e.id for e in group.selected_for_delete
            ],
        }