import argparse
import os

from pathlib import Path

import migrate_misc as engine


HOME = Path.home()

MIGRATION_MAP = [
    (
        "RiscSim",
        "Projects/Personal/RiscSim",
    ),
    (
        "Projects/6-axis robot",
        "Projects/Personal/6-axis robot",
    ),
    (
        "Projects/Harleigh's_Present",
        "Projects/Personal/Harleigh's_Present",
    ),
    (
        "Projects/ece 362 midi project",
        "Projects/University/ECE362/MIDI",
    ),
    (
        "Projects/ESP 32 force project",
        "Projects/Experiments/ESP32_Force",
    ),
    (
        "Projects/Nitinol shoes",
        "Projects/Experiments/Nitinol shoes",
    ),
    (
        "Projects/Poker script",
        "Projects/Experiments/Poker script",
    ),

    # JARVIS consolidation
    (
        "coding/J.A.R.V.I.S",
        "Projects/Personal/JARVIS/Main",
    ),
    (
        "J.A.R.V.I.S",
        "Projects/Personal/JARVIS/OS",
    ),
    (
        "jarvis-linux-port",
        "Projects/Personal/JARVIS/Linux_Port",
    ),
    (
        "coding/Python folder/J.A.R.V.I.S",
        "Projects/Personal/JARVIS/Legacy_Python",
    ),
]


def raise_walk_error(error):
    """Prevent silent failures during directory scans."""
    raise error


def inspect_project(source):
    """
    Detect common files indicating that a project
    may not be safely relocatable.
    """

    warnings = []

    for root, directories, files in os.walk(
        source,
        followlinks=False,
        onerror=raise_walk_error,
    ):
        root_path = Path(root)

        if "pyvenv.cfg" in files:
            warnings.append(
                ("Virtual environment", root_path)
            )

        if "CMakeCache.txt" in files:
            warnings.append(
                ("CMake build cache", root_path)
            )

        if ".git" in files:
            warnings.append(
                ("Linked Git metadata", root_path)
            )

        if ".git" in directories:
            git_path = root_path / ".git"

            if git_path.is_symlink():
                warnings.append(
                    ("Linked Git directory", git_path)
                )

            # Do not traverse repository internals.
            directories.remove(".git")

    return warnings


def preflight():
    """Build a migration plan containing safe candidates."""

    approved = []
    blocked = 0

    print("========== DEVELOPMENT PREFLIGHT ==========")

    for source_name, destination_name in MIGRATION_MAP:

        source = HOME / source_name
        destination = HOME / destination_name

        valid, reason = engine.validate(
            source,
            destination,
        )

        if not valid:
            print(f"[SKIP] {source_name}: {reason}")
            blocked += 1
            continue

        try:
            warnings = inspect_project(source)

        except OSError as error:
            print(f"[BLOCKED] {source_name}: {error}")
            blocked += 1
            continue

        if warnings:
            print(f"[BLOCKED] {source_name}")

            for reason, location in warnings:
                print(f"    {reason}: {location}")

            blocked += 1
            continue

        print(f"[READY] {source_name}")

        approved.append(
            (source_name, destination_name)
        )

    print(f"\nApproved: {len(approved)}")
    print(f"Excluded: {blocked}\n")

    return approved


def main():
    parser = argparse.ArgumentParser(
        description="OpenSort development migration"
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute approved file movements",
    )

    args = parser.parse_args()

    approved = preflight()

    if not approved:
        print("No eligible projects to migrate.")
        return 0

    # Reuse the existing migration engine.
    engine.MIGRATION_MAP = approved

    engine.LOG_DIRECTORY = (
        Path(__file__).resolve().parent
        / "logs"
        / "development"
    )

    return engine.migrate(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
