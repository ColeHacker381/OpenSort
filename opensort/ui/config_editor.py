
import json
import os
import stat
import tempfile
import uuid

from pathlib import Path

from opensort.classifier import Classifier
from opensort.config import load_config
from opensort.journal import default_state_directory
from opensort.mover import (
    open_directory,
    session_lock,
)


EDITABLE_FIELDS = {
    "categories",
    "contextual_rules",
    "fallback",
}

MAX_CONFIG_BYTES = 1024 * 1024


def check_config_path(path: Path) -> Path:

    path = path.expanduser().absolute()

    if path.name != "local.json":
        raise ValueError(
            "Only local.json can be edited"
        )

    if ".." in path.parts:
        raise ValueError("Unsafe configuration path")

    return path


def read_config_at(
    directory_fd: int,
    filename: str,
) -> bytes:

    fd = os.open(
        filename,
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK,
        dir_fd=directory_fd,
    )

    with os.fdopen(fd, "rb") as file:

        metadata = os.fstat(file.fileno())

        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(
                "Configuration is not a regular file"
            )

        data = file.read(MAX_CONFIG_BYTES + 1)

        if len(data) > MAX_CONFIG_BYTES:
            raise ValueError(
                "Configuration exceeds size limit"
            )

    return data


def read_local_config(path: Path) -> bytes:

    path = check_config_path(path)

    with open_directory(path.parent) as directory_fd:

        return read_config_at(
            directory_fd,
            path.name,
        )


def unique_object(pairs):

    result = {}

    for key, value in pairs:

        if key in result:
            raise ValueError(
                f"Duplicate JSON key: {key}"
            )

        result[key] = value

    return result


def validate_edit(
    text: str,
    original: bytes,
) -> bytes:
    """Validate a configuration without saving it."""

    if len(text.encode("utf-8")) > MAX_CONFIG_BYTES:
        raise ValueError(
            "Configuration exceeds size limit"
        )

    previous = json.loads(original)

    edited = json.loads(
        text,
        object_pairs_hook=unique_object,
    )

    if not isinstance(edited, dict):
        raise ValueError(
            "Configuration must be a JSON object"
        )

    if not isinstance(edited.get("categories"), dict):
        raise ValueError("Invalid categories")

    if not isinstance(
        edited.get("contextual_rules"), list
    ):
        raise ValueError("Invalid contextual rules")

    if not isinstance(edited.get("fallback"), str):
        raise ValueError("Invalid fallback category")

    original_protected = {
        key: value
        for key, value in previous.items()
        if key not in EDITABLE_FIELDS
    }

    edited_protected = {
        key: value
        for key, value in edited.items()
        if key not in EDITABLE_FIELDS
    }

    if original_protected != edited_protected:

        raise ValueError(
            "Only categories, contextual_rules "
            "and fallback may be changed"
        )

    payload = (
        json.dumps(
            edited,
            indent=4,
            ensure_ascii=True,
        ) + "\n"
    ).encode("utf-8")

    if len(payload) > MAX_CONFIG_BYTES:
        raise ValueError(
            "Formatted configuration exceeds size limit"
        )

    # Reuse the existing validators without
    # modifying the active configuration.
    with tempfile.TemporaryDirectory() as directory:

        candidate = Path(directory) / "candidate.json"

        candidate.write_bytes(payload)

        config = load_config(candidate)

        Classifier(config)

    return payload


def backup_config(
    original: bytes,
    state_directory: Path,
) -> Path:

    directory = state_directory / "config-backups"

    directory.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    fd, filename = tempfile.mkstemp(
        prefix="local_",
        suffix=".json",
        dir=directory,
    )

    with os.fdopen(fd, "wb") as file:

        file.write(original)
        file.flush()
        os.fsync(file.fileno())

    directory_fd = os.open(
        directory,
        os.O_RDONLY | os.O_DIRECTORY,
    )

    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)

    return Path(filename)


def save_local_config(
    path: Path,
    text: str,
    original: bytes,
    *,
    state_directory: Path | None = None,
) -> tuple[Path, bytes]:
    """
    Save a validated local configuration atomically.

    Returns the backup path and newly saved contents.
    """

    path = check_config_path(path)

    payload = validate_edit(text, original)

    if state_directory is None:
        state_directory = default_state_directory()

    with (
        session_lock(state_directory),
        open_directory(path.parent) as directory_fd,
    ):

        current = read_config_at(
            directory_fd,
            path.name,
        )

        if current != original:
            raise RuntimeError(
                "Configuration changed externally. "
                "Reload before saving."
            )

        backup = backup_config(
            original,
            state_directory,
        )

        temporary = (
            f".local-{uuid.uuid4().hex}.tmp"
        )

        fd = os.open(
            temporary,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL,
            0o600,
            dir_fd=directory_fd,
        )

        try:

            with os.fdopen(fd, "wb") as file:

                file.write(payload)
                file.flush()
                os.fsync(file.fileno())

            # Check again immediately before replacing.
            if read_config_at(
                directory_fd,
                path.name,
            ) != original:

                raise RuntimeError(
                    "Configuration changed before save"
                )

            os.replace(
                temporary,
                path.name,
                src_dir_fd=directory_fd,
                dst_dir_fd=directory_fd,
            )

            try:
                os.fsync(directory_fd)

            except OSError as error:

                raise RuntimeError(
                    "Configuration was replaced, but "
                    "durability could not be confirmed. "
                    f"Reload and inspect backup: {backup}"
                ) from error

        finally:

            try:

                os.unlink(
                    temporary,
                    dir_fd=directory_fd,
                )

            except FileNotFoundError:
                pass

    return backup, payload
