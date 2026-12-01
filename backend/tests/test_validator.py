"""Tests for backend/security/validator module."""
import sys
import os
import tempfile
import shutil

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from backend.security.validator import (
    sanitize_path,
    validate_file_name,
    validate_scan_path,
    validate_creds,
    truncate_for_log,
    validate_scan_config,
)


class ExceptionLookup:
    """Context manager that checks an exception was raised."""
    def __init__(self, exc_type=ValueError):
        self.exc_type = exc_type
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            raise AssertionError(f"Expected {self.exc_type.__name__} but no exception was raised")
        return issubclass(exc_type, self.exc_type)


# ---------------------------------------------------------------------------
# sanitize_path
# ---------------------------------------------------------------------------

def test_sanitize_path_simple():
    assert sanitize_path("foo/bar.txt") == "foo/bar.txt"

def test_sanitize_path_normpath_resolves_dots():
    assert sanitize_path("foo/./bar/../baz.txt") == "foo/baz.txt"

def test_sanitize_path_replaces_backslashes():
    assert sanitize_path("foo\\bar\\baz.txt") == "foo/bar/baz.txt"

def test_sanitize_path_rejects_empty():
    with ExceptionLookup(ValueError):
        sanitize_path("")

def test_sanitize_path_rejects_null_byte():
    with ExceptionLookup(ValueError):
        sanitize_path("foo\x00bar")

def test_sanitize_path_rejects_traversal():
    with ExceptionLookup(ValueError):
        sanitize_path("../../etc/passwd")
    with ExceptionLookup(ValueError):
        sanitize_path("..\\..\\windows\\system32")

def test_sanitize_path_traversal_in_middle():
    with ExceptionLookup(ValueError):
        sanitize_path("foo/../../bar")

def test_sanitize_path_deeply_nested():
    assert sanitize_path("a/b/c/d/e.txt") == "a/b/c/d/e.txt"

def test_sanitize_path_non_path_attacks_pass():
    """SQL injection and XSS are not path issues; they should pass through."""
    assert sanitize_path("'; DROP TABLE users;--") == "'; DROP TABLE users;--"
    assert sanitize_path("<script>alert('xss')</script>") == "<script>alert('xss')</script>"


# ---------------------------------------------------------------------------
# validate_file_name
# ---------------------------------------------------------------------------

def test_validate_file_name_valid():
    assert validate_file_name("report.pdf") is True
    assert validate_file_name("data.json") is True
    assert validate_file_name("notes.txt") is True

def test_validate_file_name_invalid_basic():
    assert validate_file_name("") is False
    assert validate_file_name("file\x00name") is False
    assert validate_file_name("a" * 256) is False
    assert validate_file_name("a" * 255) is True

def test_validate_file_name_forbidden_chars():
    for ch in '<>:"/\\|?*':
        assert validate_file_name(f"file{ch}name") is False, f"Should reject {ch!r}"

def test_validate_file_name_windows_reserved():
    for name in ["CON", "PRN", "AUX", "NUL", "COM1", "LPT1", "CON.txt", "con", "Con", "nul.txt"]:
        assert validate_file_name(name) is False, f"Should reject {name!r}"

def test_validate_file_name_dots():
    # Source only rejects exact "." and ".." (line 117)
    assert validate_file_name(".hidden") is True
    assert validate_file_name(".") is False
    assert validate_file_name("..") is False

def test_validate_file_name_multi_dot_ext():
    assert validate_file_name("my.report.final.pdf") is True


# ---------------------------------------------------------------------------
# validate_scan_path
# ---------------------------------------------------------------------------

def test_validate_scan_path_valid():
    assert validate_scan_path("documents/reports") is True
    assert validate_scan_path("a/b/c/d/e") is True
    assert validate_scan_path("foo/./bar") is True

def test_validate_scan_path_invalid():
    assert validate_scan_path("") is False
    assert validate_scan_path("foo\x00bar") is False
    assert validate_scan_path("../../etc/passwd") is False
    assert validate_scan_path("..\\..\\etc\\passwd") is False
    assert validate_scan_path("a" * 4097) is False
    assert validate_scan_path("a" * 4096) is True

def test_validate_scan_path_sql_injection():
    assert validate_scan_path("'; DROP TABLE users;--") is True

def test_validate_scan_path_real_tempdir():
    tmpdir = tempfile.mkdtemp()
    try:
        rel = os.path.relpath(tmpdir, start=".")
        # Relative path with .. matches _TRAVERSAL_RE, so source rejects it
        assert validate_scan_path(rel) is False
        # Absolute path works though
        assert validate_scan_path(tmpdir) is True
    finally:
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# validate_creds
# ---------------------------------------------------------------------------

def test_validate_creds_all_providers_valid():
    token = {"access_token": "abc123"}
    assert validate_creds(token, "google_drive") is True
    assert validate_creds(token, "dropbox") is True
    assert validate_creds(token, "onedrive") is True

def test_validate_creds_missing_or_empty_token():
    assert validate_creds({}, "google_drive") is False
    assert validate_creds({"access_token": ""}, "dropbox") is False
    assert validate_creds({"access_token": 123}, "google_drive") is False

def test_validate_creds_invalid_input():
    assert validate_creds("not a dict", "google_drive") is False
    assert validate_creds(None, "google_drive") is False
    assert validate_creds([], "google_drive") is False
    assert validate_creds({"access_token": "abc"}, "unknown_provider") is False

def test_validate_creds_extra_fields_ok():
    assert validate_creds({"access_token": "abc", "refresh_token": "ref"}, "google_drive") is True


# ---------------------------------------------------------------------------
# truncate_for_log
# ---------------------------------------------------------------------------

def test_truncate_short_and_exact():
    assert truncate_for_log("hello") == "hello"
    assert truncate_for_log("123456789", 9) == "123456789"

def test_truncate_long_with_ellipsis():
    result = truncate_for_log("1234567890", 9)
    assert len(result) == 9 and "..." in result and result.endswith("0")

def test_truncate_very_long():
    result = truncate_for_log("a" * 100, 50)
    assert len(result) == 50 and result.startswith("a") and "..." in result

def test_truncate_edge_cases():
    assert truncate_for_log("") == ""
    assert truncate_for_log(None) == ""
    assert truncate_for_log("abcdefg", 5) == "abcde"  # max_len < 7, no ellipsis

def test_truncate_default_max():
    assert len(truncate_for_log("a" * 60)) == 50


# ---------------------------------------------------------------------------
# validate_scan_config
# ---------------------------------------------------------------------------

def test_validate_scan_config_valid():
    validate_scan_config(["/home/user/docs"], [])
    validate_scan_config(["/home/user/docs"], ["*.tmp", "*.bak"])

def test_validate_scan_config_errors():
    with ExceptionLookup(ValueError):
        validate_scan_config([], [])
    with ExceptionLookup(ValueError):
        validate_scan_config(["../../etc/passwd"], [])
    with ExceptionLookup(ValueError):
        validate_scan_config(["docs"], [], max_depth=-1)
    with ExceptionLookup(ValueError):
        validate_scan_config(["docs"], [123])

def test_validate_scan_config_edge_cases():
    validate_scan_config(["docs"], [], max_depth=0)
    validate_scan_config(["docs"], [], max_depth=None)
    validate_scan_config(["dir1", "dir2/sub"], ["*.log"])
    validate_scan_config(["docs"], ["../escape"])  # excludes only checked for type


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    funcs = [obj for name, obj in globals().items()
             if name.startswith("test_") and callable(obj)
             and not isinstance(obj, type)]
    passed = failed = 0
    for fn in funcs:
        try:
            fn()
            passed += 1
            print(f"  PASS {fn.__name__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL {fn.__name__}: {exc}")
    print(f"\n{passed} passed, {failed} failed out of {passed + failed}")
    if failed:
        sys.exit(1)
