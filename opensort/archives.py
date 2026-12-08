
import os
import stat
import zipfile

from dataclasses import dataclass
from pathlib import Path

from opensort.mover import open_directory
from opensort.scanner import file_identity


CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class ArchiveReport:

    archive: Path
    extracted: Path
    archive_bytes: int
    matched_files: int
    matched_bytes: int
    issues: tuple[str, ...]

    @property
    def verified(self) -> bool:
        return (
            not self.issues
            and self.matched_files > 0
        )


def member_parts(name: str) -> tuple[str, ...]:
    """Reject unsafe and ambiguous ZIP member paths."""

    if (
        not name
        or name.startswith("/")
        or "\\" in name
        or "\x00" in name
    ):
        raise ValueError("Unsafe archive member path")

    parts = tuple(name.rstrip("/").split("/"))

    if any(
        part in {"", ".", ".."}
        for part in parts
    ):
        raise ValueError("Unsafe archive member path")

    return parts


def compare_member(
    archive: zipfile.ZipFile,
    member: zipfile.ZipInfo,
    target: Path,
) -> None:
    """Compare an archived file to an extracted file."""

    with open_directory(target.parent) as directory_fd:

        fd = os.open(
            target.name,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )

        with os.fdopen(fd, "rb") as extracted:

            before = os.fstat(extracted.fileno())

            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Not a regular file")

            if before.st_size != member.file_size:
                raise ValueError("File size mismatch")

            with archive.open(member) as compressed:

                while True:

                    left = compressed.read(CHUNK_SIZE)
                    right = extracted.read(CHUNK_SIZE)

                    if left != right:
                        raise ValueError(
                            "File content mismatch"
                        )

                    if not left:
                        break

            after = os.fstat(extracted.fileno())

            if file_identity(before) != file_identity(after):
                raise ValueError(
                    "File changed during verification"
                )

            current = os.stat(
                target.name,
                dir_fd=directory_fd,
                follow_symlinks=False,
            )

            if file_identity(current) != file_identity(before):
                raise ValueError(
                    "Extracted file was replaced"
                )


def verify_zip(
    archive_path: Path,
    extracted_path: Path,
    *,
    strip_root: str | None = None,
) -> ArchiveReport:
    """Verify that extracted files match ZIP contents."""

    archive_path = Path(
        os.path.abspath(archive_path.expanduser())
    )

    extracted_path = Path(
        os.path.abspath(extracted_path.expanduser())
    )

    if strip_root is not None:
        if member_parts(strip_root) != (strip_root,):
            raise ValueError("Invalid root prefix")

    with open_directory(extracted_path):
        pass

    matched_files = 0
    matched_bytes = 0

    issues = []
    seen = set()

    with open_directory(archive_path.parent) as directory_fd:

        fd = os.open(
            archive_path.name,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )

        with os.fdopen(fd, "rb") as archive_file:

            before = os.fstat(archive_file.fileno())

            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Invalid archive file")

            with zipfile.ZipFile(archive_file) as archive:

                for member in archive.infolist():

                    try:

                        parts = member_parts(member.orig_filename)

                        mode = member.external_attr >> 16
                        kind = stat.S_IFMT(mode)

                        expected_kind = (
                            stat.S_IFDIR
                            if member.is_dir()
                            else stat.S_IFREG
                        )

                        if kind not in (0, expected_kind):
                            raise ValueError(
                                "Unsupported archive member type"
                            )

                        if strip_root is not None:

                            if parts[0] != strip_root:
                                raise ValueError(
                                    "Unexpected archive prefix"
                                )

                            parts = parts[1:]

                            if not parts and member.is_dir():
                                continue

                            if not parts:
                                raise ValueError(
                                    "Empty member path"
                                )

                        if parts in seen:
                            raise ValueError(
                                "Duplicate archive member"
                            )

                        seen.add(parts)

                        target = extracted_path.joinpath(*parts)

                        if member.is_dir():

                            with open_directory(target):
                                pass

                            continue

                        compare_member(
                            archive,
                            member,
                            target,
                        )

                        matched_files += 1
                        matched_bytes += member.file_size

                    except (
                        OSError,
                        ValueError,
                        RuntimeError,
                        zipfile.BadZipFile,
                        NotImplementedError,
                    ) as error:

                        issues.append(
                            f"{member.filename!r}: {error}"
                        )

            after = os.fstat(archive_file.fileno())

            if file_identity(before) != file_identity(after):
                issues.append(
                    "Archive changed during verification"
                )

            current = os.stat(
                archive_path.name,
                dir_fd=directory_fd,
                follow_symlinks=False,
            )

            if file_identity(current) != file_identity(before):
                issues.append(
                    "Archive was replaced during verification"
                )

    return ArchiveReport(
        archive=archive_path,
        extracted=extracted_path,
        archive_bytes=before.st_size,
        matched_files=matched_files,
        matched_bytes=matched_bytes,
        issues=tuple(issues),
    )
