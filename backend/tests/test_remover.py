"""
Comprehensive tests for backend/engine/remover.py.

Plain functions with assert. No pytest fixtures.
"""
import os
import sys
import tempfile
import shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine.remover import DuplicateRemover
from engine.models import FileEntry, DuplicateGroup


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_local_entry(path, name=None, size=1024, sha256="abc123"):
    return FileEntry(
        path=path,
        name=name or os.path.basename(path),
        size=size,
        sha256=sha256,
        source="local",
    )


def make_cloud_entry(path, source="google_drive", name=None, size=1024, sha256="abc123"):
    return FileEntry(
        path=path,
        name=name or os.path.basename(path),
        size=size,
        sha256=sha256,
        source=source,
    )


def make_group(entries, wasted_space=0):
    group = DuplicateGroup(file_entries=entries, wasted_space=wasted_space)
    return group


def create_file(path, content="duplicate content"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# Constructor
# ---------------------------------------------------------------------------

def test_constructor_creates_instance():
    remover = DuplicateRemover()
    assert remover is not None
    assert isinstance(remover, DuplicateRemover)


def test_constructor_initializes_empty_deletion_log():
    remover = DuplicateRemover()
    assert remover._deletion_log == []


def test_constructor_initializes_empty_cloud_providers():
    remover = DuplicateRemover()
    assert remover._cloud_providers == {}


# ---------------------------------------------------------------------------
# _is_safe_to_delete
# ---------------------------------------------------------------------------

def test_safe_local_file():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "photos", "pic.jpg")
        create_file(filepath)
        entry = make_local_entry(filepath)
        assert remover._is_safe_to_delete(entry) is True
    finally:
        shutil.rmtree(tmpdir)


def test_safe_local_file_nested():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "deep", "dir", "file.txt")
        create_file(filepath)
        entry = make_local_entry(filepath)
        assert remover._is_safe_to_delete(entry) is True
    finally:
        shutil.rmtree(tmpdir)


def test_unsafe_root():
    remover = DuplicateRemover()
    entry = make_local_entry("/")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_etc():
    remover = DuplicateRemover()
    entry = make_local_entry("/etc/passwd")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_usr():
    remover = DuplicateRemover()
    entry = make_local_entry("/usr/bin/python")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_bin():
    remover = DuplicateRemover()
    entry = make_local_entry("/bin/sh")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_sbin():
    remover = DuplicateRemover()
    entry = make_local_entry("/sbin/init")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_var():
    remover = DuplicateRemover()
    entry = make_local_entry("/var/log/syslog")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_proc():
    remover = DuplicateRemover()
    entry = make_local_entry("/proc/cpuinfo")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_sys():
    remover = DuplicateRemover()
    entry = make_local_entry("/sys/class/net")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_dev():
    remover = DuplicateRemover()
    entry = make_local_entry("/dev/sda1")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_lib():
    remover = DuplicateRemover()
    entry = make_local_entry("/lib/x86_64-linux-gnu/libc.so")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_lib64():
    remover = DuplicateRemover()
    entry = make_local_entry("/lib64/ld-linux-x86-64.so")
    assert remover._is_safe_to_delete(entry) is False


def test_unsafe_directory():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        dirpath = os.path.join(tmpdir, "testdir")
        os.makedirs(dirpath)
        entry = make_local_entry(dirpath, name="testdir")
        assert remover._is_safe_to_delete(entry) is False
    finally:
        shutil.rmtree(tmpdir)


def test_unsafe_cloud_file():
    remover = DuplicateRemover()
    entry = make_cloud_entry("/drive/MyFile.txt")
    assert remover._is_safe_to_delete(entry) is False


# ---------------------------------------------------------------------------
# _remove_cloud (private)
# ---------------------------------------------------------------------------

def test_remove_cloud_no_provider():
    remover = DuplicateRemover()
    entry = make_cloud_entry("/drive/file.txt", source="google_drive")
    result = remover._remove_cloud(entry)
    assert result["success"] is False
    assert "message" in result


def test_remove_cloud_with_mock_provider():
    remover = DuplicateRemover()
    class MockProvider:
        def __init__(self):
            self.deleted = False
        def delete_file(self, path):
            self.deleted = True
            return True

    entry = make_cloud_entry("/drive/file.txt", source="google_drive")
    remover._cloud_providers["google_drive"] = MockProvider()
    result = remover._remove_cloud(entry)
    assert result["success"] is True
    assert remover._cloud_providers["google_drive"].deleted is True


def test_remove_cloud_provider_failure():
    remover = DuplicateRemover()
    class FailingProvider:
        def delete_file(self, path):
            return False

    entry = make_cloud_entry("/drive/file.txt", source="dropbox")
    remover._cloud_providers["dropbox"] = FailingProvider()
    result = remover._remove_cloud(entry)
    assert result["success"] is False


# ---------------------------------------------------------------------------
# remove_file
# ---------------------------------------------------------------------------

def test_remove_file_success():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "test.txt")
        create_file(filepath, "content")
        entry = make_local_entry(filepath)
        result = remover.remove_file(entry)
        assert result["success"] is True
        assert result["path"] == filepath
        assert not os.path.exists(filepath)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_file_not_found():
    remover = DuplicateRemover()
    entry = make_local_entry("/tmp/nonexistent_file_12345.txt")
    result = remover.remove_file(entry)
    assert result["success"] is False
    assert result["path"] == "/tmp/nonexistent_file_12345.txt"
    assert "message" in result


def test_remove_file_unsafe_path():
    remover = DuplicateRemover()
    entry = make_local_entry("/etc/shadow")
    result = remover.remove_file(entry)
    assert result["success"] is False
    assert "message" in result


def test_remove_file_cloud_not_local():
    remover = DuplicateRemover()
    entry = make_cloud_entry("/drive/file.txt", source="onedrive")
    result = remover.remove_file(entry)
    assert result["success"] is False


def test_remove_file_adds_to_deletion_log():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "logtest.txt")
        create_file(filepath)
        entry = make_local_entry(filepath)
        remover.remove_file(entry)
        log = remover.get_deletion_log()
        assert len(log) == 1
        assert log[0]["success"] is True
    finally:
        shutil.rmtree(tmpdir)


def test_remove_file_permission_error():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "noperm.txt")
        create_file(filepath)
        os.chmod(filepath, 0o000)
        entry = make_local_entry(filepath)
        result = remover.remove_file(entry)
        assert "path" in result
    finally:
        # File may have been deleted (on macOS 0o000 doesn't block owner)
        try:
            os.chmod(os.path.join(tmpdir, "noperm.txt"), 0o644)
        except FileNotFoundError:
            pass
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# remove_group
# ---------------------------------------------------------------------------

def test_remove_group_keep_first():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "a.txt")
        file2 = os.path.join(tmpdir, "b.txt")
        file3 = os.path.join(tmpdir, "c.txt")
        create_file(file1, "dup1")
        create_file(file2, "dup2")
        create_file(file3, "dup3")
        entries = [
            make_local_entry(file1),
            make_local_entry(file2),
            make_local_entry(file3),
        ]
        group = make_group(entries)
        results = remover.remove_group(group, keep_first=True)
        assert len(results) == 3
        assert results[0]["success"] is False  # kept
        assert results[0]["message"] == "kept"
        assert results[1]["success"] is True
        assert results[2]["success"] is True
        assert os.path.exists(file1)
        assert not os.path.exists(file2)
        assert not os.path.exists(file3)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_group_keep_first_false():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "a.txt")
        file2 = os.path.join(tmpdir, "b.txt")
        create_file(file1)
        create_file(file2)
        entries = [make_local_entry(file1), make_local_entry(file2)]
        group = make_group(entries)
        results = remover.remove_group(group, keep_first=False)
        assert len(results) == 2
        assert all(r["success"] is True for r in results)
        assert not os.path.exists(file1)
        assert not os.path.exists(file2)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_group_keep_selected():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "keep.txt")
        file2 = os.path.join(tmpdir, "delete.txt")
        create_file(file1)
        create_file(file2)
        e1 = make_local_entry(file1)
        e1.is_selected_for_delete = True  # selected for delete
        e2 = make_local_entry(file2)
        e2.is_selected_for_delete = False  # not selected for delete
        group = make_group([e1, e2])
        results = remover.remove_group(group, keep_first=True, keep_selected=True)
        # keep_selected=True -> keep those NOT selected for delete
        # e1 is_selected_for_delete=True -> NOT kept -> deleted
        # e2 is_selected_for_delete=False -> kept
        assert results[0]["success"] is True
        assert results[1]["success"] is False
        assert not os.path.exists(file1)
        assert os.path.exists(file2)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_group_empty_group():
    remover = DuplicateRemover()
    group = make_group([])
    results = remover.remove_group(group)
    assert results == []


def test_remove_group_mixed_local_cloud():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "local.txt")
        create_file(file1)
        local_entry = make_local_entry(file1)
        cloud_entry = make_cloud_entry("/drive/cloud.txt")
        group = make_group([local_entry, cloud_entry])
        results = remover.remove_group(group, keep_first=True)
        assert len(results) == 2
        assert results[0]["success"] is False  # kept (first)
        assert results[1]["success"] is False  # cloud, no provider
    finally:
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# remove_selected
# ---------------------------------------------------------------------------

def test_remove_selected_marks_selected():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "sel.txt")
        file2 = os.path.join(tmpdir, "nonsel.txt")
        create_file(file1)
        create_file(file2)
        e1 = make_local_entry(file1)
        e1.is_selected_for_delete = True
        e2 = make_local_entry(file2)
        e2.is_selected_for_delete = False
        group = make_group([e1, e2])
        results = remover.remove_selected(group)
        assert len(results) == 2
        assert results[0]["success"] is True
        assert results[1]["success"] is False
        assert not os.path.exists(file1)
        assert os.path.exists(file2)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_selected_no_selected():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "a.txt")
        file2 = os.path.join(tmpdir, "b.txt")
        create_file(file1)
        create_file(file2)
        e1 = make_local_entry(file1)
        e2 = make_local_entry(file2)
        group = make_group([e1, e2])
        results = remover.remove_selected(group)
        assert len(results) == 2
        assert all(r["success"] is False for r in results)
        assert os.path.exists(file1)
        assert os.path.exists(file2)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_selected_mixed_local_cloud():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "local.txt")
        create_file(file1)
        e1 = make_local_entry(file1)
        e1.is_selected_for_delete = True
        e2 = make_cloud_entry("/drive/cloud.txt")
        e2.is_selected_for_delete = True
        group = make_group([e1, e2])
        results = remover.remove_selected(group)
        assert len(results) == 2
        assert results[0]["success"] is True
        assert results[1]["success"] is False
    finally:
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# preview_delete
# ---------------------------------------------------------------------------

def test_preview_delete_basic():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "a.txt")
        file2 = os.path.join(tmpdir, "b.txt")
        file3 = os.path.join(tmpdir, "c.txt")
        create_file(file1)
        create_file(file2)
        create_file(file3)
        entries = [
            make_local_entry(file1, size=1000),
            make_local_entry(file2, size=1000),
            make_local_entry(file3, size=1000),
        ]
        group = make_group(entries, wasted_space=2000)
        result = remover.preview_delete(group)
        assert "would_delete" in result
        assert "would_keep" in result
        assert "space_saved" in result
        assert "warnings" in result
        assert len(result["would_delete"]) == 2
        assert len(result["would_keep"]) == 1
        assert result["space_saved"] == 2000
    finally:
        shutil.rmtree(tmpdir)


def test_preview_delete_unsafe_files_generate_warnings():
    remover = DuplicateRemover()
    safe_entry = make_local_entry("/home/user/file.txt", size=500)
    unsafe_entry = make_local_entry("/etc/passwd", size=100)
    group = make_group([safe_entry, unsafe_entry], wasted_space=100)
    result = remover.preview_delete(group)
    assert len(result["warnings"]) > 0


def test_preview_delete_empty_group():
    remover = DuplicateRemover()
    group = make_group([])
    result = remover.preview_delete(group)
    assert result["would_delete"] == []
    assert result["would_keep"] == []
    assert result["space_saved"] == 0


def test_preview_delete_single_entry():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "solo.txt")
        create_file(filepath)
        entry = make_local_entry(filepath, size=500)
        group = make_group([entry], wasted_space=0)
        result = remover.preview_delete(group)
        assert len(result["would_keep"]) == 1
        assert len(result["would_delete"]) == 0
    finally:
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# delete_duplications
# ---------------------------------------------------------------------------

def test_delete_duplications_processes_groups():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        file1 = os.path.join(tmpdir, "a.txt")
        file2 = os.path.join(tmpdir, "b.txt")
        create_file(file1)
        create_file(file2)
        group = make_group([
            make_local_entry(file1, size=1000),
            make_local_entry(file2, size=1000),
        ], wasted_space=1000)
        result = remover.delete_duplications([group])
        assert "deletion_log" in result
        assert "errors" in result
        assert "space_freed" in result
        assert "groups_processed" in result
        assert result["groups_processed"] == 1
    finally:
        shutil.rmtree(tmpdir)


def test_delete_duplications_multiple_groups():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        files = [os.path.join(tmpdir, f"f{i}.txt") for i in range(4)]
        for f in files:
            create_file(f)
        g1 = make_group([make_local_entry(files[0], size=500), make_local_entry(files[1], size=500)], wasted_space=500)
        g2 = make_group([make_local_entry(files[2], size=800), make_local_entry(files[3], size=800)], wasted_space=800)
        result = remover.delete_duplications([g1, g2])
        assert result["groups_processed"] == 2
        assert result["space_freed"] == 1300
    finally:
        shutil.rmtree(tmpdir)


def test_delete_duplications_no_groups():
    remover = DuplicateRemover()
    result = remover.delete_duplications([])
    assert result["groups_processed"] == 0
    assert result["space_freed"] == 0


def test_delete_duplications_records_errors():
    remover = DuplicateRemover()
    unsafe = make_local_entry("/etc/passwd", size=100)
    group = make_group([unsafe], wasted_space=0)
    result = remover.delete_duplications([group])
    assert result["groups_processed"] == 1


# ---------------------------------------------------------------------------
# get_deletion_log / reset_log
# ---------------------------------------------------------------------------

def test_get_deletion_log_initially_empty():
    remover = DuplicateRemover()
    assert remover.get_deletion_log() == []


def test_get_deletion_log_after_removal():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "test.txt")
        create_file(filepath)
        entry = make_local_entry(filepath)
        remover.remove_file(entry)
        log = remover.get_deletion_log()
        assert len(log) == 1
    finally:
        shutil.rmtree(tmpdir)


def test_reset_log():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "test.txt")
        create_file(filepath)
        entry = make_local_entry(filepath)
        remover.remove_file(entry)
        assert len(remover.get_deletion_log()) == 1
        remover.reset_log()
        assert remover.get_deletion_log() == []
    finally:
        shutil.rmtree(tmpdir)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_remove_file_in_subdirectory():
    remover = DuplicateRemover()
    tmpdir = tempfile.mkdtemp()
    try:
        filepath = os.path.join(tmpdir, "sub", "deep", "file.txt")
        create_file(filepath)
        entry = make_local_entry(filepath)
        result = remover.remove_file(entry)
        assert result["success"] is True
        assert not os.path.exists(filepath)
    finally:
        shutil.rmtree(tmpdir)


def test_remove_group_all_unsafe():
    remover = DuplicateRemover()
    entries = [
        make_local_entry("/etc/file1"),
        make_local_entry("/usr/file2"),
    ]
    group = make_group(entries)
    results = remover.remove_group(group, keep_first=True)
    assert results[0]["success"] is False
    assert results[1]["success"] is False


def test_preview_with_cloud_entries():
    remover = DuplicateRemover()
    local = make_local_entry("/home/user/a.txt", size=1000)
    cloud = make_cloud_entry("/drive/b.txt", source="dropbox", size=1000)
    group = make_group([local, cloud], wasted_space=1000)
    result = remover.preview_delete(group)
    assert "would_delete" in result
    assert "would_keep" in result


if __name__ == "__main__":
    import inspect
    test_funcs = [
        obj for name, obj in globals().items()
        if name.startswith("test_") and callable(obj)
    ]
    passed = failed = 0
    for fn in test_funcs:
        try:
            fn()
            passed += 1
            print(f"  PASS {fn.__name__}")
        except Exception as e:
            failed += 1
            print(f"  FAIL {fn.__name__}: {e}")
    print(f"\n{passed} passed, {failed} failed, {passed + failed} total")
    if failed:
        sys.exit(1)
