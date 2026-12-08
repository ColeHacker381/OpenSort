
import argparse
import json
import shutil

from datetime import datetime
from pathlib import Path


HOME = Path.home()
PROJECTS = HOME / "Projects"
FABRICATION = HOME / "Fabrication"

LOG_DIRECTORY = (
    HOME / "Projects" / "Utilities"
    / "OpenSort" / "migration" / "logs"
)


MIGRATION_MAP = {
    "Cosplay": [
        "DOOM",
        "Iron Man MK5 Helmet - 5137286",
    ],

    "Functional": [
        "Multiboard",
        "computer stand",
        "VWsilverware holder",
        "skull pencil holder",
    ],

    "Decorative": [
        "Frogs",
        "Harry Potter logo",
        "croc charms",
        "Bernie Benchy",
    ],

    "Gifts": [
        "Pallav's Dolly",
        "Ellie's plant pot",
    ],

    "Electronics": [
        "Rpi case",
        "Rpi zero 2w case",
        "Esp 32 case",
        "Arduino uno case",
        "Microsoft webcam pan_tilt v2.0 - 2411151",
    ],

    "Printer_Tools": [
        "1kg spool holder",
    ],

    "Unsorted": [
        "random prints",
    ],
}


def build_plan():
    """Construct the proposed migration operations."""

    operations = []

    for category, folders in MIGRATION_MAP.items():
        for folder in folders:
            source = PROJECTS / folder
            destination = FABRICATION / category / folder

            operations.append((source, destination))

    return operations


def exists(path):
    """Detect existing paths, including broken symlinks."""

    return path.exists() or path.is_symlink()


def validate_operation(source, destination):
    """Reject unsafe or conflicting operations."""

    if source.is_symlink():
        return False, "Source is a symbolic link"

    if not source.is_dir():
        return False, "Source directory does not exist"

    if exists(destination):
        return False, "Destination already exists"

    for parent in destination.parents:
        if parent.is_symlink():
            return False, "Destination parent is a symbolic link"

    return True, "Ready"


def migrate(apply=False):
    """Preview or execute the planned migration."""

    operations = build_plan()

    moved = 0
    skipped = 0
    planned = 0
    failed = 0

    log_file = None

    if apply:
        LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        log_file = (
            LOG_DIRECTORY / f"fabrication_{timestamp}.jsonl"
        )

        log_file.touch(exist_ok=False)

    for source, destination in operations:

        valid, reason = validate_operation(
            source, destination
        )

        if not valid:
            print(f"[SKIP] {source.name}: {reason}")
            skipped += 1
            continue

        print(
            f"[{'MOVE' if apply else 'PLAN'}] "
            f"{source.relative_to(HOME)}\n"
            f"    -> {destination.relative_to(HOME)}"
        )

        planned += 1

        if not apply:
            continue

        record = {
            "timestamp": datetime.now().isoformat(),
            "source": str(source),
            "destination": str(destination),
        }

        try:
            destination.parent.mkdir(
                parents=True, exist_ok=True
            )

            valid, reason = validate_operation(
                source, destination
            )

            if not valid:
                raise RuntimeError(reason)

            # Record the operation before moving anything.
            with log_file.open("a") as file:
                file.write(json.dumps({
                    **record,
                    "status": "pending"
                }) + "\n")
                file.flush()

            shutil.move(str(source), str(destination))

            with log_file.open("a") as file:
                file.write(json.dumps({
                    **record,
                    "status": "completed"
                }) + "\n")

            moved += 1

        except (OSError, RuntimeError) as error:
            print(f"[ERROR] {error}")
            failed += 1

    print("\n========== MIGRATION SUMMARY ==========")
    print(f"Mode:    {'APPLY' if apply else 'DRY RUN'}")
    print(f"Planned: {planned}")
    print(f"Moved:   {moved}")
    print(f"Skipped: {skipped}")
    print(f"Failed:  {failed}")

    if log_file:
        print(f"Log:     {log_file}")

    if not apply:
        print("\nNo files were modified.")


def main():
    parser = argparse.ArgumentParser(
        description="OpenSort fabrication migration utility"
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute migration instead of previewing it",
    )

    args = parser.parse_args()

    migrate(apply=args.apply)


if __name__ == "__main__":
    main()
