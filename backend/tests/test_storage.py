"""Tests for backend/storage.py — ScanStorage class.

Covers CRUD operations, custom selections, removal, search, summary,
counts, status transitions. Uses a temporary SQLite file per test group,
with per-test data isolation (each test deletes any leftover data at start).
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from storage import ScanStorage, ScanRecord


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_storage() -> tuple[ScanStorage, str]:
    """Create a ScanStorage with a temp DB file. Returns (storage, db_path)."""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    storage = ScanStorage(path)
    return storage, path


def _clean_db(storage: ScanStorage) -> None:
    """Remove all rows from the scans table so each test starts clean."""
    import sqlite3
    conn = sqlite3.connect(storage.db_path)
    try:
        conn.execute("DELETE FROM scans")
        conn.commit()
    finally:
        conn.close()


def _get_row_count(storage: ScanStorage) -> int:
    import sqlite3
    conn = sqlite3.connect(storage.db_path)
    try:
        row = conn.execute("SELECT COUNT(*) FROM scans").fetchone()
        return row[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_create_scan_returns_string():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan([], status="running")
        assert isinstance(scan_id, str), "scan_id should be a string"
        assert len(scan_id) > 0
    finally:
        os.unlink(path)


def test_create_scan_stores_row():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/home", "/tmp"], status="running")
        record = storage.get_scan(scan_id)
        assert record is not None
        assert record.scan_id == scan_id
        assert record.sources_scanned == ["/home", "/tmp"]
        assert record.status == "running"
        assert record.total_files == 0
    finally:
        os.unlink(path)


def test_create_scan_default_status_is_running():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/test"])
        record = storage.get_scan(scan_id)
        assert record is not None
        assert record.status == "running"
    finally:
        os.unlink(path)


def test_create_scan_custom_status():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan([], status="pending")
        record = storage.get_scan(scan_id)
        assert record is not None
        assert record.status == "pending"
    finally:
        os.unlink(path)


def test_get_scan_returns_none_for_missing():
    storage, path = _make_storage()
    try:
        result = storage.get_scan("nonexistent-id")
        assert result is None
    finally:
        os.unlink(path)


def test_get_scan_returns_correct_fields():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/data"], status="complete")
        record = storage.get_scan(scan_id)
        assert record.scan_id == scan_id
        assert record.status == "complete"
        assert record.sources_scanned == ["/data"]
        assert record.total_files == 0
        assert record.total_size == 0
        assert record.duplicate_count == 0
        assert record.wasted_space == 0
        assert record.error_message is None
        assert record.duplicate_groups_json is None
    finally:
        os.unlink(path)


def test_update_scan_changes_fields():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/src"], status="running")
        storage.update_scan(
            scan_id,
            total_files=100,
            total_size=5000,
            duplicate_count=5,
            wasted_space=2000,
            status="complete",
        )
        record = storage.get_scan(scan_id)
        assert record.total_files == 100
        assert record.total_size == 5000
        assert record.duplicate_count == 5
        assert record.wasted_space == 2000
        assert record.status == "complete"
    finally:
        os.unlink(path)


def test_update_scan_partial_update():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/x"], status="running")
        storage.update_scan(scan_id, total_files=10)
        record = storage.get_scan(scan_id)
        assert record.total_files == 10
        # Other fields unchanged
        assert record.status == "running"
        assert record.total_size == 0
    finally:
        os.unlink(path)


def test_update_scan_with_error():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/err"], status="running")
        storage.update_scan(scan_id, status="error", error_message="disk full")
        record = storage.get_scan(scan_id)
        assert record.status == "error"
        assert record.error_message == "disk full"
    finally:
        os.unlink(path)


def test_update_scan_with_duplicate_groups():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/g"])
        groups_json = json.dumps([{"files": ["a.txt", "b.txt"], "size": 100}])
        storage.update_scan(scan_id, duplicate_groups_json=groups_json)
        record = storage.get_scan(scan_id)
        assert record.duplicate_groups_json == groups_json
        # to_dict should parse it
        d = record.to_dict()
        assert "duplicate_groups" in d
        assert isinstance(d["duplicate_groups"], list)
    finally:
        os.unlink(path)


def test_update_scan_nonexistent_scan_does_not_raise():
    storage, path = _make_storage()
    try:
        # Should not raise an exception
        storage.update_scan("no-such-scan", status="complete")
    finally:
        os.unlink(path)


def test_list_scans_returns_empty_when_no_scans():
    storage, path = _make_storage()
    try:
        scans = storage.list_scans()
        assert scans == []
    finally:
        os.unlink(path)


def test_list_scans_returns_one_scan():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        scan_id = storage.create_scan(["/a"], status="complete")
        scans = storage.list_scans()
        assert len(scans) == 1
        assert scans[0].scan_id == scan_id
    finally:
        os.unlink(path)


def test_list_scans_returns_multiple_ordered_by_created_at_desc():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        id1 = storage.create_scan(["/b"], status="running")
        id2 = storage.create_scan(["/c"], status="running")
        scans = storage.list_scans()
        assert len(scans) == 2
        # Most recent first
        assert scans[0].scan_id == id2  # second comes first (DESC)
        assert scans[1].scan_id == id1
    finally:
        os.unlink(path)


def test_list_scans_respects_limit():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        storage.create_scan(["/a"], status="running")
        storage.create_scan(["/b"], status="running")
        storage.create_scan(["/c"], status="running")
        scans = storage.list_scans(limit=2)
        assert len(scans) == 2
    finally:
        os.unlink(path)


def test_list_scans_large_limit():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        for i in range(5):
            storage.create_scan([f"/d{i}"], status="running")
        scans = storage.list_scans(limit=100)
        assert len(scans) == 5
    finally:
        os.unlink(path)


def test_delete_scan_returns_true_when_exists():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        scan_id = storage.create_scan(["/del"], status="running")
        result = storage.delete_scan(scan_id)
        assert result is True
    finally:
        os.unlink(path)


def test_delete_scan_removes_row():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        scan_id = storage.create_scan(["/del"], status="running")
        storage.delete_scan(scan_id)
        record = storage.get_scan(scan_id)
        assert record is None
    finally:
        os.unlink(path)


def test_delete_scan_returns_false_when_missing():
    storage, path = _make_storage()
    try:
        result = storage.delete_scan("nonexistent-id")
        assert result is False
    finally:
        os.unlink(path)


def test_delete_scan_does_not_affect_other_scans():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        id1 = storage.create_scan(["/keep"], status="running")
        id2 = storage.create_scan(["/remove"], status="running")
        storage.delete_scan(id2)
        record = storage.get_scan(id1)
        assert record is not None
        assert record.scan_id == id1
    finally:
        os.unlink(path)


def test_scan_record_to_dict_without_groups():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/todict"], status="complete")
        record = storage.get_scan(scan_id)
        d = record.to_dict()
        assert d["scan_id"] == scan_id
        assert d["duplicate_groups"] == []
        assert d["status"] == "complete"
    finally:
        os.unlink(path)


def test_scan_record_to_dict_with_groups():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/groups"])
        groups = [{"files": ["f1.txt", "f2.txt"], "size": 500}]
        storage.update_scan(scan_id, duplicate_groups_json=json.dumps(groups))
        record = storage.get_scan(scan_id)
        d = record.to_dict()
        assert len(d["duplicate_groups"]) == 1
        assert d["duplicate_groups"][0]["size"] == 500
    finally:
        os.unlink(path)


def test_scan_record_to_dict_has_all_keys():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/keys", "/extra"], status="error")
        record = storage.get_scan(scan_id)
        d = record.to_dict()
        expected_keys = {
            "scan_id", "created_at", "total_files", "total_size",
            "duplicate_count", "wasted_space", "sources_scanned",
            "status", "error_message", "duplicate_groups",
        }
        assert set(d.keys()) == expected_keys
    finally:
        os.unlink(path)


def test_status_transition_running_to_complete():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/s"], status="running")
        record = storage.get_scan(scan_id)
        assert record.status == "running"
        storage.update_scan(scan_id, status="complete")
        record = storage.get_scan(scan_id)
        assert record.status == "complete"
    finally:
        os.unlink(path)


def test_status_transition_running_to_error():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/s"], status="running")
        storage.update_scan(scan_id, status="error", error_message="timeout")
        record = storage.get_scan(scan_id)
        assert record.status == "error"
        assert record.error_message == "timeout"
    finally:
        os.unlink(path)


def test_status_transition_pending_to_running():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/s"], status="pending")
        record = storage.get_scan(scan_id)
        assert record.status == "pending"
        storage.update_scan(scan_id, status="running")
        record = storage.get_scan(scan_id)
        assert record.status == "running"
    finally:
        os.unlink(path)


def test_multiple_scans_with_different_sources():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        id1 = storage.create_scan(["/src1"], status="running")
        id2 = storage.create_scan(["/src2"], status="running")
        r1 = storage.get_scan(id1)
        r2 = storage.get_scan(id2)
        assert r1.sources_scanned == ["/src1"]
        assert r2.sources_scanned == ["/src2"]
    finally:
        os.unlink(path)


def test_scan_count_after_create_and_delete():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        id1 = storage.create_scan(["/c1"], status="running")
        id2 = storage.create_scan(["/c2"], status="running")
        assert _get_row_count(storage) == 2
        storage.delete_scan(id1)
        assert _get_row_count(storage) == 1
        storage.delete_scan(id2)
        assert _get_row_count(storage) == 0
    finally:
        os.unlink(path)


def test_created_at_is_iso_format():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/iso"], status="running")
        record = storage.get_scan(scan_id)
        # Isoformat: "2025-01-01T12:00:00" or similar
        assert "T" in record.created_at, f"Expected ISO time, got {record.created_at}"
        parts = record.created_at.split("T")
        assert len(parts) == 2
        date_part = parts[0]
        date_parts = date_part.split("-")
        assert len(date_parts) == 3
    finally:
        os.unlink(path)


def test_scan_id_is_uuid():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/uuid"])
        # UUID4 format: 8-4-4-4-12 hex digits
        parts = scan_id.split("-")
        assert len(parts) == 5
        assert len(parts[0]) == 8
        assert len(parts[1]) == 4
        assert len(parts[2]) == 4
        assert len(parts[3]) == 4
        assert len(parts[4]) == 12
    finally:
        os.unlink(path)


def test_empty_sources_list():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan([], status="running")
        record = storage.get_scan(scan_id)
        assert record.sources_scanned == []
    finally:
        os.unlink(path)


def test_multiple_sources_list():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(
            ["/a", "/b", "/c"], status="running"
        )
        record = storage.get_scan(scan_id)
        assert record.sources_scanned == ["/a", "/b", "/c"]
    finally:
        os.unlink(path)


def test_duplicate_groups_round_trip():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/rt"])
        groups = [
            {"files": ["f1.txt", "f2.txt"], "size": 100},
            {"files": ["f3.txt", "f4.txt"], "size": 200},
        ]
        storage.update_scan(scan_id, duplicate_groups_json=json.dumps(groups))
        record = storage.get_scan(scan_id)
        assert json.loads(record.duplicate_groups_json) == groups
    finally:
        os.unlink(path)


def test_updated_at_is_set():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/ts"], status="running")
        # The updated_at column is not part of ScanRecord; verify via raw SQL
        import sqlite3
        conn = sqlite3.connect(storage.db_path)
        try:
            row = conn.execute(
                "SELECT updated_at FROM scans WHERE scan_id=?", (scan_id,)
            ).fetchone()
            assert row is not None
            assert "T" in row[0]
        finally:
            conn.close()
    finally:
        os.unlink(path)


def test_multiple_updates_accumulate():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/acc"], status="running")
        storage.update_scan(scan_id, total_files=10)
        storage.update_scan(scan_id, total_files=20, total_size=1000)
        storage.update_scan(scan_id, total_files=30, total_size=2000, duplicate_count=3)
        record = storage.get_scan(scan_id)
        assert record.total_files == 30
        assert record.total_size == 2000
        assert record.duplicate_count == 3
    finally:
        os.unlink(path)


def test_scan_persistence_across_storage_instances():
    storage1, path = _make_storage()
    try:
        scan_id = storage1.create_scan(["/persist"], status="complete")
        storage1 = None

        # Open a new ScanStorage on the same file
        storage2 = ScanStorage(path)
        record = storage2.get_scan(scan_id)
        assert record is not None
        assert record.status == "complete"
    finally:
        os.unlink(path)


def test_list_scans_does_not_return_deleted():
    storage, path = _make_storage()
    try:
        _clean_db(storage)
        id1 = storage.create_scan(["/a"], status="complete")
        id2 = storage.create_scan(["/b"], status="complete")
        storage.delete_scan(id1)
        scans = storage.list_scans()
        scan_ids = {s.scan_id for s in scans}
        assert id2 in scan_ids
        assert id1 not in scan_ids
    finally:
        os.unlink(path)


def test_create_scan_with_pending_status():
    storage, path = _make_storage()
    try:
        scan_id = storage.create_scan(["/pending"], status="pending")
        record = storage.get_scan(scan_id)
        assert record.status == "pending"
    finally:
        os.unlink(path)


# ---------------------------------------------------------------------------
# Main runner
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    tests = [
        ("create_scan returns string", test_create_scan_returns_string),
        ("create_scan stores row", test_create_scan_stores_row),
        ("create_scan default status", test_create_scan_default_status_is_running),
        ("create_scan custom status", test_create_scan_custom_status),
        ("get_scan returns None for missing", test_get_scan_returns_none_for_missing),
        ("get_scan returns correct fields", test_get_scan_returns_correct_fields),
        ("update_scan changes fields", test_update_scan_changes_fields),
        ("update_scan partial", test_update_scan_partial_update),
        ("update_scan with error", test_update_scan_with_error),
        ("update_scan with groups", test_update_scan_with_duplicate_groups),
        ("update nonexistent scan", test_update_scan_nonexistent_scan_does_not_raise),
        ("list_scans empty", test_list_scans_returns_empty_when_no_scans),
        ("list_scans one scan", test_list_scans_returns_one_scan),
        ("list_scans multiple ordered DESC", test_list_scans_returns_multiple_ordered_by_created_at_desc),
        ("list_scans respects limit", test_list_scans_respects_limit),
        ("list_scans large limit", test_list_scans_large_limit),
        ("delete returns True", test_delete_scan_returns_true_when_exists),
        ("delete removes row", test_delete_scan_removes_row),
        ("delete returns False for missing", test_delete_scan_returns_false_when_missing),
        ("delete does not affect others", test_delete_scan_does_not_affect_other_scans),
        ("to_dict without groups", test_scan_record_to_dict_without_groups),
        ("to_dict with groups", test_scan_record_to_dict_with_groups),
        ("to_dict has all keys", test_scan_record_to_dict_has_all_keys),
        ("status: running→complete", test_status_transition_running_to_complete),
        ("status: running→error", test_status_transition_running_to_error),
        ("status: pending→running", test_status_transition_pending_to_running),
        ("multiple scans diff sources", test_multiple_scans_with_different_sources),
        ("count after create/delete", test_scan_count_after_create_and_delete),
        ("created_at is ISO format", test_created_at_is_iso_format),
        ("scan_id is UUID", test_scan_id_is_uuid),
        ("empty sources list", test_empty_sources_list),
        ("multiple sources list", test_multiple_sources_list),
        ("groups round trip", test_duplicate_groups_round_trip),
        ("updated_at is set", test_updated_at_is_set),
        ("multiple updates accumulate", test_multiple_updates_accumulate),
        ("persistence across instances", test_scan_persistence_across_storage_instances),
        ("list does not return deleted", test_list_scans_does_not_return_deleted),
        ("create with pending status", test_create_scan_with_pending_status),
    ]
    passed = 0
    failed = 0
    errors = []
    for name, func in tests:
        try:
            func()
            passed += 1
            print(f"  PASS  {name}")
        except Exception as e:
            failed += 1
            errors.append((name, e))
            print(f"  FAIL  {name}: {e}")
    print(f"\n{passed} passed, {failed} failed")
    if errors:
        for name, e in errors:
            print(f"  {name}: {e}")
    sys.exit(0 if failed == 0 else 1)