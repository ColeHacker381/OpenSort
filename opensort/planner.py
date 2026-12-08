
from dataclasses import dataclass
from pathlib import Path

from opensort.classifier import Classifier
from opensort.config import SortConfig
from opensort.scanner import scan_downloads


@dataclass(frozen=True)
class SortOperation:
    """A proposed filesystem operation."""

    source: Path
    destination: Path | None
    size: int
    category: str
    status: str
    reason: str
    identity: tuple[int, ...] | None = None

    @property
    def ready(self) -> bool:
        return self.status == "READY"


def path_exists(path: Path) -> bool:
    """Detect paths including broken symbolic links."""

    return path.exists() or path.is_symlink()


def check_destination(
    source: Path,
    destination: Path,
) -> str | None:
    """Detect obvious conflicts without modifying files."""

    if source == destination:
        return "Source and destination are identical"

    if path_exists(destination):
        return "Destination already exists"

    for parent in destination.parents:

        if parent.is_symlink():
            return "Symbolic link in destination path"

        if parent.exists() and not parent.is_dir():
            return "Destination parent is not a directory"

    return None



def build_plan(
    config: SortConfig,
    *,
    home: Path | None = None,
    now: float | None = None,
) -> list[SortOperation]:
    """Generate a complete read-only sorting plan."""

    classifier = Classifier(config, home=home)

    plan = []
    reserved = set()

    for entry in scan_downloads(config, now=now):

        if not entry.eligible:

            plan.append(
                SortOperation(
                    source=entry.path,
                    destination=None,
                    size=entry.size,
                    category="",
                    status="SKIP",
                    reason=entry.reason or "Excluded",
                    identity=entry.identity,
                )
            )

            continue

        result = classifier.classify(entry.path)

        destination = (
            result.directory / entry.path.name
        )

        conflict = check_destination(
            entry.path,
            destination,
        )

        if destination in reserved:
            conflict = (
                "Destination reserved by another operation"
            )

        if entry.identity is None:
            conflict = "Missing source fingerprint"

        status = "BLOCKED" if conflict else "READY"

        if not conflict:
            reserved.add(destination)

        plan.append(
            SortOperation(
                source=entry.path,
                destination=destination,
                size=entry.size,
                category=result.category,
                status=status,
                reason=conflict or result.reason,
                identity=entry.identity,
            )
        )

    return plan
