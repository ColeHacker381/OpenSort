import argparse
import json

from pathlib import Path

import migrate_misc as engine
import migrate_development as development


ROOT = Path(__file__).resolve().parent
HOME = Path.home()


def validate_path(value):
    """Require a relative path contained within HOME."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("Invalid path")

    path = Path(value)

    if (
        path.is_absolute()
        or ".." in path.parts
        or path == Path(".")
    ):
        raise ValueError(f"Unsafe path: {value}")

    if not (HOME / path).resolve().is_relative_to(
        HOME.resolve()
    ):
        raise ValueError(f"Path outside HOME: {value}")

    return str(path)


def load_plan(path):
    """Load and validate a JSON migration plan."""

    with path.open(encoding="utf-8") as file:
        config = json.load(file)

    name = config["name"]

    if (
        not isinstance(name, str)
        or not name
        or not all(
            c.isalnum() or c in "_-"
            for c in name
        )
    ):
        raise ValueError("Invalid migration name")

    inspect_projects = config.get(
        "inspect_projects", True
    )

    if not isinstance(inspect_projects, bool):
        raise ValueError(
            "inspect_projects must be boolean"
        )

    operations = []
    sources = set()
    destinations = set()

    for entry in config["operations"]:

        source = validate_path(entry["source"])
        destination = validate_path(
            entry["destination"]
        )

        if source == destination:
            raise ValueError(
                f"Identical paths: {source}"
            )

        if source in sources:
            raise ValueError(
                f"Duplicate source: {source}"
            )

        if destination in destinations:
            raise ValueError(
                f"Duplicate destination: {destination}"
            )

        sources.add(source)
        destinations.add(destination)

        operations.append((source, destination))

    # Reject overlapping source trees and operations
    # that could move data into another source tree.
    for source, destination in operations:
        for other in sources:

            if (
                source != other
                and Path(source).is_relative_to(
                    Path(other)
                )
            ):
                raise ValueError(
                    f"Overlapping source: {source}"
                )

            if (
                Path(destination).is_relative_to(
                    Path(other)
                )
                or Path(other).is_relative_to(
                    Path(destination)
                )
            ):
                raise ValueError(
                    f"Conflicting paths: {destination}"
                )

    return name, inspect_projects, operations


def main():

    parser = argparse.ArgumentParser(
        description="OpenSort configurable migration"
    )

    parser.add_argument(
        "plan",
        type=Path,
        help="JSON migration plan",
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute migration",
    )

    args = parser.parse_args()

    try:
        name, inspect, operations = load_plan(
            args.plan
        )

    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"[ERROR] Invalid plan: {error}")
        return 1

    print(f"\nMigration plan: {name}")
    print(f"Operations: {len(operations)}")
    print(f"Project inspection: {inspect}\n")

    if inspect:
        development.MIGRATION_MAP = operations
        operations = development.preflight()

    if not operations:
        print("No eligible operations.")
        return 0

    engine.MIGRATION_MAP = operations

    engine.LOG_DIRECTORY = (
        ROOT / "logs" / name
    )

    return engine.migrate(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
