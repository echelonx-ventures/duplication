"""
Local filesystem scanner for the Duplicate File Finder platform.

Recursively walks user-specified directories, collects file metadata,
and computes SHA-256 content hashes.  Uses only Python standard-library
modules.
"""

import hashlib
import logging
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from backend.engine.models import FileEntry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Directories to skip during recursive scanning.
_EXCLUDE_DIRS: tuple = (
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".DS_Store",
)

#: Files to skip during scanning.
_EXCLUDE_FILES: tuple = (
    ".DS_Store",
    "Thumbs.db",
    ".gitignore",
)

#: Chunk size for hashing (8 MB), read from config or use default.
_DEFAULT_CHUNK_SIZE: int = 8 * 1024 * 1024


# ---------------------------------------------------------------------------
# LocalScanner
# ---------------------------------------------------------------------------

class LocalScanner:
    """Recursively scans local filesystem paths for files and computes hashes.

    Usage::

        scanner = LocalScanner(["/Users/alice/photos", "/mnt/data"])
        entries = scanner.scan()
        for entry in entries:
            print(entry.name, entry.sha256, entry.size)

    Attributes:
        base_paths: Top-level directories to scan.
        exclude_dirs: Directories to skip (added to the defaults).
        exclude_files: Filenames to skip (added to the defaults).
        chunk_size: Bytes to read per chunk when hashing.
    """

    def __init__(
        self,
        base_paths: Optional[List[str]] = None,
        exclude_dirs: Optional[List[str]] = None,
        exclude_files: Optional[List[str]] = None,
        chunk_size: Optional[int] = None,
    ) -> None:
        """Initialise the scanner.

        Args:
            base_paths: Absolute or relative paths to scan recursively.
            exclude_dirs: Additional directory names to skip (merged with
                the built-in defaults).
            exclude_files: Additional filenames to skip (merged with the
                built-in defaults).
            chunk_size: Bytes to read per chunk when hashing.  Defaults to
                8 MB.
        """
        self.base_paths: List[Path] = [Path(p).resolve() for p in (base_paths or [])]
        self.exclude_dirs: tuple = _EXCLUDE_DIRS + tuple(exclude_dirs or [])
        self.exclude_files: tuple = _EXCLUDE_FILES + tuple(exclude_files or [])
        self.chunk_size: int = chunk_size or _DEFAULT_CHUNK_SIZE

        # Validate base paths
        for path in self.base_paths:
            if not path.is_dir():
                logger.warning(
                    "Base path '%s' is not an accessible directory — skipping.",
                    path,
                )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scan(self) -> List[FileEntry]:
        """Recursively walk *base_paths* and return file entries.

        For every regular file discovered the method:
        1. Collects metadata (size, times) via ``_get_metadata``.
        2. Computes a SHA-256 hash via ``hash_file``.
        3. Appends a :class:`FileEntry` to the results.

        Hidden files (names starting with ``.``) and entries in
        ``exclude_dirs`` / ``exclude_files`` are skipped.  Symbolic links
        are skipped to prevent infinite traversal.

        Returns:
            A list of :class:`FileEntry` objects for every scannable file.
        """
        entries: List[FileEntry] = []
        valid_paths = [p for p in self.base_paths if p.is_dir()]

        for base in valid_paths:
            entries.extend(self._walk_directory(base))
            logger.info(
                "Scanned %s: collected %d entries so far.", base, len(entries)
            )

        return entries

    def hash_file(self, path: str) -> str:
        """Compute the SHA-256 hex digest of a file.

        Reads the file in chunks to handle large files efficiently.

        Args:
            path: Absolute or relative path to the file.

        Returns:
            Lowercase hex string of the SHA-256 digest.

        Raises:
            OSError: If the file cannot be read (permission denied, etc.).
        """
        hasher = hashlib.sha256()
        filepath = Path(path)

        with open(filepath, "rb") as f:
            while True:
                chunk = f.read(self.chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)

        return hasher.hexdigest()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _walk_directory(self, base: Path) -> List[FileEntry]:
        """Walk a single base directory recursively.

        Args:
            base: Top-level directory to walk.

        Returns:
            List of :class:`FileEntry` objects found under *base*.
        """
        entries: List[FileEntry] = []

        try:
            for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
                current = Path(dirpath)

                # --- Prune excluded sub-directories in-place ---
                dirnames[:] = [
                    d
                    for d in dirnames
                    if d not in self.exclude_dirs and not self._is_hidden(d)
                ]

                for filename in filenames:
                    # Skip excluded / hidden files
                    if filename in self.exclude_files or self._is_hidden(filename):
                        continue

                    file_path = current / filename

                    # Skip symbolic links (prevents cycles and duplicate hashes)
                    if file_path.is_symlink():
                        logger.debug("Skipping symlink: %s", file_path)
                        continue

                    entry = self._build_entry(file_path)
                    if entry is not None:
                        entries.append(entry)

        except PermissionError as exc:
            logger.warning("Permission denied while walking %s: %s", base, exc)
        except OSError as exc:
            logger.warning("OS error while walking %s: %s", base, exc)

        return entries

    def _build_entry(self, file_path: Path) -> Optional[FileEntry]:
        """Create a :class:`FileEntry` for *file_path*, or *None* on error.

        Args:
            file_path: Path to the file.

        Returns:
            A populated :class:`FileEntry`, or *None* if metadata/hashing
            failed.
        """
        try:
            metadata = self._get_metadata(file_path)
        except PermissionError as exc:
            logger.warning("Permission denied reading metadata for %s: %s", file_path, exc)
            return None
        except OSError as exc:
            logger.warning("Error reading metadata for %s: %s", file_path, exc)
            return None

        try:
            sha256 = self.hash_file(str(file_path))
        except PermissionError as exc:
            logger.warning("Permission denied hashing %s: %s", file_path, exc)
            return None
        except OSError as exc:
            logger.warning("Error hashing %s: %s", file_path, exc)
            return None

        mtime = metadata.get("modified_time", "")
        ctime = metadata.get("created_time", "")

        return FileEntry(
            path=str(file_path),
            name=file_path.name,
            size=metadata["size"],
            mime_type="",  # populated elsewhere if needed
            sha256=sha256,
            modified_time=mtime,
            created_time=ctime,
            source="local",
            metadata={
                "parent_folder": str(file_path.parent),
            },
            is_selected_for_delete=False,
        )

    @staticmethod
    def _get_metadata(file_path: Path) -> Dict[str, any]:
        """Return filesystem metadata for a file via ``os.stat``.

        Args:
            file_path: Path to the file.

        Returns:
            Dict with keys: ``size`` (int, bytes), ``modified_time`` (ISO-8601
            str), ``created_time`` (ISO-8601 str), ``mode`` (int).
        """
        st = file_path.stat()

        mtime = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
        # st_ctime is creation time on Windows, metadata-change time on Unix
        ctime = datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat()

        return {
            "size": st.st_size,
            "modified_time": mtime,
            "created_time": ctime,
            "mode": st.st_mode,
        }

    @staticmethod
    def _is_hidden(name: str) -> bool:
        """Return True if *name* denotes a hidden file/directory.

        A name is hidden if it starts with a dot (``.``), with the
        exception of common entries that are handled via ``exclude_dirs``.

        Args:
            name: Basename of a file or directory.

        Returns:
            True if the entry should be treated as hidden.
        """
        return name.startswith(".")
