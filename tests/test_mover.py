
import json
import os

from dataclasses import replace
from pathlib import Path

import pytest

from opensort.config import load_config
from opensort.planner import build_plan
from opensort.mover import (
    apply_plan,
    session_lock,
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


def create_file(config, name, data=b"test content"):

    path = config.source / name
    path.write_bytes(data)

    return path


def execute(config, tmp_path, plan=None):

    if plan is None:
        plan = build_plan(config)

    return apply_plan(
        config,
        plan,
        state_directory=tmp_path / "state",
    )


def read_events(report):

    return [
        json.loads(line)
        for line in report.journal.read_text().splitlines()
    ]


# ==================================================
# Successful movement
# ==================================================

def test_move_file(config, tmp_path):

    source = create_file(config, "test.pdf")

    report = execute(config, tmp_path)

    destination = (
        config.source / "Documents/test.pdf"
    )

    assert report.moved == 1
    assert report.failed == 0

    assert not source.exists()
    assert destination.exists()

    assert destination.read_bytes() == b"test content"


def test_preserve_file_contents(config, tmp_path):

    content = bytes(range(256)) * 100

    create_file(config, "data.bin", content)

    execute(config, tmp_path)

    destination = (
        config.source / "Firmware/data.bin"
    )

    assert destination.read_bytes() == content


def test_preserve_inode(config, tmp_path):

    source = create_file(config, "test.pdf")

    inode = source.stat().st_ino

    execute(config, tmp_path)

    destination = (
        config.source / "Documents/test.pdf"
    )

    assert destination.stat().st_ino == inode


def test_preserve_permissions(config, tmp_path):

    source = create_file(config, "script.py")

    source.chmod(0o750)

    execute(config, tmp_path)

    destination = (
        config.source / "Code/script.py"
    )

    assert (
        destination.stat().st_mode & 0o777
    ) == 0o750


def test_multiple_files(config, tmp_path):

    create_file(config, "document.pdf")
    create_file(config, "image.png")
    create_file(config, "archive.zip")

    report = execute(config, tmp_path)

    assert report.moved == 3
    assert report.failed == 0


def test_unicode_filename(config, tmp_path):

    source = create_file(
        config,
        "Décapsuleur_ouvre_canette.3mf",
    )

    report = execute(config, tmp_path)

    assert report.moved == 1

    assert (
        config.source
        / "Models"
        / source.name
    ).exists()


def test_contextual_movement(config, tmp_path):

    config = replace(
        config,
        contextual_rules=(
            {
                "pattern": "*.pdf",
                "destination": "Education/ECE468",
            },
        ),
    )

    source = create_file(config, "HW1.pdf")

    plan = build_plan(
        config,
        home=tmp_path,
    )

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 1
    assert not source.exists()

    assert (
        tmp_path / "Education/ECE468/HW1.pdf"
    ).exists()


# ==================================================
# Safety
# ==================================================

def test_skip_existing_destination(config, tmp_path):

    source = create_file(config, "test.pdf")

    folder = config.source / "Documents"
    folder.mkdir()

    destination = folder / "test.pdf"
    destination.write_bytes(b"existing")

    report = execute(config, tmp_path)

    assert report.moved == 0
    assert source.exists()

    assert destination.read_bytes() == b"existing"


def test_collision_after_planning(config, tmp_path):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    folder = config.source / "Documents"
    folder.mkdir()

    destination = folder / "test.pdf"
    destination.write_bytes(b"existing")

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 0
    assert report.failed == 1

    assert source.exists()

    assert destination.read_bytes() == b"existing"


def test_source_changed_after_planning(
    config,
    tmp_path,
):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    source.write_bytes(b"modified content")

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 0
    assert report.failed == 1
    assert source.exists()


def test_source_replaced_after_planning(
    config,
    tmp_path,
):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    source.unlink()

    source.write_bytes(b"replacement")

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 0
    assert report.failed == 1
    assert source.exists()


def test_destination_symlink_after_planning(
    config,
    tmp_path,
):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    outside = tmp_path / "outside"
    outside.mkdir()

    (config.source / "Documents").symlink_to(
        outside,
        target_is_directory=True,
    )

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 0
    assert report.failed == 1
    assert source.exists()

    assert not (outside / "test.pdf").exists()


def test_skip_partial_download(config, tmp_path):

    source = create_file(
        config,
        "test.pdf.crdownload",
    )

    report = execute(config, tmp_path)

    assert report.moved == 0
    assert source.exists()


def test_skip_empty_file(config, tmp_path):

    source = create_file(
        config,
        "empty.pdf",
        b"",
    )

    report = execute(config, tmp_path)

    assert report.moved == 0
    assert source.exists()


def test_skip_directories(config, tmp_path):

    folder = config.source / "extracted"
    folder.mkdir()

    report = execute(config, tmp_path)

    assert report.moved == 0
    assert folder.exists()


def test_new_partial_companion(config, tmp_path):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    create_file(config, "test.pdf.part")

    report = execute(
        config,
        tmp_path,
        plan,
    )

    assert report.moved == 0
    assert report.failed == 1
    assert source.exists()


# ==================================================
# Journal
# ==================================================

def test_journal_created(config, tmp_path):

    create_file(config, "test.pdf")

    report = execute(config, tmp_path)

    assert report.journal.exists()


def test_journal_event_order(config, tmp_path):

    create_file(config, "test.pdf")

    report = execute(config, tmp_path)

    events = read_events(report)

    assert [
        event["event"] for event in events
    ] == [
        "session_started",
        "pending",
        "completed",
        "session_completed",
    ]


def test_journal_operation_identity(
    config,
    tmp_path,
):

    source = create_file(config, "test.pdf")

    report = execute(config, tmp_path)

    events = read_events(report)

    pending = events[1]
    completed = events[2]

    assert (
        pending["operation_id"]
        == completed["operation_id"]
    )

    assert pending["source"] == str(source)

    assert completed["destination"] == str(
        config.source / "Documents/test.pdf"
    )


def test_failed_operation_logged(config, tmp_path):

    source = create_file(config, "test.pdf")

    plan = build_plan(config)

    source.unlink()

    report = execute(
        config,
        tmp_path,
        plan,
    )

    events = read_events(report)

    assert report.failed == 1

    assert any(
        event["event"] == "failed"
        for event in events
    )


def test_journal_private_permissions(
    config,
    tmp_path,
):

    create_file(config, "test.pdf")

    report = execute(config, tmp_path)

    assert (
        report.journal.stat().st_mode & 0o777
    ) == 0o600


# ==================================================
# Concurrent execution protection
# ==================================================

def test_session_lock(tmp_path):

    state = tmp_path / "state"

    with session_lock(state):

        with pytest.raises(RuntimeError):

            with session_lock(state):
                pass


def test_session_lock_released(tmp_path):

    state = tmp_path / "state"

    with session_lock(state):
        pass

    with session_lock(state):
        pass


# ==================================================
# Repeated execution
# ==================================================

def test_repeated_execution(config, tmp_path):

    create_file(config, "test.pdf")

    first = execute(config, tmp_path)
    second = execute(config, tmp_path)

    assert first.moved == 1
    assert second.moved == 0

    assert (
        config.source / "Documents/test.pdf"
    ).exists()
