
import time

from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from opensort.config import SortConfig
from opensort.history import load_sessions
from opensort.journal import default_state_directory
from opensort.mover import (
    apply_plan,
    session_lock,
)
from opensort.planner import build_plan


STABILITY_SECONDS = 15

UNDO_COOLDOWN_SECONDS = 24 * 60 * 60


def get_undo_cooldowns(
    state_directory: Path,
    *,
    now: datetime | None = None,
) -> set[Path]:
    """
    Identify files recently restored by undo.

    These paths should temporarily be excluded
    from automatic sorting.
    """

    if now is None:
        now = datetime.now(timezone.utc)

    protected = set()

    sessions = load_sessions(state_directory)

    for session in sessions:

        if session.interrupted:
            raise RuntimeError(
                "Interrupted journal detected: "
                f"{session.path.name}. "
                "Automatic sorting suspended."
            )

        if session.action != "undo":
            continue

        for event in session.completed:

            timestamp = datetime.fromisoformat(
                event["timestamp"]
            )

            age = (
                now - timestamp
            ).total_seconds()

            if age < UNDO_COOLDOWN_SECONDS:

                protected.add(
                    Path(event["destination"])
                )

    return protected


def watch_once(
    config: SortConfig,
    *,
    apply: bool = False,
    state_directory: Path | None = None,
    wait: Callable[[float], None] = time.sleep,
    _lock_held: bool = False,
) -> int:
    """
    Perform one automatic sorting cycle.

    Files must remain eligible and unchanged
    across two independent filesystem scans.
    """

    if state_directory is None:
        state_directory = default_state_directory()

    print("\n========== OPENSORT WATCHER ==========")

    print(
        "Mode: APPLY"
        if apply
        else "Mode: DRY RUN"
    )

    print(f"Source: {config.source}")

    # ----------------------------------------------
    # First observation
    # ----------------------------------------------

    first = {
        operation.source: operation
        for operation in build_plan(config)
        if operation.ready
    }

    if not first:

        print("No eligible files.")
        return 0

    print(f"Initial candidates: {len(first)}")

    # ----------------------------------------------
    # Stability observation
    # ----------------------------------------------

    print(
        "Observing file stability for "
        f"{STABILITY_SECONDS} seconds..."
    )

    wait(STABILITY_SECONDS)

    # The lock is held from the final scan through
    # the execution of all approved movements.

    lock = (
        session_lock(state_directory)
        if apply and not _lock_held
        else nullcontext()
    )

    with lock:

        # ------------------------------------------
        # Undo cooldown and journal checks
        # ------------------------------------------

        protected = get_undo_cooldowns(
            state_directory
        )

        # ------------------------------------------
        # Second observation
        # ------------------------------------------

        second = build_plan(config)

        stable = []

        unstable = 0
        cooldown = 0
        blocked = 0

        for operation in second:

            previous = first.get(
                operation.source
            )

            if previous is None:
                continue

            if not operation.ready:
                blocked += 1
                continue

            if (
                previous.identity
                != operation.identity
                or previous.destination
                != operation.destination
            ):
                unstable += 1
                continue

            if operation.source in protected:

                cooldown += 1

                print(
                    "[COOLDOWN] "
                    f"{operation.source.name!r}"
                )

                continue

            stable.append(operation)

        disappeared = len(
            set(first)
            - {
                operation.source
                for operation in second
            }
        )

        print("\n========== STABILITY SUMMARY ==========")

        print(f"Stable:      {len(stable)}")
        print(f"Changed:     {unstable}")
        print(f"Blocked:     {blocked}")
        print(f"Cooldown:    {cooldown}")
        print(f"Disappeared: {disappeared}")

        for operation in stable:

            print(f"[READY] {operation.source.name!r}")

            print(
                f"    -> {operation.destination}"
            )

        if not stable:

            print("No stable files to move.")
            return 0

        if not apply:

            print("\nNo files were modified.")
            return 0

        # ------------------------------------------
        # Execute approved movements
        # ------------------------------------------

        report = apply_plan(
            config,
            stable,
            state_directory=state_directory,
            _lock_held=True,
        )

        print("\n========== WATCHER SUMMARY ==========")

        print(f"Moved:   {report.moved}")
        print(f"Failed:  {report.failed}")
        print(f"Journal: {report.journal}")

        return 1 if report.failed else 0
