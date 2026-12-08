
import os

from pathlib import Path


PACKAGE_DIRECTORY = Path(__file__).resolve().parent


def xdg_directory(
    variable: str,
    fallback: Path,
) -> Path:

    value = os.environ.get(variable)

    if value:

        candidate = Path(value)

        if candidate.is_absolute():
            return candidate

    return fallback


def config_home() -> Path:

    return xdg_directory(
        "XDG_CONFIG_HOME",
        Path.home() / ".config",
    )


def state_home() -> Path:

    return xdg_directory(
        "XDG_STATE_HOME",
        Path.home() / ".local/state",
    )


def data_home() -> Path:

    return xdg_directory(
        "XDG_DATA_HOME",
        Path.home() / ".local/share",
    )


def config_directory() -> Path:

    return config_home() / "opensort"


def state_directory() -> Path:

    return state_home() / "opensort"


def data_directory() -> Path:

    return data_home() / "opensort"


def systemd_user_directory() -> Path:

    return config_home() / "systemd/user"


def personal_config_path() -> Path:

    return config_directory() / "local.json"


def bundled_config_path() -> Path:

    return (
        PACKAGE_DIRECTORY
        / "resources"
        / "default.json"
    )


def default_config_path() -> Path:
    """Locate the active configuration."""

    personal = personal_config_path()

    if personal.exists() or personal.is_symlink():

        return personal

    # Maintain compatibility with editable development
    # installations and the original repository layout.
    repository = PACKAGE_DIRECTORY.parent

    if (repository / "pyproject.toml").is_file():

        legacy = repository / "config/local.json"

        if legacy.exists() or legacy.is_symlink():

            return legacy

    return bundled_config_path()
