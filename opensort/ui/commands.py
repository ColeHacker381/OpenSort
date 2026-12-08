
import asyncio
import sys

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CommandResult:

    returncode: int
    output: str


MENU = (
    ("Dashboard", "dashboard"),
    ("Sort preview", "sort"),
    ("Duplicate scanner", "duplicates"),
    ("Storage audit", "audit"),
    ("Archive verification", "archive"),
    ("Sorting history", "history"),
    ("Undo preview", "undo"),
    ("Storage history", "storage-history"),
    ("Automation manager", "automation"),
)


def absolute_path(value: str) -> str:

    if not value.strip():
        raise ValueError("A path is required")

    return str(
        Path(value).expanduser().absolute()
    )


def build_command(
    action: str,
    *,
    config: Path,
    path: str = "",
    extracted: str = "",
) -> list[str]:
    """Construct an allowlisted read-only command."""

    command = [
        sys.executable,
        "-m",
        "opensort",
    ]

    match action:

        case "dashboard":
            return command + ["status"]

        case "sort":
            return command + [
                "sort",
                f"--config={config}",
            ]

        case "duplicates":
            return command + [
                "duplicates",
                f"--path={absolute_path(path)}",
            ]

        case "audit":
            return command + [
                "audit",
                f"--path={absolute_path(path)}",
                "--limit", "20",
            ]

        case "archive":
            return command + [
                "archive-check",
                "--",
                absolute_path(path),
                absolute_path(extracted),
            ]

        case "history":
            return command + ["history"]

        case "undo":
            return command + [
                "undo",
                "--last",
            ]

        case "storage-history":
            return command + [
                "storage-history",
            ]

        case "automation":
            return [
                "systemctl",
                "--user",
                "--no-pager",
                "status",
                "opensort.timer",
            ]

        case _:
            raise ValueError(
                f"Unsupported UI action: {action}"
            )


async def run_command(
    command: list[str],
    *,
    timeout: float = 600,
) -> CommandResult:
    """Run a command without blocking the UI."""

    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    try:

        output, _ = await asyncio.wait_for(
            process.communicate(),
            timeout=timeout,
        )

    except (
        asyncio.TimeoutError,
        asyncio.CancelledError,
    ):

        if process.returncode is None:

            try:
                process.kill()
            except ProcessLookupError:
                pass

        await process.wait()

        raise

    return CommandResult(
        returncode=process.returncode,
        output=output.decode(
            "utf-8",
            errors="replace",
        ),
    )
