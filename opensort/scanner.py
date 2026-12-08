
import stat
import time

from dataclasses import dataclass
from pathlib import Path

from opensort.config import SortConfig

def file_identity(metadata) -> tuple[int, ...]:
    """Identify a file and detect subsequent changes."""

    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_mode,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )

@dataclass(frozen=True)
class ScanEntry:
    """Result of inspecting an individual filesystem entry."""

    path: Path
    size: int = 0
    reason: str | None = None
    identity: tuple[int, ...] | None = None

    @property
    def eligible(self) -> bool:
        return self.reason is None


def scan_downloads(
    config: SortConfig,
    *,
    now: float | None = None,
) -> list[ScanEntry]:
    """Discover eligible files without modifying anything."""

    source = config.source

    if source.is_symlink() or not source.is_dir():
        raise ValueError(
            f"Invalid source directory: {source}"
        )

    if config.settings["recursive"]:
        raise ValueError(
            "Recursive scanning is not supported yet"
        )

    if not config.settings["ignore_symlinks"]:
        raise ValueError("Symlinks must be ignored")

    if not config.settings["ignore_empty_files"]:
        raise ValueError("Empty files must be ignored")

    if now is None:
        now = time.time()

    results = []

    entries = sorted(
        source.iterdir(),
        key=lambda path: path.name.casefold(),
    )

    names = {
        path.name.casefold()
        for path in entries
    }

    for path in entries:

        name = path.name.casefold()

        try:
            metadata = path.lstat()

        except OSError as error:
            results.append(
                ScanEntry(
                    path,
                    reason=f"Stat failed: {error}",
                )
            )
            continue

        size = metadata.st_size

        def skip(reason):
            results.append(
                ScanEntry(path, size, reason)
            )

        if stat.S_ISLNK(metadata.st_mode):
            skip("Symbolic link")
            continue

        if stat.S_ISDIR(metadata.st_mode):
            skip("Directory")
            continue

        if not stat.S_ISREG(metadata.st_mode):
            skip("Unsupported file type")
            continue

        if (
            config.settings["ignore_hidden"]
            and name.startswith(".")
        ):
            skip("Hidden file")
            continue

        if name.endswith(config.ignored_extensions):
            skip("Incomplete download")
            continue

        if any(
            name + extension in names
            for extension in config.ignored_extensions
        ):
            skip("Possible active download")
            continue

        if size == 0:
            skip("Empty file")
            continue

        latest_change = max(
            metadata.st_mtime,
            metadata.st_ctime,
        )

        age = now - latest_change

        if age < config.settings[
            "minimum_file_age_seconds"
        ]:
            skip("File too recent")
            continue

        results.append(
            ScanEntry(
                path=path,
                size=size,
                identity=file_identity(metadata),
            )
        )

    return results
