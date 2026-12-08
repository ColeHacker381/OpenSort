
import json

from pathlib import Path
from types import SimpleNamespace

import pytest

from opensort import paths
from opensort import cli

from opensort.config import load_config
from opensort.classifier import Classifier
from opensort.mover import session_lock


ROOT = Path(__file__).resolve().parents[1]


# ================================================
# Installation paths
# ================================================

@pytest.mark.parametrize(
    "variable, function, suffix",
    [
        ("XDG_CONFIG_HOME", paths.config_directory, "opensort"),
        ("XDG_STATE_HOME", paths.state_directory, "opensort"),
        ("XDG_DATA_HOME", paths.data_directory, "opensort"),
        (
            "XDG_CONFIG_HOME",
            paths.systemd_user_directory,
            "systemd/user",
        ),
    ],
)
def test_xdg_paths(
    tmp_path,
    monkeypatch,
    variable,
    function,
    suffix,
):

    monkeypatch.setenv(variable, str(tmp_path))

    assert function() == tmp_path / suffix


def test_relative_xdg_path_ignored(
    monkeypatch,
):

    monkeypatch.setenv(
        "XDG_CONFIG_HOME",
        "relative/path",
    )

    assert paths.config_directory() == (
        Path.home() / ".config/opensort"
    )


# ================================================
# Configuration discovery
# ================================================

def test_personal_configuration_priority(
    tmp_path,
    monkeypatch,
):

    monkeypatch.setenv(
        "XDG_CONFIG_HOME",
        str(tmp_path),
    )

    personal = paths.personal_config_path()

    personal.parent.mkdir(parents=True)

    personal.write_text("{}")

    assert paths.default_config_path() == personal


def test_legacy_configuration(
    tmp_path,
    monkeypatch,
):

    monkeypatch.setenv(
        "XDG_CONFIG_HOME",
        str(tmp_path / "xdg-config"),
    )

    repository = tmp_path / "repository"

    package = repository / "opensort"

    package.mkdir(parents=True)

    monkeypatch.setattr(
        paths,
        "PACKAGE_DIRECTORY",
        package,
    )

    (repository / "pyproject.toml").touch()

    legacy = repository / "config/local.json"

    legacy.parent.mkdir()

    legacy.write_text("{}")

    assert paths.default_config_path() == legacy


def test_bundled_configuration_fallback(
    tmp_path,
    monkeypatch,
):

    monkeypatch.setenv(
        "XDG_CONFIG_HOME",
        str(tmp_path / "xdg-config"),
    )

    package = tmp_path / "installed/opensort"

    monkeypatch.setattr(
        paths,
        "PACKAGE_DIRECTORY",
        package,
    )

    assert paths.default_config_path() == (
        package / "resources/default.json"
    )


def test_bundled_configuration_valid():

    config = load_config(
        paths.bundled_config_path()
    )

    Classifier(config)

    assert config.version == 1


def test_bundled_configuration_synchronized():

    development = json.loads(
        (ROOT / "config/default.json").read_text()
    )

    bundled = json.loads(
        paths.bundled_config_path().read_text()
    )

    assert development == bundled


def test_bundled_ui_styles():

    stylesheet = (
        paths.PACKAGE_DIRECTORY
        / "ui"
        / "styles.tcss"
    )

    assert stylesheet.is_file()


# ================================================
# Watcher concurrency
# ================================================

def test_watcher_loads_config_under_lock(
    tmp_path,
    monkeypatch,
):

    state = tmp_path / "state"

    sentinel = object()

    monkeypatch.setattr(
        cli,
        "default_state_directory",
        lambda: state,
    )

    def fake_load_config(path):

        # Acquiring the same lock again must fail.
        with pytest.raises(RuntimeError):

            with session_lock(state):
                pass

        return sentinel

    def fake_watch(config, **kwargs):

        assert config is sentinel
        assert kwargs["apply"]
        assert kwargs["_lock_held"]
        assert kwargs["state_directory"] == state

        with pytest.raises(RuntimeError):

            with session_lock(state):
                pass

        return 0

    monkeypatch.setattr(
        cli,
        "load_config",
        fake_load_config,
    )

    monkeypatch.setattr(
        cli,
        "watch_once",
        fake_watch,
    )

    args = SimpleNamespace(
        config=tmp_path / "local.json",
        apply=True,
    )

    assert cli.watch_command(args) == 0

    # Lock must be released after execution.
    with session_lock(state):
        pass


def test_watcher_dry_run_does_not_lock(
    tmp_path,
    monkeypatch,
):

    sentinel = object()

    monkeypatch.setattr(
        cli,
        "load_config",
        lambda path: sentinel,
    )

    def fake_watch(config, **kwargs):

        assert config is sentinel
        assert kwargs["apply"] is False

        assert not kwargs.get(
            "_lock_held",
            False,
        )

        return 0

    monkeypatch.setattr(
        cli,
        "watch_once",
        fake_watch,
    )

    args = SimpleNamespace(
        config=tmp_path / "local.json",
        apply=False,
    )

    assert cli.watch_command(args) == 0
