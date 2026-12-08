
import asyncio
import sys

from pathlib import Path

import pytest

from opensort.ui.commands import (
    MENU,
    CommandResult,
    build_command,
    run_command,
)


CONFIG = Path("/tmp/opensort-config.json")


# ==================================================
# Command construction
# ==================================================

@pytest.mark.parametrize(
    "label, action",
    MENU,
)
def test_ui_commands_are_read_only(label, action):

    command = build_command(
        action,
        config=CONFIG,
        path="/tmp/test",
        extracted="/tmp/extracted",
    )

    assert "--apply" not in command
    assert "--save" not in command
    assert "--empty" not in command


def test_sort_configuration():

    command = build_command(
        "sort",
        config=CONFIG,
    )

    assert command == [
        sys.executable,
        "-m",
        "opensort",
        "sort",
        f"--config={CONFIG}",
    ]


def test_path_with_spaces():

    command = build_command(
        "duplicates",
        config=CONFIG,
        path="/tmp/My Documents",
    )

    assert (
        "--path=/tmp/My Documents"
        in command
    )


def test_shell_characters_are_literal():

    path = "/tmp/test; echo unsafe"

    command = build_command(
        "audit",
        config=CONFIG,
        path=path,
    )

    assert f"--path={path}" in command


def test_unsupported_action():

    with pytest.raises(ValueError):

        build_command(
            "delete",
            config=CONFIG,
        )


def test_empty_path_rejected():

    with pytest.raises(ValueError):

        build_command(
            "duplicates",
            config=CONFIG,
            path="",
        )


def test_archive_requires_extracted_path():

    with pytest.raises(ValueError):

        build_command(
            "archive",
            config=CONFIG,
            path="/tmp/archive.zip",
            extracted="",
        )


def test_undo_is_preview_only():

    command = build_command(
        "undo",
        config=CONFIG,
    )

    assert command[-2:] == [
        "undo",
        "--last",
    ]


# ==================================================
# Asynchronous command execution
# ==================================================

def test_command_output():

    result = asyncio.run(
        run_command([
            sys.executable,
            "-c",
            "print('test output')",
        ])
    )

    assert result.returncode == 0
    assert "test output" in result.output


def test_command_failure():

    result = asyncio.run(
        run_command([
            sys.executable,
            "-c",
            "raise SystemExit(2)",
        ])
    )

    assert result.returncode == 2


def test_command_timeout():

    with pytest.raises(asyncio.TimeoutError):

        asyncio.run(
            run_command(
                [
                    sys.executable,
                    "-c",
                    "import time; time.sleep(10)",
                ],
                timeout=0.1,
            )
        )


# ==================================================
# Headless Textual interface
# ==================================================

def test_app_mount(monkeypatch):

    pytest.importorskip("textual")

    from opensort.ui.app import OpenSortApp

    async def fake_command(command):

        return CommandResult(
            returncode=0,
            output="Test dashboard",
        )

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    async def scenario():

        app = OpenSortApp(config=CONFIG)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            assert app.selected_action == "dashboard"
            assert not app.busy

            assert app.query_one("#menu")
            assert app.query_one("#results")
            assert app.query_one("#status")

    asyncio.run(scenario())


def test_keyboard_navigation(monkeypatch):

    pytest.importorskip("textual")

    from textual.widgets import OptionList

    from opensort.ui.app import OpenSortApp

    async def fake_command(command):

        return CommandResult(
            returncode=0,
            output="Test results",
        )

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    async def scenario():

        app = OpenSortApp(config=CONFIG)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            menu = app.query_one(
                "#menu", OptionList
            )

            menu.focus()
            menu.highlighted = 0

            await pilot.press("down", "enter")

            await app.workers.wait_for_complete()
            await pilot.pause()

            assert app.selected_action == "sort"

    asyncio.run(scenario())
