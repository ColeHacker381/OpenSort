
import ctypes
import errno
import fcntl
import os
import stat
import uuid

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path

from opensort.config import SortConfig
from opensort.journal import (
    Journal,
    default_state_directory,
)
from opensort.planner import (
    SortOperation,
    check_destination,
)
from opensort.scanner import (
    file_identity,
    scan_downloads,
)


@dataclass(frozen=True)
class MoveReport:
    """Results of executing a sorting plan."""

    moved: int
    failed: int
    journal: Path


@contextmanager
def session_lock(state: Path):
    """Prevent concurrent OpenSort movement sessions."""

    state.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    fd = os.open(
        state / "sort.lock",
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
        0o600,
    )

    try:
        try:
            fcntl.flock(
                fd,
                fcntl.LOCK_EX | fcntl.LOCK_NB,
            )

        except BlockingIOError as error:
            raise RuntimeError(
                "Another OpenSort session is active"
            ) from error

        yield

    finally:
        os.close(fd)


@contextmanager
def open_directory(
    path: Path,
    *,
    create: bool = False,
):
    """
    Open a directory without following symbolic links.

    Directory descriptors protect against changes to
    the path while a movement is being performed.
    """

    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe directory path")

    flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
    )

    fd = os.open("/", flags)

    try:
        for component in path.parts[1:]:

            if create:
                try:
                    os.mkdir(component, dir_fd=fd)
                except FileExistsError:
                    pass

            next_fd = os.open(
                component,
                flags,
                dir_fd=fd,
            )

            os.close(fd)
            fd = next_fd

        yield fd

    finally:
        os.close(fd)


def rename_no_replace(
    source_fd: int,
    source_name: str,
    destination_fd: int,
    destination_name: str,
) -> None:
    """
    Atomically rename a file without replacing
    an existing destination.

    Linux-specific implementation.
    """

    libc = ctypes.CDLL(None, use_errno=True)

    try:
        rename = libc.renameat2
    except AttributeError as error:
        raise OSError(
            errno.ENOSYS,
            "Atomic no-overwrite rename unavailable",
        ) from error

    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]

    rename.restype = ctypes.c_int

    RENAME_NOREPLACE = 1

    result = rename(
        source_fd,
        os.fsencode(source_name),
        destination_fd,
        os.fsencode(destination_name),
        RENAME_NOREPLACE,
    )

    if result != 0:
        error = ctypes.get_errno()

        raise OSError(
            error,
            os.strerror(error),
        )


def verify_source(
    operation: SortOperation,
    directory_fd: int,
) -> None:
    """Verify that the source still matches the plan."""

    metadata = os.stat(
        operation.source.name,
        dir_fd=directory_fd,
        follow_symlinks=False,
    )

    if not stat.S_ISREG(metadata.st_mode):
        raise RuntimeError(
            "Source is no longer a regular file"
        )

    if operation.identity is None:
        raise RuntimeError(
            "Source fingerprint missing"
        )

    if file_identity(metadata) != operation.identity:
        raise RuntimeError(
            "Source changed after planning"
        )


def apply_plan(
    config: SortConfig,
    plan: list[SortOperation],
    *,
    state_directory: Path | None = None,
    _lock_held: bool = False,
    emit=print,
) -> MoveReport:
    """Execute eligible sorting operations."""

    if config.settings["overwrite"]:
        raise ValueError("Overwriting is prohibited")

    if config.settings["automatic_deletion"]:
        raise ValueError("Automatic deletion is prohibited")

    if state_directory is None:
        state_directory = default_state_directory()

    moved = 0
    failed = 0

    lock = (
        nullcontext()
        if _lock_held
        else session_lock(state_directory)
    )

    with lock:

        journal = Journal(state_directory)

        journal.record(
            "session_started",
            source=str(config.source),
        )

        # Repeat the scanner safety checks.
        eligible = {
            entry.path: entry
            for entry in scan_downloads(config)
            if entry.eligible
        }

        for operation in plan:

            if not operation.ready:
                continue

            source = operation.source
            destination = operation.destination

            operation_id = uuid.uuid4().hex

            record = {
                "operation_id": operation_id,
                "source": str(source),
                "destination": str(destination),
                "size": operation.size,
                "identity": operation.identity,
                "category": operation.category,
            }

            renamed = False

            try:
                if destination is None:
                    raise RuntimeError(
                        "Missing destination"
                    )

                if source.parent != config.source:
                    raise RuntimeError(
                        "Source outside scan directory"
                    )

                entry = eligible.get(source)

                if entry is None:
                    raise RuntimeError(
                        "Source missing or no longer eligible"
                    )

                if operation.identity is None:
                    raise RuntimeError(
                        "Planned source fingerprint missing"
                    )

                if entry.identity is None:
                    raise RuntimeError(
                        "Current source fingerprint missing"
                    )

                if entry.identity != operation.identity:
                    raise RuntimeError(
                        "Source fingerprint changed after planning"
                    )

                conflict = check_destination(
                    source,
                    destination,
                )

                if conflict:
                    raise RuntimeError(conflict)

                with (
                    open_directory(source.parent) as src_fd,
                    open_directory(
                        destination.parent,
                        create=True,
                    ) as dst_fd,
                ):

                    verify_source(operation, src_fd)

                    journal.record(
                        "pending",
                        **record,
                    )

                    # Revalidate after the journal write.
                    verify_source(operation, src_fd)

                    rename_no_replace(
                        src_fd,
                        source.name,
                        dst_fd,
                        destination.name,
                    )

                    renamed = True

                    post_metadata = os.stat(
                        destination.name,
                        dir_fd=dst_fd,
                        follow_symlinks=False,
                    )

                    post_identity = file_identity(post_metadata)

                    # A rename can change ctime, but the remaining
                    # identity fields should remain unchanged.
                    if post_identity[:5] != operation.identity[:5]:
                        raise RuntimeError(
                            "Unexpected file identity after movement"
                        )

                    record["post_identity"] = post_identity

                    os.fsync(src_fd)
                    os.fsync(dst_fd)

                journal.record(
                    "completed",
                    **record,
                )

                moved += 1

                emit(f"[MOVED] {source.name!r}")
                emit(f"    -> {destination}")

            except (OSError, RuntimeError, ValueError) as error:

                if renamed:
                    # The file moved, but its completion
                    # could not be recorded reliably.
                    # Leave the pending journal for recovery.
                    raise RuntimeError(
                        "Move completed but journal or "
                        "filesystem verification failed. "
                        f"Inspect {journal.path}"
                    ) from error

                failed += 1

                journal.record(
                    "failed",
                    **record,
                    error=str(error),
                )

                emit(f"[FAILED] {source.name!r}")
                emit(f"    {error}")

        journal.record(
            "session_completed",
            moved=moved,
            failed=failed,
        )

    return MoveReport(
        moved=moved,
        failed=failed,
        journal=journal.path,
    )
