
import hashlib
import os
import stat

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from opensort.scanner import file_identity


CHUNK_SIZE = 1024 * 1024

INCOMPLETE_EXTENSIONS = (
    ".part",
    ".crdownload",
    ".partial",
    ".download",
    ".tmp",
)


@dataclass(frozen=True)
class DuplicateGroup:
    digest: str
    size: int
    files: tuple[Path, ...]

    @property
    def redundant_bytes(self) -> int:
        return self.size * (len(self.files) - 1)


@dataclass(frozen=True)
class DuplicateReport:
    scanned: int
    hashed: int
    groups: tuple[DuplicateGroup, ...]
    errors: tuple[str, ...]

    @property
    def redundant_bytes(self) -> int:
        return sum(
            group.redundant_bytes
            for group in self.groups
        )


def hash_file(
    path: Path,
    expected: tuple[int, ...],
) -> str:
    """Hash a regular file while checking its identity."""

    digest = hashlib.sha256()

    fd = os.open(
        path,
        os.O_RDONLY
        | os.O_NOFOLLOW
        | os.O_NONBLOCK,
    )

    with os.fdopen(fd, "rb") as file:

        before = os.fstat(file.fileno())

        if not stat.S_ISREG(before.st_mode):
            raise RuntimeError("Not a regular file")

        if file_identity(before) != expected:
            raise RuntimeError("File changed before hashing")

        while chunk := file.read(CHUNK_SIZE):
            digest.update(chunk)

        after = os.fstat(file.fileno())

        if file_identity(after) != expected:
            raise RuntimeError("File changed during hashing")

    if file_identity(path.lstat()) != expected:
        raise RuntimeError("File changed after hashing")

    return digest.hexdigest()


def find_duplicates(
    root: Path,
    *,
    recursive: bool = True,
) -> DuplicateReport:
    """Discover duplicate files without modifying them."""

    root = root.expanduser().absolute()

    if root.is_symlink() or not root.is_dir():
        raise ValueError(
            f"Invalid scan directory: {root}"
        )

    size_groups = defaultdict(list)

    scanned = 0
    hashed = 0

    errors = []

    def walk_error(error):
        errors.append(str(error))

    for current, directories, filenames in os.walk(
        root,
        followlinks=False,
        onerror=walk_error,
    ):

        directory = Path(current)

        directories[:] = sorted(
            name
            for name in directories
            if recursive
            and not name.startswith(".")
            and not (directory / name).is_symlink()
        )

        for name in sorted(filenames):

            if name.startswith("."):
                continue

            if name.casefold().endswith(
                INCOMPLETE_EXTENSIONS
            ):
                continue

            path = directory / name

            try:
                metadata = path.lstat()

                if not stat.S_ISREG(metadata.st_mode):
                    continue

                if metadata.st_size == 0:
                    continue

                scanned += 1

                size_groups[metadata.st_size].append(
                    (path, file_identity(metadata))
                )

            except OSError as error:
                errors.append(f"{path}: {error}")

    hash_groups = defaultdict(list)

    for size, candidates in size_groups.items():

        if len(candidates) < 2:
            continue

        seen_inodes = set()

        for path, identity in candidates:

            inode = identity[:2]

            # Hard links reference the same underlying file.
            if inode in seen_inodes:
                continue

            try:
                digest = hash_file(path, identity)

                hashed += 1

                seen_inodes.add(inode)

                hash_groups[(size, digest)].append(path)

            except (OSError, RuntimeError) as error:

                errors.append(f"{path}: {error}")

    groups = [
        DuplicateGroup(
            digest=digest,
            size=size,
            files=tuple(sorted(paths)),
        )
        for (size, digest), paths in hash_groups.items()
        if len(paths) > 1
    ]

    groups.sort(
        key=lambda group: group.redundant_bytes,
        reverse=True,
    )

    return DuplicateReport(
        scanned=scanned,
        hashed=hashed,
        groups=tuple(groups),
        errors=tuple(errors),
    )
