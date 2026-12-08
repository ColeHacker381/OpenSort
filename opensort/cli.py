
import argparse

from collections import Counter
from pathlib import Path
import zipfile

from opensort import __version__
from opensort.archives import verify_zip
from opensort.config import load_config
from opensort.planner import build_plan
from opensort.mover import apply_plan
from opensort.duplicates import find_duplicates
from opensort.history import load_sessions
from opensort.watcher import watch_once
from opensort.paths import default_config_path
from opensort.mover import session_lock
from opensort.journal import default_state_directory
from opensort.undo import (
    build_undo_plan,
    execute_undo,
)

from opensort.ui.execution import (
    create_reviewed_plan,
    execute_reviewed_plan,
)

from opensort.maintenance import (
    MIB,
    audit_storage,
    human_size,
    print_audit,
    save_snapshot,
    load_snapshots,
)

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_CONFIG = ROOT / "config" / "default.json"


def format_size(size: int) -> str:
    """Format byte counts as human-readable values."""

    value = float(size)

    for unit in ("B", "KB", "MB", "GB", "TB"):

        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"

        value /= 1024


def display_path(path: Path) -> str:
    """Display home-relative paths when possible."""

    home = Path.home()

    if path.is_relative_to(home):
        return str(
            Path("~") / path.relative_to(home)
        )

    return str(path)


def sort_command(args) -> int:
    """Generate and display a sorting plan."""

    reviewed = create_reviewed_plan(args.config)

    config = load_config(args.config)

    plan = list(reviewed.operations)

    statuses = Counter(
        operation.status for operation in plan
    )

    categories = Counter(
        operation.category
        for operation in plan
        if operation.ready
    )

    ready_bytes = sum(
        operation.size
        for operation in plan
        if operation.ready
    )

    print("\n========== OPENSORT ==========")
    print(
        "Mode: APPLY"
        if args.apply
        else "Mode: DRY RUN"
    )
    print(f"Source: {config.source}")
    print(f"Config: {args.config}")
    print()

    for operation in plan:

        if (
            operation.status == "SKIP"
            and not args.verbose
        ):
            continue

        print(
            f"[{operation.status}] "
            f"{operation.source.name!r}"
        )

        if operation.destination:
            print(
                "    -> "
                + display_path(operation.destination)
            )

        print(f"    {operation.reason}")

    print("\n========== SORTING SUMMARY ==========")

    print(f"Discovered: {len(plan)}")
    print(f"Ready:      {statuses['READY']}")
    print(f"Skipped:    {statuses['SKIP']}")
    print(f"Blocked:    {statuses['BLOCKED']}")
    print(f"Data:       {format_size(ready_bytes)}")

    print("\n========== CATEGORIES ==========")

    for category, count in sorted(categories.items()):
        print(f"{category:<16} {count:>5}")

    if not args.apply:
        print("\nNo files were modified.")
        return 0

    print("\n========== EXECUTING PLAN ==========")

    if not any(operation.ready for operation in plan):

        print("\nNo eligible files to move.")

        return 0

    result = execute_reviewed_plan(
        reviewed,
        tuple(
            operation
            for operation in plan
            if operation.ready
        ),
    )

    report = result.report

    for message in result.messages:
        print(message)

    print("\n========== EXECUTION SUMMARY ==========")
    print(f"Moved:   {report.moved}")
    print(f"Failed:  {report.failed}")
    print(f"Journal: {report.journal}")

    return 1 if report.failed else 0



def duplicates_command(args) -> int:

    report = find_duplicates(
        args.path,
        recursive=not args.top_level,
    )

    print("\n========== DUPLICATE SCAN ==========")
    print(f"Directory: {args.path}")

    for index, group in enumerate(
        report.groups, start=1
    ):

        print(f"\n[GROUP {index}]")
        print(f"Size: {format_size(group.size)}")
        print(f"SHA-256: {group.digest}")

        for path in group.files:
            print(f"    {display_path(path)}")

        print(
            "Redundant: "
            + format_size(group.redundant_bytes)
        )

    for error in report.errors:
        print(f"[WARNING] {error}")

    print("\n========== SUMMARY ==========")

    print(f"Scanned:   {report.scanned}")
    print(f"Hashed:    {report.hashed}")
    print(f"Groups:    {len(report.groups)}")
    print(f"Errors:    {len(report.errors)}")

    print(
        "Redundant: "
        + format_size(report.redundant_bytes)
    )

    print("\nNo files were modified.")

    return 1 if report.errors else 0


def history_command(args) -> int:

    sessions = load_sessions()

    print("\n========== OPENSORT HISTORY ==========")

    if not sessions:
        print("No sorting sessions found.")

    for session in reversed(sessions):

        status = (
            "INTERRUPTED"
            if session.interrupted
            else "COMPLETE"
        )

        print(
            f"\n[{session.action.upper()}] "
            f"{session.timestamp}"
        )

        print(f"    Status: {status}")
        print(f"    Moved:  {session.moved}")
        print(f"    Failed: {session.failed}")

        print(
            "    Data:   "
            + format_size(session.bytes_moved)
        )

        print(f"    Journal: {session.path.name}")

    return 0


def status_command(args) -> int:

    sessions = load_sessions()

    sorts = [
        session
        for session in sessions
        if session.action == "sort"
    ]

    undos = [
        session
        for session in sessions
        if session.action == "undo"
    ]

    moved = sum(session.moved for session in sorts)

    restored = sum(
        session.moved for session in undos
    )

    organized = sum(
        session.bytes_moved
        for session in sorts
    )

    restored_bytes = sum(
        session.bytes_moved
        for session in undos
    )

    failed = sum(
        session.failed
        for session in sessions
    )

    interrupted = sum(
        session.interrupted
        for session in sessions
    )

    print("\n========== OPENSORT STATUS ==========")

    print(f"Sorting sessions: {len(sorts)}")
    print(f"Undo sessions:    {len(undos)}")
    print(f"Files sorted:     {moved}")
    print(f"Files restored:   {restored}")
    print(f"Failed moves:     {failed}")
    print(f"Interrupted:      {interrupted}")

    print(
        "Lifetime data moved: "
        + format_size(organized)
    )

    print(
        "Net recorded data moved: "
        + format_size(organized - restored_bytes)
    )

    return 0


def undo_command(args) -> int:

    session, operations = build_undo_plan()

    print("\n========== OPENSORT UNDO ==========")

    print(f"Session: {session.path.name}")

    print(
        "Mode: APPLY"
        if args.apply
        else "Mode: DRY RUN"
    )

    for operation in operations:

        print(
            f"\n[{operation.status}] "
            f"{operation.current}"
        )

        print(f"    -> {operation.original}")
        print(f"    {operation.reason}")

    ready = sum(
        operation.status == "READY"
        for operation in operations
    )

    blocked = len(operations) - ready

    print(f"\nReady:   {ready}")
    print(f"Blocked: {blocked}")

    if not args.apply:

        print("\nNo files were modified.")
        return 0

    restored, failed, journal = execute_undo(
        expected_session=session.path.name,
        expected_operations=tuple(operations),
    )

    print("\n========== UNDO SUMMARY ==========")
    print(f"Restored: {restored}")
    print(f"Failed or blocked: {failed}")

    if journal:
        print(f"Journal: {journal}")

    return 1 if failed else 0



def watch_command(args) -> int:

    if not args.apply:

        return watch_once(
            load_config(args.config),
            apply=False,
        )

    state = default_state_directory()

    with session_lock(state):

        config = load_config(args.config)

        return watch_once(
            config,
            apply=True,
            state_directory=state,
            _lock_held=True,
        )


def audit_command(args) -> int:

    report = audit_storage(
        args.path,
        large_bytes=args.large_mb * MIB,
        stale_days=args.stale_days,
        limit=args.limit,
    )

    print_audit(report, limit=args.limit)

    if args.save:

        path = save_snapshot(report)

        print("\n========== SNAPSHOT SAVED ==========")
        print(path)

    return 1 if report["error_count"] else 0


def storage_history_command(args) -> int:

    snapshots = load_snapshots()

    if args.path is not None:

        root = args.path.expanduser().absolute()

        snapshots = [
            snapshot
            for snapshot in snapshots
            if snapshot["root"] == str(root)
        ]

    print("\n========== STORAGE HISTORY ==========")

    if not snapshots:

        print("No storage snapshots found.")
        return 0

    previous = {}

    for snapshot in snapshots:

        root = snapshot["root"]

        print(f"\n[{snapshot['timestamp']}]")
        print(f"    Directory: {root}")

        print(
            "    Logical data: "
            + human_size(snapshot["total_bytes"])
        )

        print(
            "    Filesystem free: "
            + human_size(snapshot["disk_free"])
        )

        print(
            f"    Files: {snapshot['files']:,}"
        )

        if snapshot["error_count"]:
            print("    WARNING: Partial scan")

        if root in previous:

            old = previous[root]

            delta = (
                snapshot["total_bytes"]
                - old["total_bytes"]
            )

            if (
                not snapshot["error_count"]
                and not old["error_count"]
                and snapshot["skipped_devices"]
                == old["skipped_devices"]
            ):

                sign = "+" if delta > 0 else ""

                print(
                    f"    Logical change: "
                    f"{sign}{human_size(delta)}"
                )

            else:

                print(
                    "    Change unavailable: "
                    "scan coverage may differ"
                )

        previous[root] = snapshot

    return 0



def archive_check_command(args) -> int:

    report = verify_zip(
        args.archive,
        args.extracted,
        strip_root=args.strip_root,
    )

    print("\n========== ARCHIVE VERIFICATION ==========")

    print(f"Archive:   {report.archive}")
    print(f"Extracted: {report.extracted}")

    print(f"Matched files: {report.matched_files}")

    print(
        "Verified content: "
        + human_size(report.matched_bytes)
    )

    print(f"Issues: {len(report.issues)}")

    for issue in report.issues[:30]:
        print(f"[MISMATCH] {issue}")

    if report.verified:

        print("\n[VERIFIED] Archived contents match.")

        print(
            "Archive size: "
            + human_size(report.archive_bytes)
        )

    else:

        print("\n[NOT VERIFIED] Preserve archive.")

    print("\nNo files were modified.")

    return 0 if report.verified else 1


def tui_command(args) -> int:

    try:

        from opensort.ui.app import OpenSortApp

    except ModuleNotFoundError as error:

        if error.name != "textual":
            raise

        print(
            "Textual is not installed. "
            "Run: pip install -e '.[ui]'"
        )

        return 1

    OpenSortApp(
        config=args.config,
    ).run()

    return 0


def main(argv=None) -> int:

    parser = argparse.ArgumentParser(
        prog="opensort",
        description="Personal filesystem organization",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"OpenSort {__version__}",
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    sort_parser = commands.add_parser(
        "sort",
        help="Preview automatic file sorting",
    )

    sort_parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
    )

    sort_parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Include skipped filesystem entries",
    )

    sort_parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute sorting operations",
    )

    sort_parser.set_defaults(handler=sort_command)


    duplicates_parser = commands.add_parser(
        "duplicates",
        help="Find identical files",
    )

    duplicates_parser.add_argument(
        "--path",
        type=Path,
        default=Path.home() / "Downloads",
    )

    duplicates_parser.add_argument(
        "--top-level",
        action="store_true",
        help="Disable recursive scanning",
    )

    duplicates_parser.set_defaults(
        handler=duplicates_command,
    )

    history_parser = commands.add_parser(
        "history",
        help="Display sorting history",
    )

    history_parser.set_defaults(
        handler=history_command,
    )

    status_parser = commands.add_parser(
        "status",
        help="Display lifetime sorting statistics",
    )

    status_parser.set_defaults(
        handler=status_command,
    )

    undo_parser = commands.add_parser(
        "undo",
        help="Reverse the latest sorting session",
    )

    undo_parser.add_argument(
        "--last",
        action="store_true",
        required=True,
        help="Select the latest sorting session",
    )

    undo_parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute the reversal",
    )

    undo_parser.set_defaults(
        handler=undo_command,
    )

    watch_parser = commands.add_parser(
        "watch",
        help="Perform one automatic sorting cycle",
    )

    watch_parser.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
    )

    watch_parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute stable sorting operations",
    )

    watch_parser.set_defaults(
        handler=watch_command,
    )

    audit_parser = commands.add_parser(
        "audit",
        help="Analyze filesystem storage",
    )

    audit_parser.add_argument(
        "--path",
        type=Path,
        default=Path.home() / "Downloads",
    )

    audit_parser.add_argument(
        "--large-mb",
        type=int,
        default=100,
        help="Large-file threshold in MiB",
    )

    audit_parser.add_argument(
        "--stale-days",
        type=int,
        default=90,
        help="Minimum days since last modification",
    )

    audit_parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="Maximum displayed entries per category",
    )

    audit_parser.add_argument(
        "--save",
        action="store_true",
        help="Save a historical storage snapshot",
    )

    audit_parser.set_defaults(
        handler=audit_command,
    )

    storage_history_parser = commands.add_parser(
        "storage-history",
        help="Display historical storage snapshots",
    )

    storage_history_parser.add_argument(
        "--path",
        type=Path,
        default=None,
    )

    storage_history_parser.set_defaults(
        handler=storage_history_command,
    )

    archive_parser = commands.add_parser(
        "archive-check",
        help="Compare a ZIP against extracted files",
    )

    archive_parser.add_argument(
        "archive",
        type=Path,
    )

    archive_parser.add_argument(
        "extracted",
        type=Path,
    )

    archive_parser.add_argument(
        "--strip-root",
        default=None,
        help="Remove a single enclosing ZIP directory",
    )

    archive_parser.set_defaults(
        handler=archive_check_command,
    )

    tui_parser = commands.add_parser(
        "tui",
        help="Launch the interactive terminal interface",
    )

    tui_parser.add_argument(
        "--config",
        type=Path,
        default=None,
    )

    tui_parser.set_defaults(
        handler=tui_command,
    )
    
    args = parser.parse_args(argv)

    try:
        return args.handler(args)

    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
    ) as error:

        print(f"[ERROR] {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
