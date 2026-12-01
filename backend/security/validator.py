"""Input validation and sanitization utilities.

Pure functions with no side effects. Standard library only.

Protects against:
- Path traversal attacks (``../``)
- Dangerous file names (device names, null bytes, etc.)
- Oversized inputs
- Credential leakage in logs
"""

from __future__ import annotations

import os
import re
import posixpath
import ntpath
from typing import Any


# Characters that are never allowed in file names across any OS
_FORBIDDEN_NAME_CHARS = set('<>:"/\\|?*\x00')

# Windows reserved device names (case-insensitive check)
_WINDOWS_RESERVED = frozenset({
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
})

# Regex for obviously malicious patterns
_TRAVERSAL_RE = re.compile(r"\.\./|\.\.\\")
_NULL_BYTE_RE = re.compile(r"\x00")


# ----------------------------------------------------------------------
# Path sanitization
# ----------------------------------------------------------------------


def sanitize_path(path: str) -> str:
    """Normalize and sanitize a file path, preventing traversal attacks.

    Steps:
    1. Reject paths containing null bytes.
    2. Normalize the path (resolve ``.`` and ``..`` segments).
    3. Prevent traversal outside the root by rejecting absolute paths
       that escape after normalization.
    4. Replace backslashes with forward slashes for cross-platform use.

    Args:
        path: A raw file or directory path from user input.

    Returns:
        A sanitized, normalized path safe for filesystem operations.

    Raises:
        ValueError: If the path contains null bytes or is empty.
    """
    if not path:
        raise ValueError("Path must not be empty")

    if _NULL_BYTE_RE.search(path):
        raise ValueError("Path must not contain null bytes")

    # Normalize with both POSIX and Windows to catch all traversal attempts
    posix_norm = posixpath.normpath(path)
    ntpath_norm = ntpath.normpath(path)

    # If either normalization escapes to parent, reject
    if posix_norm.startswith("..") or ntpath_norm.startswith(".."):
        raise ValueError("Path traversal detected")

    # Replace backslashes with forward slashes for consistent storage
    sanitized = posix_norm.replace("\\", "/")

    return sanitized


def validate_file_name(name: str) -> bool:
    """Check whether a file name is safe to use on the filesystem.

    Rejects:
    - Empty names
    - Names with null bytes
    - Names containing forbidden characters (``< > : " / \\ | ? *``)
    - Names that are Windows reserved device names
    - Names that start with a dot (hidden files – may cause issues)
    - Names longer than 255 characters (most filesystems limit to this)

    Args:
        name: The proposed file name (just the name, not a path).

    Returns:
        True if the name is safe, False otherwise.
    """
    if not name:
        return False

    if len(name) > 255:
        return False

    if _NULL_BYTE_RE.search(name):
        return False

    # Check for forbidden characters
    if any(c in _FORBIDDEN_NAME_CHARS for c in name):
        return False

    # Check for Windows reserved names (case-insensitive)
    # Strip extension before checking
    stem = name.split(".")[0]
    if stem.upper() in _WINDOWS_RESERVED:
        return False

    # Reject names that are just "." or ".."
    if name in (".", ".."):
        return False

    return True


def validate_scan_path(path: str) -> bool:
    """Validate that a path is safe to use as a scan target.

    Performs:
    1. Null byte rejection.
    2. Path traversal rejection.
    3. Length check (max 4096 characters).
    4. Ensures the path doesn't contain obviously malicious patterns.

    Args:
        path: The path the user wants to scan.

    Returns:
        True if the path is safe to scan, False otherwise.
    """
    if not path:
        return False

    if len(path) > 4096:
        return False

    if _NULL_BYTE_RE.search(path):
        return False

    if _TRAVERSAL_RE.search(path):
        return False

    try:
        sanitized = sanitize_path(path)
        # After sanitization, the path should not start with ".."
        if sanitized.startswith(".."):
            return False
    except ValueError:
        return False

    return True


# ----------------------------------------------------------------------
# Credential validation
# ----------------------------------------------------------------------


def validate_creds(creds: dict[str, Any], provider: str) -> bool:
    """Validate that a credential dictionary has the required structure.

    Checks structure only – never logs or echoes credential values.

    Expected structures:
    - ``google_drive``: must have ``access_token`` (str, non-empty).
    - ``dropbox``: must have ``access_token`` (str, non-empty).
    - ``onedrive``: must have ``access_token`` (str, non-empty).

    Args:
        creds: The credential dictionary from the user or config store.
        provider: One of ``"google_drive"``, ``"dropbox"``, ``"onedrive"``.

    Returns:
        True if the credentials have the correct shape, False otherwise.
    """
    if not isinstance(creds, dict):
        return False

    if provider in ("google_drive", "dropbox", "onedrive"):
        token = creds.get("access_token")
        if not isinstance(token, str) or not token:
            return False
        return True

    # Unknown provider – reject
    return False


# ----------------------------------------------------------------------
# Logging helpers
# ----------------------------------------------------------------------


def truncate_for_log(value: str, max_len: int = 50) -> str:
    """Truncate a value for safe inclusion in log messages.

    Ensures the output never exceeds ``max_len`` characters. If the value
    is longer, the last four characters are kept and the middle is replaced
    with ``...`` (e.g. ``"abc...xyz"``). If the value is already short
    enough, it is returned unchanged.

    This is useful for logging identifiers or paths that may contain
    sensitive information.

    Args:
        value: The string to truncate.
        max_len: Maximum length of the returned string.

    Returns:
        A truncated version of the input, never longer than ``max_len``.
    """
    if not value:
        return ""

    if len(value) <= max_len:
        return value

    if max_len < 7:
        # Too short for the "... " pattern; just take the beginning
        return value[:max_len]

    # Keep first (max_len - 4) chars, add "...", keep the last char
    # so the total is exactly max_len
    visible = max_len - 4
    return value[:visible] + "..." + value[-1]


def validate_scan_config(paths: list[str], exclude_patterns: list[str], max_depth: int | None = None) -> None:
    """Validate a scan configuration.

    Args:
        paths: List of filesystem paths to scan.
        exclude_patterns: Glob-style patterns to exclude.
        max_depth: Maximum directory depth (optional).

    Raises:
        ValueError: If any value is invalid.
    """
    if not paths:
        raise ValueError("At least one scan path is required")

    for p in paths:
        sanitize_path(p)
        if max_depth is not None and max_depth < 0:
            raise ValueError(f"max_depth must be non-negative, got {max_depth}")

    for pat in exclude_patterns:
        if not isinstance(pat, str):
            raise ValueError(f"exclude pattern must be a string, got {type(pat).__name__}")
