
import asyncio
import json

from dataclasses import replace
from pathlib import Path

import pytest

from opensort.ui.execution import (
    create_reviewed_plan,
    execute_reviewed_plan,
)

from opensort.ui.commands import CommandResult

from opensort.mover import session_lock

from opensort.undo import (
    build_undo_plan,
    execute_undo,
)


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def local_config(tmp_path):

    downloads = tmp_path / "Downloads"
    downloads.mkdir()

    raw = json.loads(
        (ROOT / "config/default.json").read_text()
    )

    raw["source"] = str(downloads)
    raw["contextual_rules"] = []

    raw["settings"][
        "minimum_file_age_seconds"
    ] = 0

    path = tmp_path / "local.json"

    path.write_text(
        json.dumps(raw, indent=4)
    )

    return path


@pytest.fixture
def source(local_config):

    return Path(
        json.loads(
            local_config.read_text()
        )["source"]
    )


@pytest.fixture
def state(tmp_path):

    return tmp_path / "state"


def ready_operations(reviewed):

    return tuple(
        operation
        for operation in reviewed.operations
        if operation.ready
    )


# ==================================================
# Reviewed execution
# ==================================================

def test_execute_selected_only(
    local_config,
    source,
    state,
):

    first = source / "a.pdf"
    second = source / "b.pdf"

    first.write_bytes(b"first")
    second.write_bytes(b"second")

    reviewed = create_reviewed_plan(local_config)

    selected = tuple(
        operation
        for operation in ready_operations(reviewed)
        if operation.source == first
    )

    result = execute_reviewed_plan(
        reviewed,
        selected,
        state_directory=state,
    )

    assert result.report.moved == 1
    assert result.report.failed == 0

    assert not first.exists()
    assert second.exists()

    assert (
        source / "Documents/a.pdf"
    ).read_bytes() == b"first"


def test_new_download_not_included(
    local_config,
    source,
    state,
):

    (source / "first.pdf").write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    new = source / "new.pdf"
    new.write_bytes(b"new file")

    result = execute_reviewed_plan(
        reviewed,
        ready_operations(reviewed),
        state_directory=state,
    )

    assert result.report.moved == 1
    assert new.exists()


def test_modified_file_rejects_batch(
    local_config,
    source,
    state,
):

    first = source / "a.pdf"
    second = source / "b.pdf"

    first.write_bytes(b"first")
    second.write_bytes(b"second")

    reviewed = create_reviewed_plan(local_config)

    second.write_bytes(b"modified content")

    with pytest.raises(RuntimeError):

        execute_reviewed_plan(
            reviewed,
            ready_operations(reviewed),
            state_directory=state,
        )

    assert first.exists()
    assert second.exists()

    assert not (source / "Documents").exists()


def test_config_change_rejects_execution(
    local_config,
    source,
    state,
):

    path = source / "test.pdf"
    path.write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    raw = json.loads(local_config.read_text())

    raw["fallback"] = "Unsorted"

    local_config.write_text(json.dumps(raw))

    with pytest.raises(RuntimeError):

        execute_reviewed_plan(
            reviewed,
            ready_operations(reviewed),
            state_directory=state,
        )

    assert path.exists()


def test_collision_rejects_execution(
    local_config,
    source,
    state,
):

    path = source / "test.pdf"
    path.write_bytes(b"original")

    reviewed = create_reviewed_plan(local_config)

    destination = source / "Documents/test.pdf"

    destination.parent.mkdir()
    destination.write_bytes(b"existing")

    with pytest.raises(RuntimeError):

        execute_reviewed_plan(
            reviewed,
            ready_operations(reviewed),
            state_directory=state,
        )

    assert path.read_bytes() == b"original"

    assert destination.read_bytes() == b"existing"


def test_unapproved_destination_rejected(
    local_config,
    source,
    state,
):

    path = source / "test.pdf"
    path.write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    operation = ready_operations(reviewed)[0]

    altered = replace(
        operation,
        destination=source / "Unexpected/test.pdf",
    )

    with pytest.raises(ValueError):

        execute_reviewed_plan(
            reviewed,
            (altered,),
            state_directory=state,
        )

    assert path.exists()


def test_duplicate_selection_rejected(
    local_config,
    source,
    state,
):

    (source / "test.pdf").write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    operation = ready_operations(reviewed)[0]

    with pytest.raises(ValueError):

        execute_reviewed_plan(
            reviewed,
            (operation, operation),
            state_directory=state,
        )


def test_empty_selection_rejected(
    local_config,
    state,
):

    reviewed = create_reviewed_plan(local_config)

    with pytest.raises(ValueError):

        execute_reviewed_plan(
            reviewed,
            (),
            state_directory=state,
        )


def test_active_lock_rejects_execution(
    local_config,
    source,
    state,
):

    path = source / "test.pdf"
    path.write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    with session_lock(state):

        with pytest.raises(RuntimeError):

            execute_reviewed_plan(
                reviewed,
                ready_operations(reviewed),
                state_directory=state,
            )

    assert path.exists()


def test_interrupted_journal_blocks_execution(
    local_config,
    source,
    state,
):

    (source / "first.pdf").write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    result = execute_reviewed_plan(
        reviewed,
        ready_operations(reviewed),
        state_directory=state,
    )

    journal = result.report.journal

    lines = journal.read_text().splitlines()

    journal.write_text(
        "\n".join(lines[:-1]) + "\n"
    )

    second = source / "second.pdf"
    second.write_bytes(b"data")

    reviewed = create_reviewed_plan(local_config)

    with pytest.raises(RuntimeError):

        execute_reviewed_plan(
            reviewed,
            ready_operations(reviewed),
            state_directory=state,
        )

    assert second.exists()


# ==================================================
# Reviewed undo
# ==================================================

def perform_sort(local_config, state):

    reviewed = create_reviewed_plan(local_config)

    return execute_reviewed_plan(
        reviewed,
        ready_operations(reviewed),
        state_directory=state,
    )


def test_reviewed_undo(
    local_config,
    source,
    state,
):

    path = source / "test.pdf"
    path.write_bytes(b"data")

    perform_sort(local_config, state)

    session, operations = build_undo_plan(state)

    restored, failed, _ = execute_undo(
        state,
        expected_session=session.path.name,
        expected_operations=tuple(operations),
    )

    assert restored == 1
    assert failed == 0
    assert path.exists()


def test_undo_rejects_newer_session(
    local_config,
    source,
    state,
):

    (source / "first.pdf").write_bytes(b"first")

    perform_sort(local_config, state)

    session, operations = build_undo_plan(state)

    (source / "second.pdf").write_bytes(b"second")

    perform_sort(local_config, state)

    with pytest.raises(RuntimeError):

        execute_undo(
            state,
            expected_session=session.path.name,
            expected_operations=tuple(operations),
        )

    assert not (source / "first.pdf").exists()

    assert not (source / "second.pdf").exists()


def test_undo_rejects_changed_preview(
    local_config,
    source,
    state,
):

    (source / "test.pdf").write_bytes(b"original")

    perform_sort(local_config, state)

    session, operations = build_undo_plan(state)

    destination = source / "Documents/test.pdf"

    destination.write_bytes(b"modified")

    with pytest.raises(RuntimeError):

        execute_undo(
            state,
            expected_session=session.path.name,
            expected_operations=tuple(operations),
        )

    assert destination.read_bytes() == b"modified"


# ==================================================
# Headless confirmation dialog
# ==================================================

def test_confirmation_defaults_to_cancel():

    pytest.importorskip("textual")

    from textual.app import App
    from opensort.ui.confirm import ConfirmDialog

    async def scenario():

        app = App()

        result = []

        async with app.run_test() as pilot:

            app.push_screen(
                ConfirmDialog("Test", "Confirm?"),
                result.append,
            )

            await pilot.pause()

            await pilot.press("enter")
            await pilot.pause()

            assert result == [False]

    asyncio.run(scenario())


def test_confirmation_approval():

    pytest.importorskip("textual")

    from textual.app import App
    from opensort.ui.confirm import ConfirmDialog

    async def scenario():

        app = App()

        result = []

        async with app.run_test() as pilot:

            app.push_screen(
                ConfirmDialog("Test", "Confirm?"),
                result.append,
            )

            await pilot.pause()

            await pilot.click("#confirm-approve")
            await pilot.pause()

            assert result == [True]

    asyncio.run(scenario())


# ==================================================
# End-to-end sorting interface
# ==================================================

async def fake_command(command):

    return CommandResult(
        returncode=0,
        output="Test dashboard",
    )



def test_ui_selected_sort(
    local_config,
    source,
    tmp_path,
    monkeypatch,
):

    pytest.importorskip("textual")

    from textual.widgets import Button, DataTable

    from opensort.ui.app import OpenSortApp

    from opensort.ui.sort_screen import SortPlanScreen

    from opensort.ui.confirm import ConfirmDialog

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    monkeypatch.setenv(
        "XDG_STATE_HOME",
        str(tmp_path / "xdg-state"),
    )

    first = source / "a.pdf"
    second = source / "b.pdf"

    first.write_bytes(b"first")
    second.write_bytes(b"second")

    async def scenario():

        app = OpenSortApp(config=local_config)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            await pilot.press("f2")
            await pilot.pause()

            await app.workers.wait_for_complete()
            await pilot.pause()

            screen = app.screen

            assert isinstance(
                screen,
                SortPlanScreen,
            )

            # Verify the reviewed plan exists.
            assert screen.reviewed is not None, (
                "Reviewed sorting plan was not created"
            )

            assert not screen.busy

            assert len(screen.operations) == 2

            # Select the first file.
            table = screen.query_one(
                "#sort-table",
                DataTable,
            )

            table.focus()
            table.move_cursor(row=0)

            await pilot.press("enter")
            await pilot.pause()

            assert len(screen.selected_sources) == 1

            assert first in screen.selected_sources

            selected = screen.selected_operations()

            assert len(selected) == 1

            assert selected[0].source == first

            # Verify the Apply button is enabled.
            apply_button = screen.query_one(
                "#sort-apply",
                Button,
            )

            assert not apply_button.disabled, (
                "Apply button is disabled despite "
                "having a valid selection"
            )

            # Open the confirmation using the keyboard.
            apply_button.focus()

            await pilot.press("enter")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfirmDialog,
            ), (
                "Apply selected did not open "
                "the confirmation dialog"
            )

            # Cancel the operation.
            await pilot.click("#confirm-cancel")
            await pilot.pause()

            assert app.screen is screen

            assert first.exists()
            assert second.exists()

            assert not screen.busy

            # Ensure cancellation preserves selection.
            assert first in screen.selected_sources

            # Reopen the confirmation.
            apply_button.focus()

            await pilot.press("enter")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfirmDialog,
            )

            # Approve the movement.
            await pilot.click("#confirm-approve")
            await pilot.pause()

            await app.workers.wait_for_complete()
            await pilot.pause()

            assert not first.exists()

            assert second.exists()

            assert (
                source / "Documents/a.pdf"
            ).read_bytes() == b"first"

            assert not screen.busy

            assert screen.reviewed is None

            assert not screen.selected_sources

    asyncio.run(scenario())


def test_unsaved_config_discard(
    local_config,
    monkeypatch,
):

    pytest.importorskip("textual")

    from opensort.ui.app import OpenSortApp
    from opensort.ui.config_screen import ConfigScreen
    from opensort.ui.confirm import ConfirmDialog

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    original = local_config.read_bytes()

    async def scenario():

        app = OpenSortApp(config=local_config)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            await pilot.press("f3")
            await pilot.pause()

            screen = app.screen

            assert isinstance(screen, ConfigScreen)

            editor = screen.query_one("#config-text")

            raw = json.loads(editor.text)
            raw["fallback"] = "Unsorted"

            editor.load_text(json.dumps(raw))

            await pilot.click("#config-back")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfirmDialog,
            )

            await pilot.click("#confirm-cancel")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfigScreen,
            )

            assert json.loads(editor.text)[
                "fallback"
            ] == "Unsorted"

            await pilot.click("#config-back")
            await pilot.pause()

            await pilot.click("#confirm-approve")
            await pilot.pause()

            assert not isinstance(
                app.screen,
                ConfigScreen,
            )

    asyncio.run(scenario())

    assert local_config.read_bytes() == original
