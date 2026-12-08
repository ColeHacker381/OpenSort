import argparse
import json
import subprocess

from datetime import datetime
from pathlib import Path


HOME = Path.home()

LOG_DIRECTORY = (
    Path(__file__).resolve().parent / "logs"
)


# Source and destination paths relative to HOME.
MIGRATION_MAP = [
    (
        "Slipstream_Backups",
        "Backups/Projects/Slipstream",
    ),
    (
        "Metroid Prime (USA) (Rev 2).nkit.iso",
        "Games/ROMs/GameCube/"
        "Metroid Prime (USA) (Rev 2).nkit.iso",
    ),
    (
        "Metroid Prime (USA) (Rev 2).7z",
        "Games/ROMs/Archives/"
        "Metroid Prime (USA) (Rev 2).7z",
    ),
    (
        "Downloads/Legend of Zelda, The - Twilight Princess (USA).nkit.iso",
        "Games/ROMs/GameCube/"
        "Legend of Zelda, The - Twilight Princess (USA).nkit.iso",
    ),
    (
        "PrimedGun-v2.0.0-beta.8-Quest.apk",
        "Games/Tools/VR/PrimedGun-v2.0.0-beta.8-Quest.apk",
    ),
    (
        "jarvis-linux-port.zip",
        "Archive/Projects/JARVIS/jarvis-linux-port.zip",
    ),
    (
        "gpu-crash-log.csv",
        "Archive/System/Logs/gpu-crash-log.csv",
    ),
    (
        "gpu-crash-log.csv~",
        "Archive/System/Logs/gpu-crash-log.csv~",
    ),
    (
        "Downloads/proxmox-ve_9.1-1.iso",
        "Downloads/Installers/proxmox-ve_9.1-1.iso",
    ),
    (
        "Downloads/chatgpt.x86_64.rpm",
        "Downloads/Installers/chatgpt.x86_64.rpm",
    ),
    (
        "Downloads/steam_latest.deb",
        "Downloads/Installers/steam_latest.deb",
    ),
]


def exists(path):
    """Check for existing paths, including broken symlinks."""
    return path.exists() or path.is_symlink()


def validate(source, destination):
    """Verify that a movement can be performed safely."""

    if not exists(source):
        return False, "Source not found"

    if source.is_symlink():
        return False, "Source is a symbolic link"

    if not (source.is_file() or source.is_dir()):
        return False, "Unsupported source type"

    if exists(destination):
        return False, "Destination already exists"

    for path in (source, destination):
        if not path.resolve().is_relative_to(HOME.resolve()):
            return False, "Path outside home directory"

        for parent in path.parents:
            if parent.is_symlink():
                return False, "Symbolic link in parent path"

    if source.is_dir():
        if destination.is_relative_to(source):
            return False, "Destination inside source"

    return True, "Ready"


def journal(log_file, source, destination, status, **extra):
    """Record an operation in the migration journal."""

    record = {
        "timestamp": datetime.now().isoformat(),
        "source": str(source),
        "destination": str(destination),
        "status": status,
        **extra,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")


def migrate(apply=False):
    planned = 0
    moved = 0
    skipped = 0
    failed = 0

    log_file = None

    if apply:
        LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        log_file = (
            LOG_DIRECTORY / f"misc_{timestamp}.jsonl"
        )

        log_file.touch(exist_ok=False)

    for source_name, destination_name in MIGRATION_MAP:

        source = HOME / source_name
        destination = HOME / destination_name

        valid, reason = validate(source, destination)

        if not valid:
            print(f"[SKIP] {source_name}: {reason}")
            skipped += 1
            continue

        planned += 1

        print(
            f"[{'MOVE' if apply else 'PLAN'}] "
            f"{source_name}\n"
            f"    -> {destination_name}"
        )

        if not apply:
            continue

        try:
            destination.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            valid, reason = validate(source, destination)

            if not valid:
                raise RuntimeError(reason)

            journal(
                log_file,
                source,
                destination,
                "pending",
            )

            # Fedora GNU mv:
            # -n: never overwrite an existing destination
            # -T: treat destination as an exact path
            subprocess.run(
                [
                    "mv",
                    "-nT",
                    "--",
                    str(source),
                    str(destination),
                ],
                check=True,
            )

            if exists(source) or not exists(destination):
                raise RuntimeError(
                    "Movement could not be verified"
                )

            journal(
                log_file,
                source,
                destination,
                "completed",
            )

            moved += 1

        except (
            OSError,
            RuntimeError,
            subprocess.CalledProcessError,
        ) as error:

            print(f"[ERROR] {error}")

            journal(
                log_file,
                source,
                destination,
                "failed",
                error=str(error),
            )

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

    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(
        description="OpenSort miscellaneous file migration"
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute the migration",
    )

    args = parser.parse_args()

    return migrate(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
