
import json

from dataclasses import replace
from pathlib import Path

import pytest

from opensort.config import load_config
from opensort.duplicates import find_duplicates
from opensort.history import load_sessions
from opensort.mover import apply_plan
from opensort.planner import build_plan
from opensort.undo import (
    build_undo_plan,
    execute_undo,
)


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config(tmp_path):

    source = tmp_path / "Downloads"
    source.mkdir()

    base = load_config(
        ROOT / "config/default.json"
    )

    return replace(
        base,
        source=source,
        settings={
            **base.settings,
            "minimum_file_age_seconds": 0,
        },
    )


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def perform_sort(config, state):

    return apply_plan(
        config,
        build_plan(config),
        state_directory=state,
    )


# ==================================================
# Duplicate detection
# ==================================================

def test_duplicate_detection(tmp_path):

    (tmp_path / "a.pdf").write_bytes(b"identical")
    (tmp_path / "b.pdf").write_bytes(b"identical")

    report = find_duplicates(tmp_path)

    assert len(report.groups) == 1
    assert len(report.groups[0].files) == 2
    assert report.redundant_bytes == 9


def test_same_size_different_content(tmp_path):

    (tmp_path / "a.txt").write_bytes(b"123")
    (tmp_path / "b.txt").write_bytes(b"456")

    report = find_duplicates(tmp_path)

    assert report.hashed == 2
    assert len(report.groups) == 0


def test_unique_sizes_not_hashed(tmp_path):

    (tmp_path / "a.txt").write_bytes(b"1")
    (tmp_path / "b.txt").write_bytes(b"123")

    report = find_duplicates(tmp_path)

    assert report.scanned == 2
    assert report.hashed == 0


def test_three_duplicates(tmp_path):

    for name in ("a", "b", "c"):

        (tmp_path / name).write_bytes(b"1234")

    report = find_duplicates(tmp_path)

    assert len(report.groups) == 1
    assert report.redundant_bytes == 8


def test_recursive_duplicates(tmp_path):

    folder = tmp_path / "nested"
    folder.mkdir()

    (tmp_path / "a.txt").write_bytes(b"test")
    (folder / "b.txt").write_bytes(b"test")

    report = find_duplicates(tmp_path)

    assert len(report.groups) == 1


def test_top_level_only(tmp_path):

    folder = tmp_path / "nested"
    folder.mkdir()

    (tmp_path / "a.txt").write_bytes(b"test")
    (folder / "b.txt").write_bytes(b"test")

    report = find_duplicates(
        tmp_path,
        recursive=False,
    )

    assert len(report.groups) == 0


def test_ignore_hidden_directories(tmp_path):

    folder = tmp_path / ".git"
    folder.mkdir()

    (tmp_path / "a.txt").write_bytes(b"test")
    (folder / "b.txt").write_bytes(b"test")

    report = find_duplicates(tmp_path)

    assert len(report.groups) == 0


def test_ignore_symlinks(tmp_path):

    source = tmp_path / "a.txt"
    source.write_bytes(b"test")

    (tmp_path / "b.txt").symlink_to(source)

    report = find_duplicates(tmp_path)

    assert report.scanned == 1
    assert len(report.groups) == 0


def test_ignore_hardlinks(tmp_path):

    source = tmp_path / "a.txt"
    source.write_bytes(b"test")

    (tmp_path / "b.txt").hardlink_to(source)

    report = find_duplicates(tmp_path)

    assert len(report.groups) == 0


def test_ignore_empty_files(tmp_path):

    (tmp_path / "a.txt").touch()
    (tmp_path / "b.txt").touch()

    report = find_duplicates(tmp_path)

    assert report.scanned == 0
    assert len(report.groups) == 0


def test_ignore_partial_downloads(tmp_path):

    (tmp_path / "a.pdf.part").write_bytes(b"test")
    (tmp_path / "b.pdf.part").write_bytes(b"test")

    report = find_duplicates(tmp_path)

    assert report.scanned == 0


def test_duplicate_scan_is_read_only(tmp_path):

    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"

    a.write_bytes(b"identical")
    b.write_bytes(b"identical")

    find_duplicates(tmp_path)

    assert a.read_bytes() == b"identical"
    assert b.read_bytes() == b"identical"


# ==================================================
# History
# ==================================================

def test_empty_history(state):

    assert load_sessions(state) == []


def test_sort_history(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    perform_sort(config, state)

    sessions = load_sessions(state)

    assert len(sessions) == 1
    assert sessions[0].action == "sort"
    assert sessions[0].moved == 1
    assert sessions[0].bytes_moved == 4
    assert not sessions[0].interrupted


def test_post_move_fingerprint(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    perform_sort(config, state)

    session = load_sessions(state)[0]

    event = session.completed[0]

    assert "post_identity" in event

    assert (
        event["identity"][:5]
        == event["post_identity"][:5]
    )


# ==================================================
# Undo
# ==================================================

def test_undo_preview(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"data")

    perform_sort(config, state)

    _, operations = build_undo_plan(state)

    assert len(operations) == 1
    assert operations[0].status == "READY"

    assert not source.exists()
    assert operations[0].current.exists()


def test_successful_undo(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"data")

    perform_sort(config, state)

    restored, failed, journal = execute_undo(state)

    assert restored == 1
    assert failed == 0
    assert journal.exists()

    assert source.read_bytes() == b"data"

    assert not (
        config.source / "Documents/test.pdf"
    ).exists()


def test_undo_preserves_inode(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"data")

    inode = source.stat().st_ino

    perform_sort(config, state)
    execute_undo(state)

    assert source.stat().st_ino == inode


def test_undo_multiple_files(config, state):

    for name in ("a.pdf", "b.png", "c.zip"):

        (config.source / name).write_bytes(b"data")

    perform_sort(config, state)

    restored, failed, _ = execute_undo(state)

    assert restored == 3
    assert failed == 0


def test_undo_collision(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"original")

    perform_sort(config, state)

    source.write_bytes(b"new file")

    restored, failed, _ = execute_undo(state)

    assert restored == 0
    assert failed == 1

    assert source.read_bytes() == b"new file"

    destination = (
        config.source / "Documents/test.pdf"
    )

    assert destination.read_bytes() == b"original"


def test_undo_modified_file(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"original")

    perform_sort(config, state)

    destination = (
        config.source / "Documents/test.pdf"
    )

    destination.write_bytes(b"modified")

    restored, failed, _ = execute_undo(state)

    assert restored == 0
    assert failed == 1

    assert destination.read_bytes() == b"modified"


def test_undo_missing_file(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    perform_sort(config, state)

    destination = (
        config.source / "Documents/test.pdf"
    )

    destination.unlink()

    restored, failed, _ = execute_undo(state)

    assert restored == 0
    assert failed == 1


def test_repeated_undo(config, state):

    source = config.source / "test.pdf"
    source.write_bytes(b"data")

    perform_sort(config, state)

    first = execute_undo(state)
    second = execute_undo(state)

    assert first[0] == 1
    assert second[0] == 0
    assert second[1] == 0

    assert source.exists()


def test_undo_history(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    perform_sort(config, state)
    execute_undo(state)

    sessions = load_sessions(state)

    assert len(sessions) == 2

    assert sessions[0].action == "sort"
    assert sessions[1].action == "undo"

    assert sessions[1].moved == 1


def test_legacy_journal_blocks_undo(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    report = perform_sort(config, state)

    events = [
        json.loads(line)
        for line in report.journal.read_text().splitlines()
    ]

    for event in events:
        event.pop("post_identity", None)

    report.journal.write_text(
        "\n".join(
            json.dumps(event)
            for event in events
        ) + "\n"
    )

    _, operations = build_undo_plan(state)

    assert operations[0].status == "BLOCKED"


def test_interrupted_session_blocks_undo(config, state):

    (config.source / "test.pdf").write_bytes(b"data")

    report = perform_sort(config, state)

    lines = report.journal.read_text().splitlines()

    report.journal.write_text(
        "\n".join(lines[:-1]) + "\n"
    )

    with pytest.raises(RuntimeError):

        execute_undo(state)


def test_missing_session(state):

    with pytest.raises(ValueError):

        build_undo_plan(state)
