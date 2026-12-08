
import os
import time

import pytest

from opensort.maintenance import (
    audit_storage,
    archive_stem,
    find_archive_pairs,
    save_snapshot,
    load_snapshots,
    human_size,
)


# ==================================================
# Storage accounting
# ==================================================

def test_total_storage(tmp_path):

    (tmp_path / "a.txt").write_bytes(b"123")
    (tmp_path / "b.txt").write_bytes(b"12345")

    report = audit_storage(tmp_path)

    assert report["total_bytes"] == 8
    assert report["files"] == 2


def test_recursive_storage(tmp_path):

    folder = tmp_path / "nested"
    folder.mkdir()

    (folder / "a.txt").write_bytes(b"1234")

    report = audit_storage(tmp_path)

    assert report["total_bytes"] == 4
    assert report["files"] == 1


def test_directory_breakdown(tmp_path):

    first = tmp_path / "first"
    second = tmp_path / "second"

    first.mkdir()
    second.mkdir()

    (first / "a.txt").write_bytes(b"123")
    (second / "b.txt").write_bytes(b"12345")

    report = audit_storage(tmp_path)

    assert report["directory_sizes"] == {
        "second/": 5,
        "first/": 3,
    }


def test_hidden_directory_storage(tmp_path):

    folder = tmp_path / ".cache"
    folder.mkdir()

    (folder / "cached.bin").write_bytes(b"1234")

    report = audit_storage(tmp_path)

    assert report["total_bytes"] == 4
    assert report["directory_sizes"][".cache/"] == 4


def test_loose_files(tmp_path):

    (tmp_path / "loose.txt").write_bytes(b"123")

    report = audit_storage(tmp_path)

    assert report["directory_sizes"]["./"] == 3


# ==================================================
# Large and stale files
# ==================================================

def test_large_file_detection(tmp_path):

    (tmp_path / "small.bin").write_bytes(b"1")
    (tmp_path / "large.bin").write_bytes(b"12345")

    report = audit_storage(
        tmp_path,
        large_bytes=4,
    )

    assert report["large_count"] == 1

    assert report["large_files"][0]["bytes"] == 5


def test_large_file_limit(tmp_path):

    for index in range(1, 11):

        (tmp_path / f"{index}.bin").write_bytes(
            b"x" * index
        )

    report = audit_storage(
        tmp_path,
        large_bytes=1,
        limit=3,
    )

    assert report["large_count"] == 10

    assert [
        entry["bytes"]
        for entry in report["large_files"]
    ] == [10, 9, 8]


def test_stale_file_detection(tmp_path):

    old = tmp_path / "old.txt"
    recent = tmp_path / "recent.txt"

    old.write_bytes(b"old data")
    recent.write_bytes(b"new data")

    now = time.time()
    old_time = now - 100 * 86400

    os.utime(old, (old_time, old_time))

    report = audit_storage(
        tmp_path,
        stale_days=90,
        now=now,
    )

    assert report["stale_count"] == 1
    assert report["stale_bytes"] == 8

    assert report["stale_files"][0]["path"] == str(old)


# ==================================================
# Empty directories and links
# ==================================================

def test_empty_directory_detection(tmp_path):

    empty = tmp_path / "empty"
    empty.mkdir()

    report = audit_storage(tmp_path)

    assert report["empty_count"] == 1

    assert str(empty) in report["empty_directories"]


def test_nonempty_directory(tmp_path):

    folder = tmp_path / "folder"
    folder.mkdir()

    (folder / "file.txt").write_bytes(b"data")

    report = audit_storage(tmp_path)

    assert report["empty_count"] == 0


def test_ignore_symlink_file(tmp_path):

    target = tmp_path / "target.txt"
    target.write_bytes(b"1234")

    (tmp_path / "link.txt").symlink_to(target)

    report = audit_storage(tmp_path)

    assert report["total_bytes"] == 4
    assert report["files"] == 1
    assert report["skipped_links"] == 1


def test_ignore_symlink_directory(tmp_path):

    target = tmp_path / "real"
    target.mkdir()

    (target / "file.txt").write_bytes(b"data")

    (tmp_path / "link").symlink_to(
        target,
        target_is_directory=True,
    )

    report = audit_storage(tmp_path)

    assert report["files"] == 1
    assert report["skipped_links"] == 1


def test_symlink_only_directory_not_empty(tmp_path):

    folder = tmp_path / "folder"
    folder.mkdir()

    (folder / "link").symlink_to(
        tmp_path / "nonexistent"
    )

    report = audit_storage(tmp_path)

    assert report["empty_count"] == 0


# ==================================================
# Extracted archive detection
# ==================================================

@pytest.mark.parametrize(
    "filename, expected",
    [
        ("project.zip", "project"),
        ("project.tar.gz", "project"),
        ("project.tar.xz", "project"),
        ("project.7z", "project"),
        ("project.ZIP", "project"),
        ("document.pdf", None),
    ],
)
def test_archive_stem(filename, expected):

    assert archive_stem(filename) == expected


def test_archive_pair(tmp_path):

    archive = tmp_path / "project.zip"
    archive.write_bytes(b"archive")

    extracted = tmp_path / "project"
    extracted.mkdir()

    pairs = find_archive_pairs(tmp_path)

    assert len(pairs) == 1

    assert pairs[0]["archive"] == str(archive)
    assert pairs[0]["directory"] == str(extracted)


def test_sorted_archive_pair(tmp_path):

    archives = tmp_path / "Archives"
    archives.mkdir()

    archive = archives / "project.zip"
    archive.write_bytes(b"archive")

    extracted = tmp_path / "project"
    extracted.mkdir()

    pairs = find_archive_pairs(tmp_path)

    assert len(pairs) == 1

    assert pairs[0]["archive"] == str(archive)
    assert pairs[0]["directory"] == str(extracted)


def test_archive_without_extraction(tmp_path):

    (tmp_path / "project.zip").write_bytes(
        b"archive"
    )

    assert find_archive_pairs(tmp_path) == []


# ==================================================
# Historical snapshots
# ==================================================

def test_save_snapshot(tmp_path):

    root = tmp_path / "Downloads"
    root.mkdir()

    (root / "test.pdf").write_bytes(b"data")

    report = audit_storage(root)

    state = tmp_path / "state"

    snapshot = save_snapshot(
        report,
        state_directory=state,
    )

    assert snapshot.exists()

    assert (
        snapshot.stat().st_mode & 0o777
    ) == 0o600


def test_load_snapshots(tmp_path):

    root = tmp_path / "Downloads"
    root.mkdir()

    state = tmp_path / "state"

    report = audit_storage(root)

    save_snapshot(
        report,
        state_directory=state,
    )

    (root / "test.pdf").write_bytes(b"1234")

    save_snapshot(
        audit_storage(root),
        state_directory=state,
    )

    snapshots = load_snapshots(state)

    assert len(snapshots) == 2

    assert snapshots[0]["total_bytes"] == 0
    assert snapshots[1]["total_bytes"] == 4


def test_empty_snapshot_history(tmp_path):

    assert load_snapshots(tmp_path) == []


# ==================================================
# Validation and safety
# ==================================================

def test_missing_directory(tmp_path):

    with pytest.raises(ValueError):

        audit_storage(tmp_path / "missing")


def test_invalid_limit(tmp_path):

    with pytest.raises(ValueError):

        audit_storage(tmp_path, limit=0)


def test_read_only_audit(tmp_path):

    path = tmp_path / "document.pdf"
    path.write_bytes(b"important data")

    before = path.stat()

    audit_storage(tmp_path)

    after = path.stat()

    assert path.read_bytes() == b"important data"
    assert before.st_ino == after.st_ino
    assert before.st_mtime_ns == after.st_mtime_ns


def test_human_size():

    assert human_size(1024) == "1.0 KiB"
    assert human_size(1024 ** 2) == "1.0 MiB"
    assert human_size(1024 ** 3) == "1.0 GiB"
