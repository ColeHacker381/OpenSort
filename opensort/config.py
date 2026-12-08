
import json

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SortConfig:
    """Configuration for the OpenSort sorting engine."""

    version: int
    source: Path
    settings: dict[str, Any]
    ignored_extensions: tuple[str, ...]
    categories: dict[str, tuple[str, ...]]
    contextual_rules: tuple[dict[str, Any], ...]
    fallback: str


def validate_category(name: str) -> None:
    """Ensure a category is a safe directory name."""

    if not isinstance(name, str) or not name.strip():
        raise ValueError("Invalid category name")

    if (
        name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "\x00" in name
    ):
        raise ValueError(
            f"Unsafe category name: {name}"
        )


def normalize_extension(extension: str) -> str:
    """Validate and normalize a file extension."""

    if not isinstance(extension, str):
        raise ValueError("Extension must be a string")

    extension = extension.strip().lower()

    if (
        len(extension) < 2
        or not extension.startswith(".")
        or "/" in extension
        or "\\" in extension
    ):
        raise ValueError(
            f"Invalid extension: {extension}"
        )

    return extension


def load_config(path: Path | str) -> SortConfig:
    """Load and validate an OpenSort configuration."""

    path = Path(path).expanduser()

    with path.open(encoding="utf-8") as file:
        raw = json.load(file)

    if raw["version"] != 1:
        raise ValueError(
            "Unsupported configuration version"
        )

    source = Path(raw["source"]).expanduser()

    if not source.is_absolute():
        raise ValueError(
            "Source must be an absolute path"
        )

    categories = {}
    registered_extensions = set()

    for name, extensions in raw["categories"].items():

        validate_category(name)

        if not isinstance(extensions, list):
            raise ValueError(
                f"Invalid extension list: {name}"
            )

        normalized = tuple(
            normalize_extension(ext)
            for ext in extensions
        )

        for extension in normalized:

            if extension in registered_extensions:
                raise ValueError(
                    f"Duplicate extension: {extension}"
                )

            registered_extensions.add(extension)

        categories[name] = normalized

    fallback = raw.get("fallback", "Review")

    validate_category(fallback)

    settings = dict(raw["settings"])

    minimum_age = settings.get(
        "minimum_file_age_seconds", 120
    )

    if (
        type(minimum_age) is not int
        or minimum_age < 0
    ):
        raise ValueError(
            "Invalid minimum file age"
        )

    for key in (
        "dry_run",
        "recursive",
        "ignore_hidden",
        "ignore_symlinks",
        "ignore_empty_files",
        "overwrite",
        "automatic_deletion",
    ):
        if type(settings.get(key)) is not bool:
            raise ValueError(
                f"Invalid boolean setting: {key}"
            )

    if settings["overwrite"]:
        raise ValueError(
            "File overwriting is not supported"
        )

    if settings["automatic_deletion"]:
        raise ValueError(
            "Automatic deletion is not supported"
        )

    return SortConfig(
        version=raw["version"],
        source=source,
        settings=settings,
        ignored_extensions=tuple(
            normalize_extension(ext)
            for ext in raw["ignored_extensions"]
        ),
        categories=categories,
        contextual_rules=tuple(
            raw.get("contextual_rules", [])
        ),
        fallback=fallback,
    )
