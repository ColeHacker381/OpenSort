
import json

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from opensort.config import load_config
from opensort.mover import apply_plan
from opensort.planner import build_plan
from opensort.undo import execute_undo
from opensort.watcher import (
    get_undo_cooldowns,
    watch_once,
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


def create_file(config, name, data=b"content"):

    path = config.source / name
    path.write_bytes(data)

    return path


def no_wait(seconds):
    pass


# ==================================================
# Watcher behavior
# ==================================================

def test_watcher_dry_run(config, state):

    source = create_file(config, "test.pdf")

    result = watch_once(
        config,
        state_directory=state,
        wait=no_wait,
    )

    assert result == 0
    assert source.exists()

    assert not (
        config.source / "Documents/test.pdf"
    ).exists()


def test_watcher_moves_stable_file(config, state):

    source = create_file(config, "test.pdf")

    result = watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=no_wait,
    )

    assert result == 0
    assert not source.exists()

    assert (
        config.source / "Documents/test.pdf"
    ).exists()


def test_watcher_skips_modified_file(config, state):

    source = create_file(config, "test.pdf")

    def modify(seconds):
        source.write_bytes(b"modified content")

    watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=modify,
    )

    assert source.exists()

    assert source.read_bytes() == b"modified content"


def test_watcher_defers_new_file(config, state):

    create_file(config, "first.pdf")

    def new_download(seconds):
        create_file(config, "second.pdf")

    watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=new_download,
    )

    assert (
        config.source / "Documents/first.pdf"
    ).exists()

    assert (
        config.source / "second.pdf"
    ).exists()


def test_watcher_skips_disappeared_file(config, state):

    source = create_file(config, "test.pdf")

    def disappear(seconds):
        source.unlink()

    result = watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=disappear,
    )

    assert result == 0


def test_watcher_rejects_new_collision(config, state):

    source = create_file(config, "test.pdf")

    def collision(seconds):

        destination = (
            config.source / "Documents/test.pdf"
        )

        destination.parent.mkdir()

        destination.write_bytes(b"existing")

    watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=collision,
    )

    assert source.exists()

    assert (
        config.source / "Documents/test.pdf"
    ).read_bytes() == b"existing"


def test_watcher_empty_directory(config, state):

    def unexpected_wait(seconds):
        pytest.fail(
            "Watcher should not wait without candidates"
        )

    result = watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=unexpected_wait,
    )

    assert result == 0


def test_watcher_skips_partial_download(config, state):

    source = create_file(
        config,
        "test.pdf.crdownload",
    )

    watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=no_wait,
    )

    assert source.exists()


# ==================================================
# Undo cooldown
# ==================================================

def test_watcher_respects_undo_cooldown(config, state):

    source = create_file(config, "test.pdf")

    apply_plan(
        config,
        build_plan(config),
        state_directory=state,
    )

    restored, failed, _ = execute_undo(state)

    assert restored == 1
    assert failed == 0

    watch_once(
        config,
        apply=True,
        state_directory=state,
        wait=no_wait,
    )

    assert source.exists()


def test_undo_cooldown_expiration(config, state):

    source = create_file(config, "test.pdf")

    apply_plan(
        config,
        build_plan(config),
        state_directory=state,
    )

    execute_undo(state)

    future = (
        datetime.now(timezone.utc)
        + timedelta(hours=25)
    )

    protected = get_undo_cooldowns(
        state,
        now=future,
    )

    assert source not in protected


def test_undo_cooldown_active(config, state):

    source = create_file(config, "test.pdf")

    apply_plan(
        config,
        build_plan(config),
        state_directory=state,
    )

    execute_undo(state)

    protected = get_undo_cooldowns(state)

    assert source in protected


# ==================================================
# Interrupted journal protection
# ==================================================

def test_watcher_rejects_interrupted_session(
    config,
    state,
):

    create_file(config, "first.pdf")

    report = apply_plan(
        config,
        build_plan(config),
        state_directory=state,
    )

    lines = report.journal.read_text().splitlines()

    # Simulate an interrupted sorting session.

    report.journal.write_text(
        "\n".join(lines[:-1]) + "\n"
    )

    source = create_file(config, "second.pdf")

    with pytest.raises(RuntimeError):

        watch_once(
            config,
            apply=True,
            state_directory=state,
            wait=no_wait,
        )

    assert source.exists()


def test_watcher_ignores_malformed_journal_by_stopping(
    config,
    state,
):

    source = create_file(config, "test.pdf")

    journals = state / "journals"
    journals.mkdir(parents=True)

    (journals / "sort_invalid.jsonl").write_text(
        "{invalid json"
    )

    with pytest.raises(json.JSONDecodeError):

        watch_once(
            config,
            apply=True,
            state_directory=state,
            wait=no_wait,
        )

    assert source.exists()
