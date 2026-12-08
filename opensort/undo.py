
import os
import stat

from dataclasses import dataclass
from pathlib import Path

from opensort.history import (
    latest_sort_session,
    load_sessions,
)
from opensort.journal import (
    Journal,
    default_state_directory,
)
from opensort.mover import (
    open_directory,
    rename_no_replace,
    session_lock,
)
from opensort.planner import check_destination
from opensort.scanner import file_identity


@dataclass(frozen=True)
class UndoOperation:

    operation_id: str
    current: Path
    original: Path
    size: int
    identity: tuple[int, ...] | None
    status: str
    reason: str


def validate_undo(
    operation: UndoOperation,
) -> None:

    if operation.identity is None:
        raise RuntimeError(
            "Legacy journal: no post-move fingerprint"
        )

    if operation.current.name != operation.original.name:
        raise RuntimeError("Unexpected filename change")

    conflict = check_destination(
        operation.current,
        operation.original,
    )

    if conflict:
        raise RuntimeError(conflict)

    with (
        open_directory(
            operation.current.parent
        ) as current_fd,
        open_directory(
            operation.original.parent
        ),
    ):

        metadata = os.stat(
            operation.current.name,
            dir_fd=current_fd,
            follow_symlinks=False,
        )

        if not stat.S_ISREG(metadata.st_mode):
            raise RuntimeError(
                "Current path is not a regular file"
            )

        if file_identity(metadata) != operation.identity:
            raise RuntimeError(
                "File changed after original movement"
            )


def build_undo_plan(
    state_directory: Path | None = None,
):

    sessions = load_sessions(state_directory)

    session = latest_sort_session(sessions)

    if session.interrupted:
        raise RuntimeError(
            "Sorting session was interrupted. "
            "Manual recovery required."
        )

    already_undone = set()

    for previous in sessions:

        if previous.action != "undo":
            continue

        if (
            previous.events[0].get("source_journal")
            != session.path.name
        ):
            continue

        if previous.interrupted:
            raise RuntimeError(
                "Previous undo was interrupted. "
                "Manual recovery required."
            )

        already_undone.update(
            event["operation_id"]
            for event in previous.completed
        )

    operations = []

    for event in reversed(session.completed):

        operation_id = event["operation_id"]

        if operation_id in already_undone:
            continue

        original = Path(event["source"])
        current = Path(event["destination"])

        if (
            not original.is_absolute()
            or not current.is_absolute()
            or original.parent != session.source
            or ".." in original.parts
            or ".." in current.parts
        ):
            raise ValueError(
                "Unsafe path found in journal"
            )

        identity = event.get("post_identity")

        if identity is not None:
            identity = tuple(identity)

        operation = UndoOperation(
            operation_id=operation_id,
            current=current,
            original=original,
            size=event["size"],
            identity=identity,
            status="READY",
            reason="Completed movement",
        )

        try:
            validate_undo(operation)

        except (OSError, RuntimeError, ValueError) as error:

            operation = UndoOperation(
                operation_id=operation.operation_id,
                current=operation.current,
                original=operation.original,
                size=operation.size,
                identity=operation.identity,
                status="BLOCKED",
                reason=str(error),
            )

        operations.append(operation)

    return session, operations


def execute_undo(
    state_directory: Path | None = None,
    *,
    expected_session: str | None = None,
    expected_operations: tuple[UndoOperation, ...] | None = None,
    emit=print,
) -> tuple[int, int, Path | None]:

    if state_directory is None:
        state_directory = default_state_directory()

    restored = 0
    failed = 0

    with session_lock(state_directory):

        session, operations = build_undo_plan(
            state_directory
        )

        if (
            expected_session is not None
            and session.path.name != expected_session
        ):
            raise RuntimeError(
                "Undo session changed. Refresh the preview."
            )

        if (
            expected_operations is not None
            and tuple(operations) != expected_operations
        ):
            raise RuntimeError(
                "Undo operations changed. Refresh the preview."
            )

        ready = [
            operation
            for operation in operations
            if operation.status == "READY"
        ]

        failed = len(operations) - len(ready)

        if not ready:
            return restored, failed, None

        journal = Journal(state_directory)

        journal.record(
            "session_started",
            action="undo",
            source=str(session.source),
            source_journal=session.path.name,
        )

        for operation in ready:

            record = {
                "operation_id": operation.operation_id,
                "source": str(operation.current),
                "destination": str(operation.original),
                "size": operation.size,
                "identity": operation.identity,
            }

            renamed = False

            try:
                validate_undo(operation)

                with (
                    open_directory(
                        operation.current.parent
                    ) as current_fd,
                    open_directory(
                        operation.original.parent
                    ) as original_fd,
                ):

                    journal.record("pending", **record)

                    metadata = os.stat(
                        operation.current.name,
                        dir_fd=current_fd,
                        follow_symlinks=False,
                    )

                    if (
                        file_identity(metadata)
                        != operation.identity
                    ):
                        raise RuntimeError(
                            "File changed before undo"
                        )

                    rename_no_replace(
                        current_fd,
                        operation.current.name,
                        original_fd,
                        operation.original.name,
                    )

                    renamed = True

                    after = file_identity(
                        os.stat(
                            operation.original.name,
                            dir_fd=original_fd,
                            follow_symlinks=False,
                        )
                    )

                    if after[:5] != operation.identity[:5]:
                        raise RuntimeError(
                            "Unexpected restored identity"
                        )

                    record["post_identity"] = after

                    os.fsync(current_fd)
                    os.fsync(original_fd)

                journal.record(
                    "completed",
                    **record,
                )

                restored += 1

                emit(
                    f"[RESTORED] {operation.original}"
                )

            except (OSError, RuntimeError, ValueError) as error:

                if renamed:
                    raise RuntimeError(
                        "Undo interrupted after rename. "
                        f"Inspect {journal.path}"
                    ) from error

                failed += 1

                journal.record(
                    "failed",
                    **record,
                    error=str(error),
                )

                emit(f"[FAILED] {error}")

        journal.record(
            "session_completed",
            moved=restored,
            failed=failed,
        )

        return restored, failed, journal.path
