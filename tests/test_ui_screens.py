
import asyncio
import json

from pathlib import Path

import pytest

from opensort.mover import session_lock
from opensort.planner import SortOperation

from opensort.ui.config_editor import (
    read_local_config,
    validate_edit,
    save_local_config,
)

from opensort.ui.commands import CommandResult


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def local_config(tmp_path):

    config = tmp_path / "local.json"

    raw = json.loads(
        (ROOT / "config/default.json").read_text()
    )

    downloads = tmp_path / "Downloads"
    downloads.mkdir()

    raw["source"] = str(downloads)

    raw["settings"][
        "minimum_file_age_seconds"
    ] = 0

    config.write_text(
        json.dumps(raw, indent=4)
    )

    return config


@pytest.fixture
def state(tmp_path):

    return tmp_path / "state"


def edit_config(path, update):

    raw = json.loads(path.read_text())

    update(raw)

    return json.dumps(raw, indent=4)


# ==================================================
# Configuration validation
# ==================================================

def test_read_local_config(local_config):

    assert read_local_config(
        local_config
    ) == local_config.read_bytes()


def test_valid_category_edit(local_config):

    text = edit_config(
        local_config,
        lambda raw: raw["categories"].update({
            "Custom": [".custom"],
        }),
    )

    payload = validate_edit(
        text,
        local_config.read_bytes(),
    )

    assert json.loads(payload)[
        "categories"
    ]["Custom"] == [".custom"]


def test_valid_contextual_rule(local_config):

    text = edit_config(
        local_config,
        lambda raw: raw["contextual_rules"].append({
            "pattern": "example*",
            "extensions": [".pdf"],
            "destination": "Documents/Example",
        }),
    )

    payload = validate_edit(
        text,
        local_config.read_bytes(),
    )

    assert len(
        json.loads(payload)["contextual_rules"]
    ) == 1


def test_invalid_json(local_config):

    with pytest.raises(ValueError):

        validate_edit(
            "{invalid json",
            local_config.read_bytes(),
        )


def test_duplicate_json_key(local_config):

    with pytest.raises(ValueError):

        validate_edit(
            '{"fallback":"A","fallback":"B"}',
            local_config.read_bytes(),
        )


def test_duplicate_extension(local_config):

    text = edit_config(
        local_config,
        lambda raw: raw["categories"].update({
            "Custom": [".pdf"],
        }),
    )

    with pytest.raises(ValueError):

        validate_edit(
            text,
            local_config.read_bytes(),
        )


def test_unsafe_contextual_destination(local_config):

    text = edit_config(
        local_config,
        lambda raw: raw["contextual_rules"].append({
            "pattern": "*.pdf",
            "destination": "../outside",
        }),
    )

    with pytest.raises(ValueError):

        validate_edit(
            text,
            local_config.read_bytes(),
        )


def test_source_cannot_be_changed(local_config):

    text = edit_config(
        local_config,
        lambda raw: raw.update({
            "source": "/tmp",
        }),
    )

    with pytest.raises(ValueError):

        validate_edit(
            text,
            local_config.read_bytes(),
        )


@pytest.mark.parametrize(
    "setting",
    [
        "overwrite",
        "automatic_deletion",
        "ignore_symlinks",
        "ignore_empty_files",
    ],
)
def test_protected_settings(local_config, setting):

    def update(raw):

        raw["settings"][setting] = (
            not raw["settings"][setting]
        )

    text = edit_config(
        local_config,
        update,
    )

    with pytest.raises(ValueError):

        validate_edit(
            text,
            local_config.read_bytes(),
        )


def test_default_config_cannot_be_edited(tmp_path):

    default = tmp_path / "default.json"
    default.write_text("{}")

    with pytest.raises(ValueError):

        read_local_config(default)


# ==================================================
# Persistent configuration saving
# ==================================================

def test_save_and_backup(local_config, state):

    original = local_config.read_bytes()

    text = edit_config(
        local_config,
        lambda raw: raw.update({
            "fallback": "Unsorted",
        }),
    )

    backup, contents = save_local_config(
        local_config,
        text,
        original,
        state_directory=state,
    )

    assert backup.read_bytes() == original

    assert local_config.read_bytes() == contents

    assert json.loads(contents)[
        "fallback"
    ] == "Unsorted"

    assert backup.stat().st_mode & 0o777 == 0o600

    assert local_config.stat().st_mode & 0o777 == 0o600


def test_invalid_save_preserves_original(
    local_config,
    state,
):

    original = local_config.read_bytes()

    with pytest.raises(ValueError):

        save_local_config(
            local_config,
            "invalid json",
            original,
            state_directory=state,
        )

    assert local_config.read_bytes() == original


def test_external_change_rejected(
    local_config,
    state,
):

    original = local_config.read_bytes()

    text = edit_config(
        local_config,
        lambda raw: raw.update({
            "fallback": "Unsorted",
        }),
    )

    # Simulate another editor changing the config.
    changed = original + b"\n"

    local_config.write_bytes(changed)

    with pytest.raises(RuntimeError):

        save_local_config(
            local_config,
            text,
            original,
            state_directory=state,
        )

    assert local_config.read_bytes() == changed


def test_configuration_symlink_rejected(
    local_config,
    tmp_path,
):

    target = tmp_path / "target.json"

    local_config.rename(target)

    local_config.symlink_to(target)

    with pytest.raises(OSError):

        read_local_config(local_config)


def test_save_rejects_active_movement(
    local_config,
    state,
):

    original = local_config.read_bytes()

    with session_lock(state):

        with pytest.raises(RuntimeError):

            save_local_config(
                local_config,
                original.decode(),
                original,
                state_directory=state,
            )

    assert local_config.read_bytes() == original


def test_no_temporary_files_left(
    local_config,
    state,
):

    original = local_config.read_bytes()

    save_local_config(
        local_config,
        original.decode(),
        original,
        state_directory=state,
    )

    assert not list(
        local_config.parent.glob(".local-*.tmp")
    )


# ==================================================
# Sorting filters
# ==================================================

@pytest.mark.parametrize(
    "selected, expected",
    [
        ("ALL", 3),
        ("READY", 1),
        ("BLOCKED", 1),
        ("SKIP", 1),
    ],
)
def test_sort_filters(selected, expected):

    pytest.importorskip("textual")

    from opensort.ui.sort_screen import (
        filter_operations,
    )

    operations = [

        SortOperation(
            source=Path(f"/tmp/{status}.pdf"),
            destination=None,
            size=100,
            category="Documents",
            status=status,
            reason="Test operation",
        )

        for status in (
            "READY",
            "BLOCKED",
            "SKIP",
        )
    ]

    result = filter_operations(
        operations,
        selected,
    )

    assert len(result) == expected

    if selected != "ALL":

        assert result[0].status == selected


# ==================================================
# Textual integration
# ==================================================

async def fake_command(command):

    return CommandResult(
        returncode=0,
        output="Test dashboard",
    )


def test_sort_inspector(
    local_config,
    monkeypatch,
):

    pytest.importorskip("textual")

    from textual.widgets import DataTable

    from opensort.ui.app import OpenSortApp

    from opensort.ui.sort_screen import (
        SortPlanScreen,
    )

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    source = Path(
        json.loads(
            local_config.read_text()
        )["source"]
    )

    sample = source / "sample.pdf"

    sample.write_bytes(b"test content")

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

            assert isinstance(
                app.screen,
                SortPlanScreen,
            )

            table = app.screen.query_one(
                "#sort-table",
                DataTable,
            )

            assert table.row_count == 1

            assert sample.exists()

            await pilot.press("escape")
            await pilot.pause()

            assert not isinstance(
                app.screen,
                SortPlanScreen,
            )

    asyncio.run(scenario())


def test_configuration_screen(
    local_config,
    monkeypatch,
):

    pytest.importorskip("textual")

    from textual.widgets import TextArea

    from opensort.ui.app import OpenSortApp

    from opensort.ui.config_screen import (
        ConfigScreen,
    )

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    async def scenario():

        app = OpenSortApp(config=local_config)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            await pilot.press("f3")
            await pilot.pause()

            assert isinstance(
                app.screen,
                ConfigScreen,
            )

            editor = app.screen.query_one(
                "#config-text",
                TextArea,
            )

            assert json.loads(editor.text)[
                "version"
            ] == 1

            assert not editor.read_only

    asyncio.run(scenario())


def test_configuration_screen_save(
    local_config,
    tmp_path,
    monkeypatch,
):

    pytest.importorskip("textual")

    from textual.widgets import TextArea

    from opensort.ui.app import OpenSortApp

    monkeypatch.setattr(
        "opensort.ui.app.run_command",
        fake_command,
    )

    monkeypatch.setenv(
        "XDG_STATE_HOME",
        str(tmp_path / "xdg-state"),
    )

    async def scenario():

        app = OpenSortApp(config=local_config)

        async with app.run_test(
            size=(120, 40)
        ) as pilot:

            await app.workers.wait_for_complete()
            await pilot.pause()

            await pilot.press("f3")
            await pilot.pause()

            editor = app.screen.query_one(
                "#config-text",
                TextArea,
            )

            raw = json.loads(editor.text)

            raw["fallback"] = "Unsorted"

            editor.load_text(
                json.dumps(raw)
            )

            await pilot.click("#config-save")
            await pilot.pause()

            assert json.loads(
                local_config.read_text()
            )["fallback"] == "Unsorted"

    asyncio.run(scenario())

    backups = (
        tmp_path
        / "xdg-state"
        / "opensort"
        / "config-backups"
    )

    assert len(list(backups.glob("*.json"))) == 1
