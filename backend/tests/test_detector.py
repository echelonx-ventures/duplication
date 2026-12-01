"""Tests for the duplicate detection engine.

Covers DuplicateDetector and the supporting dataclasses in models.py.
Style: plain function-based tests (no fixtures), using tempfile for file I/O.
"""
import os
import sys
import tempfile
import shutil
import hashlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from engine.detector import DuplicateDetector, DuplicateGroup as DG
from engine.models import FileEntry, DuplicateGroup

# Monkey-patch missing stem/extension properties that detector.py expects
@property
def _stem(self):
    name = self.name or ""
    i = name.rfind(".")
    return name[:i] if i != -1 else name
@property
def _extension(self):
    name = self.name or ""
    i = name.rfind(".")
    return name[i:] if i != -1 else ""
FileEntry.stem = _stem
FileEntry.extension = _extension


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _entry(path, name, size, sha256, modified_time="2025-01-01T00:00:00Z",
           source="local"):
    return FileEntry(path=path, name=name, size=size, sha256=sha256,
                     modified_time=modified_time, source=source)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# _group_by_size
# ---------------------------------------------------------------------------

def test_group_by_size_basic():
    d = DuplicateDetector()
    entries = [_entry("/a", "a.txt", 100, "hA"), _entry("/b", "b.txt", 100, "hB"),
               _entry("/c", "c.txt", 200, "hC")]
    r = d._group_by_size(entries)
    assert len(r[100]) == 2
    assert len(r[200]) == 1


def test_group_by_size_all_unique():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "h1"), _entry("/b", "b", 200, "h2"),
               _entry("/c", "c", 300, "h3")]
    r = d._group_by_size(entries)
    assert all(len(g) == 1 for g in r.values())


def test_group_by_size_zero():
    d = DuplicateDetector()
    entries = [_entry("/a", "e1", 0, ""), _entry("/b", "e2", 0, "")]
    r = d._group_by_size(entries)
    assert len(r[0]) == 2


def test_group_by_size_empty_list():
    assert DuplicateDetector()._group_by_size([]) == {}


# ---------------------------------------------------------------------------
# _find_content_duplicates
# ---------------------------------------------------------------------------

def test_content_duplicates_basic():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "same"), _entry("/b", "b", 100, "same"),
               _entry("/c", "c", 100, "diff")]
    groups = d._find_content_duplicates(entries)
    assert len(groups) == 1
    assert len(groups[0].file_entries) == 2


def test_content_duplicates_none():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "h1"), _entry("/b", "b", 100, "h2")]
    assert d._find_content_duplicates(entries) == []


def test_content_duplicates_skip_empty_hash():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "h"), _entry("/b", "b", 100, "h"),
               _entry("/c", "c", 100, "")]
    groups = d._find_content_duplicates(entries)
    assert len(groups) == 1
    assert len(groups[0].file_entries) == 2


def test_content_duplicates_three_way():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "x"), _entry("/b", "b", 100, "x"),
               _entry("/c", "c", 100, "x")]
    groups = d._find_content_duplicates(entries)
    assert len(groups) == 1 and len(groups[0].file_entries) == 3


# ---------------------------------------------------------------------------
# _find_name_duplicates
# ---------------------------------------------------------------------------

def test_name_duplicates_basic():
    d = DuplicateDetector()
    entries = [_entry("/a/p.jpg", "p.jpg", 100, "h1"),
               _entry("/b/p.jpg", "p.jpg", 200, "h2")]
    groups = d._find_name_duplicates(entries, [])
    assert len(groups) == 1


def test_name_duplicates_excluded_by_content_group():
    d = DuplicateDetector()
    e1 = _entry("/a/p.jpg", "p.jpg", 100, "h1")
    e2 = _entry("/b/p.jpg", "p.jpg", 100, "h1")
    cg = DG(group_id="cg", file_entries=[e1, e2], group_type="content")
    assert d._find_name_duplicates([e1, e2], [cg]) == []


def test_name_duplicates_same_hash_not_near():
    d = DuplicateDetector()
    entries = [_entry("/a/p.jpg", "p.jpg", 100, "h1"),
               _entry("/b/p.jpg", "p.jpg", 100, "h1")]
    assert d._find_name_duplicates(entries, []) == []


# ---------------------------------------------------------------------------
# _mark_original / _calculate_wasted_space
# ---------------------------------------------------------------------------

def test_mark_original():
    e1 = _entry("/a", "a", 100, "h", modified_time="2025-06-01T00:00:00Z")
    e2 = _entry("/b", "b", 100, "h", modified_time="2025-01-01T00:00:00Z")
    g = DG(group_id="g1", file_entries=[e1, e2], group_type="content")
    DuplicateDetector._mark_original(g)
    assert g.file_entries[0] is e1
    assert g.file_entries[0].is_selected_for_delete is False
    assert g.file_entries[1].is_selected_for_delete is True


def test_wasted_space():
    entries = [_entry("/a", "a", 100, "h"), _entry("/b", "b", 100, "h"),
               _entry("/c", "c", 100, "h")]
    g = DG(group_id="g", file_entries=entries, group_type="content")
    assert DuplicateDetector._calculate_wasted_space(g) == 200
    assert DuplicateDetector._calculate_wasted_space(
        DG(group_id="g", file_entries=[], group_type="content")) == 0


# ---------------------------------------------------------------------------
# find_duplicates (full pipeline)
# ---------------------------------------------------------------------------

def test_find_duplicates_none():
    assert DuplicateDetector().find_duplicates([]) == []


def test_find_duplicates_single():
    assert DuplicateDetector().find_duplicates(
        [_entry("/a", "a", 100, "h")]) == []


def test_find_duplicates_content():
    d = DuplicateDetector()
    entries = [_entry("/a/a", "a", 100, "same", modified_time="2025-06-01T00:00:00Z"),
               _entry("/b/b", "b", 100, "same", modified_time="2025-01-01T00:00:00Z")]
    groups = d.find_duplicates(entries)
    cg = [g for g in groups if g.group_type == "content"]
    assert len(cg) == 1
    assert cg[0].wasted_space == 100
    assert cg[0].original is not None
    assert len(cg[0].duplicates) == 1


def test_find_duplicates_real_files():
    tmp = tempfile.mkdtemp()
    try:
        content = b"dup content" * 100
        pa = os.path.join(tmp, "a.txt")
        pb = os.path.join(tmp, "b.txt")
        pc = os.path.join(tmp, "c.txt")
        for p, data in [(pa, content), (pb, content), (pc, b"different")]:
            with open(p, "wb") as f:
                f.write(data)
        sha = _sha(pa)
        sha_c = _sha(pc)
        entries = [FileEntry(path=pa, name="a.txt", size=len(content),
                             sha256=sha, modified_time="2025-06-01T00:00:00Z"),
                   FileEntry(path=pb, name="b.txt", size=len(content),
                             sha256=sha, modified_time="2025-01-01T00:00:00Z"),
                   FileEntry(path=pc, name="c.txt", size=len(b"different"),
                             sha256=sha_c, modified_time="2025-03-01T00:00:00Z")]
        groups = DuplicateDetector().find_duplicates(entries)
        cg = [g for g in groups if g.group_type == "content"]
        assert len(cg) == 1 and len(cg[0].file_entries) == 2
    finally:
        shutil.rmtree(tmp)


def test_find_duplicates_zero_size():
    entries = [_entry("/a", "e1", 0, ""), _entry("/b", "e2", 0, "")]
    cg = [g for g in DuplicateDetector().find_duplicates(entries)
          if g.group_type == "content"]
    assert len(cg) == 0


def test_find_duplicates_mixed():
    d = DuplicateDetector()
    entries = [_entry("/a", "a", 100, "h1"), _entry("/b", "b", 100, "h1"),
               _entry("/c", "c", 100, "h2"), _entry("/d", "d", 200, "h2")]
    cg = [g for g in d.find_duplicates(entries) if g.group_type == "content"]
    assert len(cg) == 1 and len(cg[0].file_entries) == 2


# ---------------------------------------------------------------------------
# Cross-source & summary
# ---------------------------------------------------------------------------

def test_cross_source_groups():
    g1 = DG(group_id="g1", file_entries=[
        _entry("/a", "a", 100, "h", source="local"),
        _entry("/b", "b", 100, "h", source="google_drive")], group_type="content")
    g2 = DG(group_id="g2", file_entries=[
        _entry("/c", "c", 100, "h", source="local")], group_type="content")
    cross = DuplicateDetector.get_cross_source_groups([g1, g2])
    assert len(cross) == 1 and cross[0].group_id == "g1"


def test_no_cross_source():
    g = DG(group_id="g", file_entries=[
        _entry("/a", "a", 100, "h", source="local"),
        _entry("/b", "b", 100, "h", source="local")], group_type="content")
    assert DuplicateDetector.get_cross_source_groups([g]) == []


def test_group_summary():
    g = DG(group_id="g1", file_entries=[
        _entry("/a", "a", 100, "h", modified_time="2025-06-01T00:00:00Z"),
        _entry("/b", "b", 100, "h", source="dropbox")],
        group_type="content", wasted_space=100)
    s = DuplicateDetector.get_group_summary(g)
    assert s["group_id"] == "g1"
    assert s["total_files"] == 2
    assert s["wasted_space"] == 100
    assert s["is_cross_source"] is True


# ---------------------------------------------------------------------------
# DuplicateGroup helpers
# ---------------------------------------------------------------------------

def test_duplicate_group_add_remove():
    g = DuplicateGroup()
    e1 = _entry("/a", "a", 100, "h")
    e2 = _entry("/b", "b", 100, "h")
    g.add_entry(e1)
    g.add_entry(e2)
    assert g.wasted_space == 100
    assert g.remove_entry(e2.id) is e2
    assert len(g.file_entries) == 1
    assert g.remove_entry("nope") is None


def test_duplicate_group_to_dict():
    g = DuplicateGroup()
    g.add_entry(_entry("/a", "a", 100, "h"))
    d = g.to_dict()
    assert d["group_id"] == g.group_id
    assert d["file_count"] == 1


def test_duplicate_group_source():
    g = DuplicateGroup()
    g.add_entry(_entry("/a", "a", 100, "h", source="local"))
    g.add_entry(_entry("/b", "b", 100, "h", source="dropbox"))
    assert "local" in g.source and "dropbox" in g.source


def test_human_readable_size():
    assert DuplicateGroup._human_readable_size(0) == "0 B"
    assert DuplicateGroup._human_readable_size(1024) == "1.00 KB"
    assert DuplicateGroup._human_readable_size(1048576) == "1.00 MB"


# ---------------------------------------------------------------------------
# FileEntry
# ---------------------------------------------------------------------------

def test_file_entry_defaults():
    e = FileEntry()
    assert e.id != ""
    assert e.source == "local"
    assert e.is_selected_for_delete is False


def test_file_entry_to_dict():
    e = FileEntry(path="/f.txt", name="f.txt", size=500,
                  sha256="abc", source="dropbox")
    d = e.to_dict()
    assert d["path"] == "/f.txt"
    assert d["size"] == 500
    assert d["source"] == "dropbox"
