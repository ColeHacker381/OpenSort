
from dataclasses import dataclass
from pathlib import Path

from opensort.config import load_config
from opensort.history import load_sessions
from opensort.journal import default_state_directory
from opensort.mover import (
    MoveReport,
    apply_plan,
    session_lock,
)
from opensort.planner import (
    SortOperation,
    build_plan,
)


@dataclass(frozen=True)
class ReviewedPlan:
    """Immutable snapshot of a reviewed sorting plan."""

    config_path: Path
    config_bytes: bytes
    operations: tuple[SortOperation, ...]


@dataclass(frozen=True)
class ExecutionResult:

    report: MoveReport
    messages: tuple[str, ...]


def create_reviewed_plan(
    config_path: Path,
) -> ReviewedPlan:

    path = config_path.expanduser().absolute()

    original = path.read_bytes()

    config = load_config(path)

    operations = tuple(build_plan(config))

    if path.read_bytes() != original:
        raise RuntimeError(
            "Configuration changed during planning"
        )

    return ReviewedPlan(
        config_path=path,
        config_bytes=original,
        operations=operations,
    )


def execute_reviewed_plan(
    reviewed: ReviewedPlan,
    selected: tuple[SortOperation, ...],
    *,
    state_directory: Path | None = None,
) -> ExecutionResult:
    """Execute only operations explicitly reviewed."""

    if not selected:
        raise ValueError("No files selected")

    if state_directory is None:
        state_directory = default_state_directory()

    approved = {
        operation.source: operation
        for operation in reviewed.operations
        if operation.ready
    }

    seen = set()

    for operation in selected:

        if operation.source in seen:
            raise ValueError(
                "Duplicate selected operation"
            )

        seen.add(operation.source)

        if approved.get(operation.source) != operation:
            raise ValueError(
                "Operation was not part of the reviewed plan"
            )

    messages = []

    with session_lock(state_directory):

        for session in load_sessions(state_directory):

            if session.interrupted:
                raise RuntimeError(
                    "Interrupted journal detected. "
                    "Manual recovery required."
                )

        path = reviewed.config_path

        if path.read_bytes() != reviewed.config_bytes:
            raise RuntimeError(
                "Configuration changed. Refresh the plan."
            )

        config = load_config(path)

        current = {
            operation.source: operation
            for operation in build_plan(config)
        }

        # Validate every selected operation before
        # allowing any file in the batch to move.
        for operation in selected:

            if current.get(operation.source) != operation:
                raise RuntimeError(
                    f"Operation changed: "
                    f"{operation.source.name}. "
                    "Refresh the plan."
                )

        if path.read_bytes() != reviewed.config_bytes:
            raise RuntimeError(
                "Configuration changed during validation"
            )

        report = apply_plan(
            config,
            list(selected),
            state_directory=state_directory,
            _lock_held=True,
            emit=messages.append,
        )

    return ExecutionResult(
        report=report,
        messages=tuple(messages),
    )
