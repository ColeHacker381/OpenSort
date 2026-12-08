
import heapq
import json
import os
import shutil
import stat
import time
import uuid

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from opensort.journal import default_state_directory


MIB = 1024 ** 2
DAY = 86400

ARCHIVE_EXTENSIONS = (
    ".tar.gz",
    ".tar.xz",
    ".tar.bz2",
    ".tar.zst",
    ".zip",
    ".7z",
    ".rar",
    ".tar",
)


def human_size(size: int) -> str:
    """Format bytes using binary storage units."""

    value = float(size)

    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):

        if abs(value) < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"

        value /= 1024


def keep_largest(heap, item, limit):
    """Maintain a bounded collection of large files."""

    if len(heap) < limit:
        heapq.heappush(heap, item)

    elif item > heap[0]:
        heapq.heapreplace(heap, item)


def archive_stem(name: str) -> str | None:
    """Remove a recognized compound archive extension."""

    for extension in ARCHIVE_EXTENSIONS:

        if name.casefold().endswith(extension):
            return name[:-len(extension)]

    return None


def real_directory(path: Path) -> bool:
    """Check whether a path is a real directory."""

    try:
        return stat.S_ISDIR(path.lstat().st_mode)

    except FileNotFoundError:
        return False


def find_archive_pairs(root: Path) -> list[dict]:
    """
    Identify archives with possible extracted directories.

    Search the root and its Archives category.
    Matching names do not prove identical contents.
    """

    pairs = []

    directories = [root]

    archive_directory = root / "Archives"

    if real_directory(archive_directory):
        directories.append(archive_directory)

    for directory in directories:

        for archive in sorted(directory.iterdir()):

            if not stat.S_ISREG(archive.lstat().st_mode):
                continue

            stem = archive_stem(archive.name)

            if not stem:
                continue

            candidates = {
                directory / stem,
                root / stem,
            }

            for extracted in sorted(candidates):

                if not real_directory(extracted):
                    continue

                pairs.append({
                    "archive": str(archive),
                    "directory": str(extracted),
                    "archive_bytes": archive.stat().st_size,
                })

    return pairs


def audit_storage(
    root: Path,
    *,
    large_bytes: int = 100 * MIB,
    stale_days: int = 90,
    limit: int = 20,
    now: float | None = None,
) -> dict:
    """Perform a read-only recursive storage inventory."""

    if large_bytes < 0:
        raise ValueError("Invalid large-file threshold")

    if stale_days < 0:
        raise ValueError("Invalid stale-file threshold")

    if limit < 1:
        raise ValueError("Limit must be positive")

    root = Path(os.path.abspath(root.expanduser()))

    if not real_directory(root):
        raise ValueError(f"Invalid audit directory: {root}")

    root_device = root.stat().st_dev

    if now is None:
        now = time.time()

    usage = shutil.disk_usage(root)

    directory_sizes = defaultdict(int)

    large_files = []
    stale_files = []
    empty_directories = []

    total_bytes = 0
    file_count = 0
    directory_count = 0

    large_count = 0
    stale_count = 0
    stale_bytes = 0
    empty_count = 0

    skipped_links = 0
    skipped_devices = 0

    errors = []
    error_count = 0

    def record_error(error):

        nonlocal error_count

        error_count += 1

        if len(errors) < limit:
            errors.append(str(error))

    for current, directories, filenames in os.walk(
        root,
        topdown=True,
        followlinks=False,
        onerror=record_error,
    ):

        directory = Path(current)

        directory_count += 1

        # Check emptiness before pruning links or mounts.
        if (
            directory != root
            and not directories
            and not filenames
        ):

            empty_count += 1

            if len(empty_directories) < limit:
                empty_directories.append(str(directory))

        retained = []

        for name in sorted(directories):

            path = directory / name

            try:
                metadata = path.lstat()

                if stat.S_ISLNK(metadata.st_mode):
                    skipped_links += 1
                    continue

                if metadata.st_dev != root_device:
                    skipped_devices += 1
                    continue

                if stat.S_ISDIR(metadata.st_mode):
                    retained.append(name)

            except OSError as error:
                record_error(error)

        directories[:] = retained

        for name in filenames:

            path = directory / name

            try:
                metadata = path.lstat()

                if stat.S_ISLNK(metadata.st_mode):
                    skipped_links += 1
                    continue

                if metadata.st_dev != root_device:
                    skipped_devices += 1
                    continue

                if not stat.S_ISREG(metadata.st_mode):
                    continue

            except OSError as error:

                record_error(error)
                continue

            size = metadata.st_size

            total_bytes += size
            file_count += 1

            relative = path.relative_to(root)

            category = (
                relative.parts[0] + "/"
                if len(relative.parts) > 1
                else "./"
            )

            directory_sizes[category] += size

            if size >= large_bytes:

                large_count += 1

                keep_largest(
                    large_files,
                    (size, str(path)),
                    limit,
                )

            age_seconds = now - metadata.st_mtime

            if age_seconds >= stale_days * DAY:

                stale_count += 1
                stale_bytes += size

                keep_largest(
                    stale_files,
                    (size, str(path)),
                    limit,
                )

    try:
        archive_pairs = find_archive_pairs(root)

    except OSError as error:

        record_error(error)
        archive_pairs = []

    def format_entries(entries):

        return [
            {"bytes": size, "path": path}
            for size, path in sorted(
                entries,
                reverse=True,
            )
        ]

    return {
        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "root": str(root),

        "disk_total": usage.total,
        "disk_used": usage.used,
        "disk_free": usage.free,

        "total_bytes": total_bytes,
        "files": file_count,
        "directories": directory_count,

        "directory_sizes": dict(
            sorted(
                directory_sizes.items(),
                key=lambda item: item[1],
                reverse=True,
            )
        ),

        "large_count": large_count,
        "large_files": format_entries(large_files),

        "stale_count": stale_count,
        "stale_bytes": stale_bytes,
        "stale_files": format_entries(stale_files),

        "empty_count": empty_count,
        "empty_directories": empty_directories,

        "archive_pairs": archive_pairs,

        "skipped_links": skipped_links,
        "skipped_devices": skipped_devices,

        "error_count": error_count,
        "errors": errors,
    }


def print_audit(report: dict, limit: int = 20) -> None:
    """Display an audit report."""

    print("\n========== STORAGE AUDIT ==========")

    print(f"Root: {report['root']}")
    print(f"Files: {report['files']:,}")
    print(f"Directories: {report['directories']:,}")

    print(
        "Logical storage: "
        + human_size(report["total_bytes"])
    )

    print("\n========== FILESYSTEM ==========")

    for name in ("total", "used", "free"):

        size = report[f"disk_{name}"]

        print(
            f"{name.title():<10} "
            f"{human_size(size)}"
        )

    print("\n========== DIRECTORY USAGE ==========")

    entries = list(
        report["directory_sizes"].items()
    )[:limit]

    for name, size in entries:

        fraction = (
            size / report["total_bytes"]
            if report["total_bytes"]
            else 0
        )

        bar = "#" * int(fraction * 25)

        print(
            f"{human_size(size):>12} "
            f"{name:<25} {bar}"
        )

    print("\n========== LARGE FILES ==========")

    print(f"Found: {report['large_count']:,}")

    for entry in report["large_files"]:

        print(
            f"{human_size(entry['bytes']):>12} "
            f"{entry['path']}"
        )

    print("\n========== STALE FILES ==========")

    print(f"Found: {report['stale_count']:,}")

    print(
        "Total stale data: "
        + human_size(report["stale_bytes"])
    )

    for entry in report["stale_files"]:

        print(
            f"{human_size(entry['bytes']):>12} "
            f"{entry['path']}"
        )

    print("\n========== EMPTY DIRECTORIES ==========")

    print(f"Found: {report['empty_count']:,}")

    for path in report["empty_directories"]:
        print(path)

    print("\n========== POSSIBLE EXTRACTED ARCHIVES ==========")

    for pair in report["archive_pairs"][:limit]:

        print(
            f"[PAIR] {pair['archive']}\n"
            f"    -> {pair['directory']}\n"
            f"    Archive: "
            f"{human_size(pair['archive_bytes'])}"
        )

    print(
        f"Pairs found: {len(report['archive_pairs'])}"
    )

    print("\n========== SCAN SUMMARY ==========")

    print(f"Skipped links: {report['skipped_links']}")

    print(
        "Skipped filesystem boundaries: "
        f"{report['skipped_devices']}"
    )

    print(f"Errors: {report['error_count']}")

    for error in report["errors"]:
        print(f"[WARNING] {error}")

    print("\nNo scanned files were modified.")


def save_snapshot(
    report: dict,
    state_directory: Path | None = None,
) -> Path:
    """Save a compact historical storage snapshot."""

    if state_directory is None:
        state_directory = default_state_directory()

    directory = state_directory / "storage"

    directory.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    session = uuid.uuid4().hex[:12]

    path = directory / (
        f"audit_{timestamp}_{session}.json"
    )

    # Save aggregate statistics rather than individual
    # filenames, to keep historical snapshots compact.
    fields = (
        "timestamp",
        "root",
        "disk_total",
        "disk_used",
        "disk_free",
        "total_bytes",
        "files",
        "directories",
        "directory_sizes",
        "error_count",
        "skipped_devices",
    )

    snapshot = {
        key: report[key]
        for key in fields
    }

    snapshot["version"] = 1

    fd = os.open(
        path,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        0o600,
    )

    with os.fdopen(fd, "w", encoding="utf-8") as file:

        json.dump(snapshot, file, indent=4)

        file.write("\n")
        file.flush()
        os.fsync(file.fileno())

    return path


def load_snapshots(
    state_directory: Path | None = None,
) -> list[dict]:
    """Read previously saved storage snapshots."""

    if state_directory is None:
        state_directory = default_state_directory()

    directory = state_directory / "storage"

    if not directory.exists():
        return []

    snapshots = []

    for path in directory.glob("audit_*.json"):

        if path.is_symlink() or not path.is_file():
            continue

        data = json.loads(
            path.read_text(encoding="utf-8")
        )

        if data.get("version") != 1:
            raise ValueError(
                f"Unsupported snapshot: {path}"
            )

        snapshots.append(data)

    return sorted(
        snapshots,
        key=lambda item: item["timestamp"],
    )
