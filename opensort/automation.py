
import os
import uuid

from pathlib import Path

from opensort.mover import open_directory
from opensort.ui.commands import run_command
from opensort.ui.config_editor import read_config_at
from opensort.paths import systemd_user_directory


TIMER = "opensort.timer"
SERVICE = "opensort.service"

OVERRIDE_NAME = "90-opensort-interval.conf"
OVERRIDE_HEADER = b"# Managed by OpenSort\n"

MIN_INTERVAL = 1
MAX_INTERVAL = 1440


ACTIONS = {
    "pause": ("stop", TIMER),
    "resume": ("start", TIMER),
    "enable": ("enable", "--now", TIMER),
    "disable": ("disable", "--now", TIMER),
    "run-now": ("--no-block", "start", SERVICE),
}


def validate_interval(minutes: int) -> int:
    """Validate a sorting interval in minutes."""

    if type(minutes) is not int:
        raise ValueError("Interval must be an integer")

    if not MIN_INTERVAL <= minutes <= MAX_INTERVAL:
        raise ValueError(
            "Interval must be between "
            "1 and 1440 minutes"
        )

    return minutes


def interval_contents(minutes: int) -> bytes:
    """Generate a managed systemd timer override."""

    validate_interval(minutes)

    return (
        "# Managed by OpenSort\n"
        "[Timer]\n"
        "OnCalendar=\n"
        "OnActiveSec=2min\n"
        f"OnUnitInactiveSec={minutes}min\n"
    ).encode("utf-8")


def parse_properties(output: str) -> dict[str, str]:

    properties = {}

    for line in output.splitlines():

        key, separator, value = line.partition("=")

        if separator:
            properties[key] = value

    return properties


def read_override(path: Path) -> bytes | None:

    try:

        with open_directory(path.parent) as fd:

            return read_config_at(
                fd,
                path.name,
            )

    except FileNotFoundError:
        return None


def replace_override(
    path: Path,
    contents: bytes | None,
    *,
    expected: bytes | None,
) -> None:
    """Atomically update the managed timer override."""

    with open_directory(
        path.parent,
        create=True,
    ) as directory_fd:

        def current():

            try:

                return read_config_at(
                    directory_fd,
                    path.name,
                )

            except FileNotFoundError:
                return None

        if current() != expected:
            raise RuntimeError(
                "Timer override changed externally"
            )

        # Used only to roll back a newly created override.
        if contents is None:

            if expected is not None:

                os.unlink(
                    path.name,
                    dir_fd=directory_fd,
                )

                os.fsync(directory_fd)

            return

        temporary = f".opensort-{uuid.uuid4().hex}.tmp"

        fd = os.open(
            temporary,
            os.O_CREAT
            | os.O_EXCL
            | os.O_WRONLY,
            0o600,
            dir_fd=directory_fd,
        )

        try:

            with os.fdopen(fd, "wb") as file:

                file.write(contents)
                file.flush()
                os.fsync(file.fileno())

            if current() != expected:
                raise RuntimeError(
                    "Timer override changed before save"
                )

            os.replace(
                temporary,
                path.name,
                src_dir_fd=directory_fd,
                dst_dir_fd=directory_fd,
            )

            os.fsync(directory_fd)

        finally:

            try:

                os.unlink(
                    temporary,
                    dir_fd=directory_fd,
                )

            except FileNotFoundError:
                pass


class AutomationController:
    """Manage OpenSort's systemd user units."""

    def __init__(
        self,
        *,
        unit_directory: Path | None = None,
        runner=run_command,
    ):

        if unit_directory is None:

            unit_directory = systemd_user_directory()

        self.unit_directory = (
            unit_directory.expanduser().absolute()
        )

        self.override_path = (
            self.unit_directory
            / "opensort.timer.d"
            / OVERRIDE_NAME
        )

        self.runner = runner

    async def checked(self, command: list[str]) -> str:

        result = await self.runner(
            command,
            timeout=30,
        )

        if result.returncode != 0:

            raise RuntimeError(
                result.output.strip()
                or f"Command exited with {result.returncode}"
            )

        return result.output

    async def systemctl(self, *arguments: str) -> str:

        return await self.checked([
            "systemctl",
            "--user",
            "--no-pager",
            *arguments,
        ])

    async def timer_properties(self):

        output = await self.systemctl(
            "show",
            "--property=LoadState,ActiveState,"
            "SubState,UnitFileState,FragmentPath,"
            "DropInPaths,TimersMonotonic,TimersCalendar",
            TIMER,
        )

        return parse_properties(output)

    async def service_properties(self):

        output = await self.systemctl(
            "show",
            "--property=LoadState,ActiveState,"
            "SubState,Result,ExecStart",
            SERVICE,
        )

        return parse_properties(output)

    async def status(self) -> str:

        timer = await self.timer_properties()
        service = await self.service_properties()

        schedule = await self.systemctl(
            "list-timers",
            "--all",
            TIMER,
        )

        lines = [
            "========== TIMER ==========",
            *[
                f"{key}: {value}"
                for key, value in timer.items()
            ],
            "",
            "========== SERVICE ==========",
            *[
                f"{key}: {value}"
                for key, value in service.items()
            ],
            "",
            "========== SCHEDULE ==========",
            schedule.strip(),
        ]

        return "\n".join(lines)

    async def logs(self) -> str:

        return await self.checked([
            "journalctl",
            "--user",
            "--unit=opensort.service",
            "--lines=100",
            "--no-pager",
            "--output=short-iso",
        ])

    async def perform(self, action: str) -> str:
        """Execute an allowlisted automation action."""

        if action not in ACTIONS:
            raise ValueError(
                f"Unsupported automation action: {action}"
            )

        if action == "run-now":

            service = await self.service_properties()

            if service.get("LoadState") != "loaded":
                raise RuntimeError(
                    "OpenSort service is not installed"
                )

        else:

            timer = await self.timer_properties()

            if timer.get("LoadState") != "loaded":
                raise RuntimeError(
                    "OpenSort timer is not installed"
                )

        await self.systemctl(*ACTIONS[action])

        if action == "run-now":

            return (
                "Sorting cycle requested. "
                "Check service status and logs for completion."
            )

        return f"Automation action completed: {action}"

    async def change_interval(
        self,
        minutes: int,
    ) -> str:
        """Change the timer without editing its base unit."""

        payload = interval_contents(minutes)

        timer = await self.timer_properties()

        if timer.get("LoadState") != "loaded":
            raise RuntimeError("Timer is not installed")

        expected_unit = (
            self.unit_directory / TIMER
        )

        if timer.get("FragmentPath") != str(expected_unit):

            raise RuntimeError(
                "Timer installation path differs "
                "from the expected OpenSort installation"
            )

        # Refuse to silently override other custom schedules.
        dropins = timer.get("DropInPaths", "").strip()

        if dropins not in (
            "",
            str(self.override_path),
        ):

            raise RuntimeError(
                "Other timer overrides exist. "
                "Inspect systemctl --user cat opensort.timer"
            )

        state = timer.get("ActiveState")

        if state not in {"active", "inactive"}:

            raise RuntimeError(
                f"Unexpected timer state: {state}"
            )

        was_active = state == "active"

        previous = read_override(self.override_path)

        if (
            previous is not None
            and not previous.startswith(OVERRIDE_HEADER)
        ):

            raise RuntimeError(
                "Refusing to replace an unmanaged override"
            )

        try:

            replace_override(
                self.override_path,
                payload,
                expected=previous,
            )

            await self.systemctl("daemon-reload")

            if was_active:

                await self.systemctl(
                    "restart",
                    TIMER,
                )

        except Exception as error:

            # Restore the earlier configuration if our
            # replacement was installed before the failure.
            try:

                current = read_override(
                    self.override_path
                )

                if current == payload:

                    replace_override(
                        self.override_path,
                        previous,
                        expected=payload,
                    )

                elif current != previous:

                    raise RuntimeError(
                        "Override changed externally"
                    )

                await self.systemctl("daemon-reload")

                if was_active:

                    await self.systemctl(
                        "restart",
                        TIMER,
                    )

            except Exception as rollback_error:

                raise RuntimeError(
                    "Interval update failed and rollback "
                    "could not be confirmed. Inspect "
                    f"{self.override_path}. "
                    f"Original error: {error}. "
                    f"Rollback error: {rollback_error}"
                ) from rollback_error

            raise RuntimeError(
                "Interval update failed. Previous "
                f"configuration restored: {error}"
            ) from error

        return (
            f"Interval updated to {minutes} minutes. "
            + (
                "Active timer restarted."
                if was_active
                else "Timer remains paused."
            )
        )
